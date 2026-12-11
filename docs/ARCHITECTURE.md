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
│   │   └── endpoints.py        # Central API 경로 상수 (단일 출처)
│   ├── mock/
│   │   ├── generator.py        # 결정적(seed) 가상 인벤토리 + 시간에 따라 변하는 지표
│   │   └── transport.py        # MockCentralTransport: Central과 같은 JSON 형태 응답, 429 주입
│   ├── collectors/
│   │   ├── classification.py   # 스위치 Core/Agg/Access, GW UBT/무선 분류
│   │   ├── sites.py  devices.py  clients.py  ports.py  apps.py  alerts.py
│   │   └── retention.py        # 오래된 시계열 삭제
│   └── scheduler/
│       └── __main__.py         # APScheduler 잡 등록, advisory lock, graceful shutdown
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
| 3. 정적 검사 | `scripts/check_readonly.py`(CI)가 `central/`, `collectors/`에서 `.post(`, `.put(`, `.patch(`, `.delete(`, `method="POST"` 등을 탐지. 허용 목록은 `central/auth.py`의 토큰 요청 1곳 | CI 실패 |
| 4. 테스트 | `test_readonly.py`가 PUT/POST/DELETE/PATCH 차단과 토큰 POST 허용을 검증 | CI 실패 |
| 5. 권한(권장) | GreenLake에서 API 클라이언트 자격 증명을 **읽기 전용(Observer/Read-only) 역할**로 발급 | 서버 측에서 거부 |

> 5번은 코드 밖의 조치지만 가장 강력하다. 운영 자격 증명은 반드시 읽기 전용 역할로 발급받는다.

### 3.3 토큰 관리
- 토큰 엔드포인트는 `POST {HPE_TOKEN_URL}`, `grant_type=client_credentials`이고 client_id/secret을 body로 보낸다(`application/x-www-form-urlencoded`).
- 응답의 `expires_in`으로 만료 시각을 계산한다. `now >= expires_at - TOKEN_REFRESH_MARGIN_S`이면 갱신한다.
- 토큰은 **메모리에만** 보관한다(DB나 파일에 저장하지 않음). poller를 재시작하면 새로 발급받는다.

### 3.4 Pagination
- New Central 모니터링 API는 `limit` + `next`(커서) 방식을 쓴다. 응답에 `items`, `count`, `total`, `next`가 담긴다. 엔드포인트마다 offset 방식일 수 있으므로 `endpoints.py`에 엔드포인트별 `PaginationStyle(CURSOR|OFFSET)`을 둔다.
- `max_pages` 기본값은 500이다. 같은 커서가 반복되면 즉시 중단하고 경고를 남긴다.

### 3.5 Central API 매핑 (⚠ 실제 경로는 Phase 2 착수 시 검증)

> New Central API는 빠르게 진화 중이다(`v1alpha1`, `v1` 혼재). 아래 경로는 설계 기준값이며, Phase 2에서 [HPE Aruba Networking Developer Hub](https://developer.arubanetworks.com/new-central/)의 최신 레퍼런스로 확인한 뒤 `endpoints.py`에 확정한다. 경로가 바뀌어도 `endpoints.py`와 collectors의 정규화 함수만 고치면 된다.

| 수집 대상 | Central 엔드포인트(가정) | 방식 | 대시보드 기능 |
|---|---|---|---|
| 사이트 | `GET /network-config/v1alpha1/sites` | 전체 페이지 | 사이트 목록 |
| 장비 인벤토리·상태 | `GET /network-monitoring/v1alpha1/devices` (deviceType 필터) | 전체 페이지 | ① Up/Down |
| 스위치 상세 | `GET /network-monitoring/v1alpha1/switches` | 전체 페이지 | ① 역할 분류 보조 |
| AP 상세 | `GET /network-monitoring/v1alpha1/aps` | 전체 페이지 | ① |
| 게이트웨이 상세 | `GET /network-monitoring/v1alpha1/gateways` | 전체 페이지 | ① UBT/무선 분류 보조 |
| 클라이언트 수 | `GET /network-monitoring/v1alpha1/clients?limit=1&filter=...` → 응답 `total`만 사용 | 사이트×유형별 1회 | ② |
| 스위치 인터페이스 | `GET /network-monitoring/v1alpha1/switch/{serial}/interfaces` | 스위치당 1~2페이지 | ③ 포트 사용률, 트래픽 |
| 애플리케이션 사용량 | `GET /network-monitoring/v1alpha1/applications` (site, 기간 필터) | 사이트×유형별 | ④ |
| 알람 | `GET /network-notifications/v1alpha1/alerts` (status, 기간 필터) | 증분(마지막 수집 시각 이후) | ⑤ |

**클라이언트 수를 세는 방법:** 클라이언트 전체 목록(수천 건)을 페이징하지 않는다. `limit=1`로 요청하고 응답의 `total`만 읽어 **사이트×(wired|wireless)당 1회 호출**로 끝낸다. 사이트 헬스 요약 엔드포인트가 클라이언트 수를 주면 그쪽을 우선 쓴다.

## 4. 폴링 스케줄과 API 호출 예산

### 4.1 기본 스케줄 (환경 변수로 조정)

가정: 사이트 4개, 장비 834대, page size 100, Core+Agg 스위치 약 20대.

| 잡 | 기본 주기 | 1회 호출 수(추정) | 일일 호출 수 |
|---|---|---|---|
| `poll_sites` | 60분 | 1 | 24 |
| `poll_devices` (상태) | 2분 | ~10 | 7,200 |
| `poll_clients` (카운트) | 5분 | 사이트 4 × 2 = 8 | 2,304 |
| `poll_alerts` (증분) | 1분 | 1~2 | ~2,000 |
| `poll_key_ports` (Core/Agg 트래픽) | 5분 | ~20 | 5,760 |
| `poll_all_ports` (전체 포트 사용률) | 60분 | ~180 | 4,320 |
| `poll_apps` | 15분 | 8 | 768 |
| **합계** | | | **약 22,000/일** |

### 4.2 예산 관리 방식
- `CENTRAL_MAX_RPS`(기본 5)는 **순간 속도**를, `CENTRAL_DAILY_BUDGET`(0이면 무제한)은 **일일 상한**을 제한한다.
- 일일 사용량이 예산의 80%를 넘으면 경고 로그를 남기고 `/system/poller-status`에 표시한다. 100%에 도달하면 우선순위가 낮은 잡(`poll_all_ports` → `poll_apps` → `poll_key_ports`)부터 다음 날 0시(UTC)까지 건너뛴다. `poll_devices`와 `poll_alerts`는 끝까지 유지한다.
- **실제 계정의 API 한도는 테넌트/라이선스마다 다르므로** 운영 전에 GreenLake/Central 콘솔에서 확인하고 위 주기를 조정한다. (확인이 필요한 사항은 `docs/PROGRESS.md`의 "결정 필요 사항"에 정리되어 있다.)

## 5. 장비 분류 규칙

Central은 스위치의 네트워크 계층(Core/Agg/Access)이나 게이트웨이 용도(UBT/무선)를 표준 필드로 주지 않는다. 그래서 다음 우선순위로 분류한다.

1. **수동 지정** (`devices.role_source = 'manual'`): 관리자가 대시보드에서 지정한 값. 폴링해도 덮어쓰지 않는다.
2. **이름 정규식** (환경 변수): 예) `SWITCH_CORE_REGEX='(?i)(^|[-_])(core|cs)\d*([-_]|$)'`
3. **Central 메타데이터 보조:** 스위치 모델(예: CX 8xxx/9xxx는 Core 후보), 스택 여부, 게이트웨이 클러스터명
4. 아무 규칙에도 해당하지 않으면 스위치는 `access`, 게이트웨이는 `unknown`이 된다. 대시보드에 "미분류" 표시가 뜬다.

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
- 생성 규모(환경 변수): 사이트 `MOCK_SITE_COUNT`(4), 스위치 180(Core 4 / Agg 16 / Access 160), GW 4(UBT 2 / 무선 2), AP 650
- 이름은 모두 가상 이름이다(예: `SITE-A`, `A-CORE-01`, `A-B2F-ACC-03`). 실제 사이트명을 쓰지 않는다.
- **결정성:** `MOCK_SEED`로 인벤토리를 고정한다. 지표는 시각 기반 함수(업무시간 피크, 점심 저점, 야간 저점 사인 곡선 + 노이즈)로 만들어 새로고침해도 자연스럽게 이어진다.
- **장애 시뮬레이션:** AP 약 1~2%, Access 스위치 약 1%가 무작위로 down된다. 일정 시간 뒤 복구되며 그에 맞는 알람이 생기고 cleared 처리된다.
- **429 주입:** `MOCK_RATE_LIMIT_PROB`(기본 0.02) 확률로 `429 + Retry-After`를 응답해 백오프 경로를 항상 실행한다.
- Mock 응답의 JSON 구조는 실제 Central 응답 구조를 따른다(`items`/`next`/`total`). 그래서 실제 API로 바꿔도 collectors 코드는 그대로 쓴다.

## 8. 보안 설계 요약

| 항목 | 설계 |
|---|---|
| 비밀번호 | argon2id (argon2-cffi 기본 파라미터 이상), 최소 길이 12자 |
| 세션 | Access JWT(HS256, 30분)는 응답 body로 받아 프론트 메모리에 보관한다. Refresh JWT(7일)는 `HttpOnly; Secure; SameSite=Strict` 쿠키(`path=/api/v1/auth`)에 담는다 |
| 로그인 보호 | 사용자명+IP 기준 실패 5회/10분이면 일시 잠금(인메모리 + DB `failed_login_count`) |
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
