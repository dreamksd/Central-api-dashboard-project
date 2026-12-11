# 아키텍처 설계서

## 1. 시스템 구성

```mermaid
flowchart LR
    subgraph HPE["HPE Cloud"]
        SSO["GreenLake SSO<br/>/as/token.oauth2"]
        NC["New Central REST API"]
    end

    subgraph VM["사내 Linux VM (Docker Compose)"]
        NGINX["nginx<br/>:443 / :80"]
        FE["frontend<br/>(정적 빌드물, nginx가 서빙)"]
        API["api<br/>FastAPI + uvicorn"]
        POLLER["poller<br/>APScheduler"]
        DB[("PostgreSQL 16")]
    end

    USER["운영자 브라우저 / NOC 월"] -->|HTTPS| NGINX
    NGINX -->|/| FE
    NGINX -->|/api/*| API
    API -->|SELECT| DB
    POLLER -->|UPSERT / INSERT| DB
    POLLER -->|POST token only| SSO
    POLLER -->|GET only| NC
```

| 컨테이너 | 역할 | 이미지 |
|---|---|---|
| `nginx` | TLS 종료, `/api` 리버스 프록시, SPA 정적 파일 서빙, 보안 헤더 | `ghcr.io/<owner>/central-dashboard-frontend` (빌드물 포함 nginx) |
| `api` | 인증, 대시보드 조회 API. **Central을 호출하지 않음** | `ghcr.io/<owner>/central-dashboard-backend` |
| `poller` | 주기 수집, 정규화, DB 저장, 보존기간 정리 | 위와 같은 backend 이미지, 진입점만 `python -m app.scheduler` |
| `db` | PostgreSQL 16, named volume | `postgres:16-alpine` |

### 1.1 poller와 api를 분리한 이유
- uvicorn 워커를 여러 개 띄우면 APScheduler가 워커마다 돌아 **Central 호출이 중복**된다. 분리하면 API는 자유롭게 확장하고 poller는 1개로 유지할 수 있다.
- poller는 시작할 때 `pg_try_advisory_lock(<const>)`를 잡는다. 실수로 2개를 띄워도 두 번째 인스턴스는 대기한다.
- 폴링이 지연되거나 실패해도 API는 마지막으로 저장된 데이터를 계속 제공한다. 프론트는 `poll_runs`의 마지막 성공 시각을 보고 **데이터 신선도(stale) 배지**를 표시한다.

## 2. 백엔드 내부 구조

```
backend/
├── pyproject.toml              # uv 관리, ruff/pytest 설정
├── alembic.ini
├── alembic/versions/
├── app/
│   ├── main.py                 # FastAPI app factory, 라우터 등록, lifespan(관리자 시드)
│   ├── core/
│   │   ├── config.py           # Settings (pydantic-settings, .env)
│   │   ├── security.py         # argon2 해싱, JWT 발급/검증
│   │   └── logging.py          # JSON 구조화 로그, 시크릿 마스킹 필터
│   ├── db/
│   │   ├── base.py             # DeclarativeBase, naming convention
│   │   └── session.py          # async engine, get_session 의존성
│   ├── models/                 # user, site, device, port, samples, alert, poll_run
│   ├── schemas/                # Pydantic v2 응답/요청 모델
│   ├── api/
│   │   ├── deps.py             # get_current_user, require_admin
│   │   └── v1/                 # auth, users, sites, dashboard, devices, clients,
│   │                           # switches, applications, alerts, system
│   ├── services/               # 집계 쿼리 (date_bin 시계열, Top N 등)
│   ├── central/
│   │   ├── auth.py             # TokenManager: client_credentials, 선제 갱신, Lock
│   │   ├── readonly.py         # ReadOnlyTransport: GET 외 차단 (토큰 POST만 예외)
│   │   ├── ratelimit.py        # AsyncTokenBucket
│   │   ├── retry.py            # 429/5xx 지수 백오프 + full jitter + Retry-After
│   │   ├── client.py           # CentralClient.get(), .paginate()
│   │   ├── endpoints.py        # Central API 경로 상수 (단일 출처)
│   │   └── factory.py          # 모드별 클라이언트 생성 (mock transport 주입)
│   ├── mock/
│   │   ├── generator.py        # 결정적(seed) 가상 인벤토리 + 시간에 따라 변하는 지표
│   │   └── transport.py        # MockCentralTransport: Central과 같은 JSON 형태 응답, 429 주입
│   ├── collectors/
│   │   ├── classification.py   # 스위치 Core/Agg/Access, GW UBT/무선 분류
│   │   ├── normalize.py        # Central JSON → 내부 레코드 (필드명 지식은 여기에만)
│   │   ├── inventory.py        # 사이트, 장비 (+상태 이벤트, 상태 집계 샘플)
│   │   ├── metrics.py          # 클라이언트 수, 포트, 업링크 트래픽, 앱 사용량
│   │   ├── alerts.py
│   │   └── retention.py        # 오래된 시계열 삭제
│   └── scheduler/
│       ├── __main__.py         # APScheduler 잡 등록, advisory lock, graceful shutdown
│       └── runner.py           # 잡 실행 래퍼: poll_runs 기록, quota 기반 skip
└── tests/
```

## 3. HPE Central 클라이언트 설계

### 3.1 요청 파이프라인

```
collector
  └─ CentralClient.paginate(endpoint, params)
       └─ for each page: CentralClient.get()
            ├─ AsyncTokenBucket.acquire()           # 사전 속도 제한
            ├─ TokenManager.get_token()             # 만료 300초 전 선제 갱신 (Lock)
            ├─ httpx.AsyncClient(transport=ReadOnlyTransport(inner))
            │     inner = AsyncHTTPTransport()      # 운영
            │           | MockCentralTransport()    # USE_MOCK_DATA=true
            └─ retry loop
                 ├─ 401 → 토큰 강제 갱신 후 1회 재시도
                 ├─ 429/503 → Retry-After 또는 backoff 대기 후 재시도
                 ├─ 500/502/504/timeout → backoff 재시도
                 └─ 그 외 4xx → CentralAPIError (재시도하지 않음)
```

### 3.2 Read-Only 강제 (다층 방어)

| 계층 | 수단 | 실패 시 |
|---|---|---|
| 1. API 표면 | `CentralClient`에 `get`/`paginate`만 존재 | 쓰기 메서드가 없으므로 호출 자체가 불가능 |
| 2. Transport | `ReadOnlyTransport.handle_async_request()`가 `method != GET`이면 차단. 예외는 `method == POST and url == HPE_TOKEN_URL` 하나 | 요청이 네트워크로 나가기 전에 `ReadOnlyViolationError` |
| 3. 정적 검사 | `scripts/check_readonly.py`(CI, AST 기반)가 `central/`, `collectors/`, `scheduler/`, `mock/`에서 `.post/.put/.patch/.delete/.request/.send/.stream` 호출과 `method="POST"` 같은 인자를 찾는다. 허용 목록은 `central/auth.py::_fetch`(토큰 요청) 1곳이다. 또 `api/`, `services/`가 `app.central`을 import하지 않는지 검사한다 | CI 실패 |
| 4. 테스트 | `test_readonly.py`가 PUT/POST/DELETE/PATCH 차단과 토큰 POST 허용을 검증 | CI 실패 |
| 5. 권한(권장) | GreenLake에서 API 클라이언트 자격 증명을 **읽기 전용(Observer/Read-only) 역할**로 발급 | 서버 측에서 거부 |

> 5번은 코드 밖의 조치지만 가장 강력하다. 운영 자격 증명은 반드시 읽기 전용 역할로 발급받는다.

### 3.3 토큰 관리
- 토큰 엔드포인트는 `POST {HPE_TOKEN_URL}`, `grant_type=client_credentials`이고 client_id/secret을 form body(`application/x-www-form-urlencoded`)로 보낸다. Basic 헤더는 쓰지 않는다.
- New Central용 자격 증명의 토큰 수명은 약 2시간(`expires_in=7199`)이고 refresh token은 없다. `now >= expires_at - TOKEN_REFRESH_MARGIN_S`가 되면 새로 발급받는다. 401을 받으면 1회 강제 재발급한다(동시 갱신은 `asyncio.Lock`으로 1회로 합친다).
- 토큰은 **메모리에만** 보관한다(DB나 파일에 저장하지 않음). poller를 재시작하면 새로 발급받는다.

### 3.4 Pagination (✅ 검증 2026-12)
| 방식 | 엔드포인트 | 파라미터 | 종료 조건 |
|---|---|---|---|
| CURSOR | switches, aps, gateways, clients, applications, alerts | `limit` + `next` | 응답 `next`가 null이거나, 누적 건수 ≥ `total`이거나, items가 비었을 때 |
| OFFSET | sites-health, switch interfaces | `limit` + `offset` | 페이지가 limit보다 짧을 때 |
| NONE | interface-trends | — | 단일 응답 |

- 최대 limit: 장비 목록·clients·interfaces 1000, **alerts 100**. `CENTRAL_PAGE_SIZE`(기본 1000)는 엔드포인트 최대값으로 자동으로 잘린다.
- 안전장치: `CENTRAL_MAX_PAGES`(기본 500)를 둔다. 같은 커서가 반복되면 즉시 중단한다.

### 3.5 Central API 매핑 (✅ developer.arubanetworks.com/new-central 레퍼런스로 검증)

| 수집 대상 | Central 엔드포인트 (GET) | 1회 호출 수 | 대시보드 기능 |
|---|---|---|---|
| 사이트 + 헬스 | `/network-monitoring/v1/sites-health` | 1 | 사이트 목록 |
| 스위치 | `/network-monitoring/v1/switches` | 1 (≤1000대) | ① Up/Down, 역할 분류 |
| AP | `/network-monitoring/v1/aps` | 1 | ① Up/Down, AP별 clientCount |
| 게이트웨이 | `/network-monitoring/v1/gateways` | 1 | ① UBT/무선 |
| 클라이언트 수 | `/network-monitoring/v1/clients?site-id=..&limit=1&filter=clientConnectionType eq 'Wired'` → `total`만 사용 | 사이트×2 | ② |
| 스위치 포트 | `/network-monitoring/v1/switches/{serial}/interfaces` | 스위치당 1 | ③ 포트 사용률 |
| 모니터링 포트 트래픽 | `/network-monitoring/v1/switches/{serial}/interface-trends?interface-id=..&filter=timestamp gt ..` | 포트당 1 (기본 4) | ③ 트래픽 |
| 애플리케이션 | `/network-monitoring/v1/applications?site-id=..&start-at=..&end-at=..&limit=1000` | 사이트×1 | ④ 사용량 + 체감 품질(experience) |
| 알람 | `/network-notifications/v1/alerts?filter=status eq 'Active'` | 1~2 | ⑤ |

**검증하면서 알게 된 점과 대응:**
- **status 값이 엔드포인트마다 다르다.** devices/aps는 `ONLINE/OFFLINE`이고 gateways는 `Online/Offline`이다. → `normalize.norm_status()`가 대소문자를 무시하고 처리한다.
- **interface-trends는 bps가 아니라 바이트 샘플(RX/TX bytes)을 준다.** → 샘플 간격으로 나눠 bps로 환산한다. 값이 구간별 증분(delta)인지 누적 카운터(counter)인지는 `CENTRAL_TREND_BYTES_MODE`로 고른다(기본 delta). ⚠ 실제 테넌트에서 한 번 확인이 필요하다.
- **interfaces 목록에는 트래픽 필드가 없다.** 상태, 속도, `uplink` 플래그만 있다. 그래서 포트 사용률(interfaces)과 트래픽(interface-trends)을 따로 수집한다.
- **alerts에는 장비 시리얼 필드가 없다.** 장비명은 `summary` 문장 안에만 나온다. → 요약 문장을 토큰으로 나눠 DB의 장비명과 대소문자 무시로 맞춰 본다(`find_device_name`). 명명 규칙이 일정해서 매칭률이 높다.
- **applications는 시간 범위가 필수이고 최대 7일**이다. 운영 요구사항상 유선/무선을 구분하지 않고 **사이트별 앱 사용량 합계만** 수집한다(사이트당 1회).
- **트래픽은 지정한 포트만 수집한다.** `TRAFFIC_PORTS`(`장비명:포트:wired|wireless:라벨`)에 적힌 포트만 interface-trends로 조회한다. 기본값은 DC1-CORE/DC2-CORE의 `1/3/11`(유선트래픽-01/02)과 `1/4/11`(무선트래픽-01/02)이다. `interface-id`에는 interfaces 목록에서 저장해 둔 Central 인터페이스 id(`switch_ports.central_interface_id`)를 쓰고, 아직 없으면 포트 이름을 쓴다. 장비를 찾지 못하면 잡이 `partial`로 기록된다.
- **clients 응답의 `total`은 schema상 선택 필드**다. → `total`이 없으면 페이지를 돌며 직접 센다.

## 4. 폴링 스케줄과 API 호출 예산

### 4.1 기본 스케줄 (환경 변수로 조정)

가정: 사이트 4개, 스위치 180대(Core 2 + AGG 22 + Access 156), AP 650대, 게이트웨이 4대, 트래픽 모니터링 포트 4개.

| 잡 | 기본 주기 | 1회 호출 | 시간당 | 우선순위 |
|---|---|---|---|---|
| `poll_sites` | 10분 | 1 | 6 | 높음 |
| `poll_devices` | 2분 | 3 | 90 | 높음 |
| `poll_alerts` | 1분 | 1~2 | ~90 | 높음 |
| `poll_clients` | 5분 | 8 | 96 | 높음 |
| `poll_traffic` (모니터링 포트 4개 트래픽) | 5분 | 4 | 48 | 낮음 |
| `poll_all_ports` (전체 포트 상태) | 60분 | ~180 | 180 | 낮음 |
| `poll_apps` | 15분 | 4 | 16 | 낮음 |
| **합계** | | | **약 530/시간 (약 1.3만/일)** | |

- 순간 속도: `CENTRAL_MAX_RPS=5`. Central 한도는 **계정 전체 초당 10회**이므로, 다른 연동 도구가 쓸 여유를 남긴다. 가장 큰 잡(`poll_all_ports`, 180회)도 약 36초면 끝난다.

### 4.2 예산 관리 방식 (헤더 기반 자동 조절)
- Central은 **시간당** 한도를 응답 헤더 `X-RateLimit-Limit / X-RateLimit-Remaining / X-RateLimit-Reset`으로 알려준다(clients 엔드포인트는 `X-Rate-Limit-*` 표기). 숫자 한도는 테넌트마다 달라 문서에 없다. 그래서 고정 예산을 두지 않고 **헤더 값을 실시간으로 추적**한다.
- 남은 비율이 `CENTRAL_QUOTA_RESERVE_PCT`(기본 15%) 아래로 내려가면 우선순위가 낮은 잡(포트, 트래픽, 앱)을 `skipped`로 건너뛴다. 장비 상태, 알람, 클라이언트 수는 계속 수집한다.
- 모든 실행의 호출 수, 429 횟수, 재시도 횟수, 마지막 quota 값을 `poll_runs`에 기록한다. `/system/poller-status`가 이 값을 보여준다.

## 5. 장비 분류 규칙 (고객사 명명 규칙)

| 장비 | 명명 규칙 | 예시 | 분류 결과 | 추출 |
|---|---|---|---|---|
| 코어 스위치 | `*-CORE` (끝에 번호 허용) | `DC1-CORE` | `switch_role=core` | building(앞부분) |
| AGG 스위치 | `건물약자-AGG-번호` | `HQA-AGG-01` | `aggregation` | building |
| Access 스위치 | `건물약자-ACC-번호` | `HQA-ACC-12` | `access` | building |
| AP | `건물약자-층-AP-번호` | `HQA-3F-AP-07`, `HQA-B1-AP-01` | — | building, floor |
| 유선 게이트웨이 | `UBT-번호` | `UBT-1` | `gateway_role=ubt` | — |
| 무선 게이트웨이 | `WLC-번호` | `WLC-2` | `wireless` | — |

우선순위:
1. **수동 지정** (`role_source='manual'`, `PUT /devices/{serial}/role`): 폴링해도 덮어쓰지 않는다.
2. **이름 정규식** (`SWITCH_*_REGEX`, `AP_NAME_REGEX`, `GATEWAY_*_REGEX`): 대소문자를 구분하지 않는다. 이름 붙인 그룹 `building`/`floor`를 추출해 **건물별 현황**(`group_by=building`)에 쓴다.
3. 규칙에 맞지 않으면 스위치는 `access`, 게이트웨이는 `unknown`으로 분류한다. 대시보드에 "미분류"로 표시하고 수동으로 지정할 수 있다.

## 6. 데이터 수명 주기

| 데이터 | 저장 방식 | 보존 |
|---|---|---|
| 장비·포트·사이트 현재 상태 | upsert (행 1개 = 현재값) | 영구 (Central에서 사라진 장비는 `is_present=false`) |
| 상태 변경 이력 | `device_status_events` | 180일 |
| 시계열 샘플(클라이언트, 트래픽, 앱, 상태 집계) | append | `RETENTION_DAYS` (기본 30일) |
| 알람 | upsert (`central_alert_id`) | 180일 |
| `poll_runs` | append | 14일 |

- 보존기간 정리는 poller의 일일 잡(`retention`, 03:00 KST)이 맡는다. 대량 삭제는 배치(10k 행 단위)로 나눠 실행한다.
- 시계열 테이블은 `ts`에 **BRIN 인덱스**를, 조회 패턴에 맞춘 복합 B-tree 인덱스를 둔다(`docs/DB_SCHEMA.md`). 예상 규모(월 수백만 행)에서는 일반 테이블로 충분하다. 규모가 커지면 월 단위 선언적 파티셔닝으로 전환할 수 있게 PK에 `ts`를 포함한다.

## 7. Mock 모드

- `USE_MOCK_DATA=true`이면 `CentralClient`의 내부 transport가 `MockCentralTransport`로 바뀐다. 토큰 발급도 mock 응답이 처리하므로 HPE 자격 증명이 필요 없다.
- 생성 규모(환경 변수): 사이트 `MOCK_SITE_COUNT`(4, 건물 11개), 스위치 180(Core 2 = `DC1-CORE`/`DC2-CORE` 섀시, 포트 `1/슬롯/포트` / 건물당 AGG 2 = 22 / Access 156), GW 4(UBT 2 / WLC 2), AP 650(건물·층별 분산)
- 이름은 고객사 명명 규칙을 따르되 모두 가상이다(예: `DC1-CORE`, `HQA-AGG-01`, `HQA-ACC-12`, `HQA-3F-AP-07`, `UBT-1`, `WLC-1`). 실제 사이트명/건물명을 쓰지 않는다.
- **결정성:** `MOCK_SEED`로 인벤토리를 고정한다. 지표는 시각 기반 함수(업무시간 피크, 점심 저점, 야간 저점 사인 곡선 + 노이즈)로 만들어 새로고침해도 자연스럽게 이어진다.
- **장애 시뮬레이션:** 20분 단위 창마다 AP 약 1.1%, Access 약 0.7%가 down된다(며칠씩 계속 down인 AP도 소수 있음). 복구되면 알람이 cleared 처리된다. 이와 별도로 CPU 과다, PoE 초과, 포트 플래핑, 채널 혼잡, 전원부 장애 같은 알람을 시간대별로 확률적으로 만든다.
- **429 주입:** `MOCK_RATE_LIMIT_PROB`(기본 0.02) 확률로 `429 + Retry-After`를 응답해 백오프 경로를 항상 실행한다.
- Mock 응답의 JSON 구조는 실제 Central 응답 구조를 따른다(`items`/`next`/`total`). 그래서 실제 API로 바꿔도 collectors 코드는 그대로 쓴다.

## 8. 보안 설계 요약

| 항목 | 설계 |
|---|---|
| 비밀번호 | argon2id (argon2-cffi 기본 파라미터 이상), 최소 길이 12자 |
| 세션 | Access JWT(HS256, 30분)는 응답 body로 받아 프론트 메모리에 보관한다. Refresh JWT(7일)는 `HttpOnly; Secure; SameSite=Strict` 쿠키(`path=/api/v1/auth`)에 담고 refresh할 때마다 새로 발급(회전)한다. 로그아웃이나 비밀번호 변경 시 `users.token_version`을 올려 그 사용자의 refresh 토큰을 모두 무효화한다 |
| 로그인 보호 | 계정별 연속 실패 `LOGIN_MAX_FAILURES`(5)회면 `LOGIN_LOCK_MINUTES`(10)분 잠금(423, DB `failed_login_count`/`locked_until`). 없는 사용자명도 같은 시간이 걸리게 해서(dummy hash 검증) 계정 존재 여부를 숨긴다. IP 기준 제한은 Phase 4에서 nginx `limit_req`로 건다 |
| 권한 | `admin`(사용자 관리, 장비 역할 지정)과 `viewer`(조회만) 두 가지 |
| CORS | 운영에서는 같은 출처(nginx)라 불필요하다. 개발에서만 `CORS_ORIGINS`를 허용한다 |
| 헤더 | nginx에서 HSTS, `X-Content-Type-Options`, `X-Frame-Options: DENY`, CSP를 설정한다 |
| 시크릿 | `.env`(VM 로컬, chmod 600)에 둔다. CI/CD는 GitHub Secrets를 쓴다. 로그 마스킹 필터를 적용한다 |
| 아웃바운드 | poller만 HPE 도메인으로 HTTPS 통신이 필요하다. api 컨테이너는 외부 통신이 필요 없다 |

## 9. 배포 개요 (Phase 4 상세화)

```
git push main ─▶ CI (ruff, pytest, check_readonly, eslint, build)
              └▶ CD: docker buildx → GHCR push (sha 태그 + latest)
                    └▶ SSH → VM: docker compose pull && docker compose up -d
                                  └▶ 일회성 `migrate` 서비스가 alembic upgrade head 실행 후
                                     api / poller 기동 (depends_on: service_completed_successfully)
```
