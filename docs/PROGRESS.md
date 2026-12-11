# 진행 상황 (Handoff 문서)

> 새 시스템에서 이어서 개발할 때는 이 문서 → `CLAUDE.md` → 해당 Phase의 설계 문서 순서로 읽는다.
> Claude Code에게는 "docs/PROGRESS.md 읽고 다음 Phase 이어서 진행해줘"라고 요청하면 된다.

## 이어서 작업하는 방법

```bash
git clone https://github.com/dreamksd/Central-api-dashboard-project.git
cd Central-api-dashboard-project
cp .env.example .env        # 값 채우기 (USE_MOCK_DATA=true면 HPE 자격 증명 불필요)
cd backend && python3 -m venv .venv && .venv/bin/pip install -e ".[dev,localdb]"
.venv/bin/pytest -q         # 83 tests (통합 테스트는 내장 PostgreSQL을 자동으로 띄운다)
cd ../frontend && npm ci && npm run lint && npm run build
# 필요 도구: git, Python 3.11+, Node.js 22.22+ (Phase 4: Docker + Compose v2)
```

**로컬에서 화면까지 띄우기 (Mock 모드, Docker 없이):**
```bash
# 터미널 1: API   (DATABASE_URL, JWT_SECRET(32자 이상), ADMIN_PASSWORD, COOKIE_SECURE=false 를 .env에 설정)
cd backend && .venv/bin/uvicorn app.main:app --port 8000
# 터미널 2: Poller
cd backend && .venv/bin/python -m app.scheduler
# 터미널 3: 프론트 (Vite가 /api를 localhost:8000으로 프록시)
cd frontend && npm run dev     # → http://localhost:5173
```

## Phase 현황

| Phase | 내용 | 상태 |
|---|---|---|
| 1 | 설계 및 초기화 (구조, CLAUDE.md, ERD, API 명세) | ✅ 완료 (2026-12-11) |
| 2 | 백엔드 & HPE API 수집기 | ✅ 완료 (2026-12-11) |
| 3 | 프론트엔드 대시보드 (로그인, NOC UI, 다크/라이트, 5대 위젯, 자동 새로고침) | ✅ 완료 (2026-12-11) — 사용자 확인 대기 |
| 4 | 컨테이너화 & CI/CD (Dockerfile, compose, nginx, ci.yml, cd.yml, README 운영 가이드) | ⏳ 다음 |

## Phase 3 산출물 (frontend/ + 백엔드 변경)

### 사용자 요구사항 반영 (Phase 2 → 3)
- **트래픽은 지정 포트 4개만**: DC1-CORE `1/3/11`(유선트래픽-01), `1/4/11`(무선트래픽-01), DC2-CORE `1/3/11`(유선트래픽-02), `1/4/11`(무선트래픽-02).
  `TRAFFIC_PORTS` 환경 변수로 바꿀 수 있다. `poll_key_ports`(Core/AGG 업링크 전체)를 `poll_traffic`(포트당 1회, 5분마다 4회)으로 바꿨다. 시간당 호출이 약 850회에서 약 530회로 줄었다.
- **앱 사용량은 유선/무선 구분 없이** 앱별 합계만: `app_usage_samples.connection_type` 컬럼과 `APP_SPLIT_BY_CONNECTION`을 없앴다.
- API: `/switches/traffic/top`을 없애고 `/traffic/monitored`, `/traffic/monitored/trend`, `/devices/status-map`을 추가했다.
- DB: `switch_ports.central_interface_id`를 추가했다. 배포 전이라 `0001_initial` 마이그레이션을 다시 생성했다(이미 DB를 만든 개발 환경은 `alembic downgrade base && alembic upgrade head`).
- Mock: 코어를 `DC1-CORE`/`DC2-CORE` 섀시 2대(포트 `1/슬롯/포트`)로 바꿨다. Access 156대.
- API는 이제 `JWT_SECRET`이 없거나 32자 미만이면 시작할 때 바로 실패한다(예전에는 첫 로그인에서 500이 났다).

### 프론트엔드 구성
| 영역 | 파일 | 비고 |
|---|---|---|
| 빌드 | `package.json`, `vite.config.ts`, `tsconfig*.json`, `eslint.config.js` | React 19, Vite 8, TS 6.0(strict, `noUncheckedIndexedAccess`), Tailwind 4, ESLint 10. TS 7은 typescript-eslint가 아직 지원하지 않아 6.0에 고정했다 |
| API | `src/api/{client,queries,types}.ts` | fetch 래퍼(401이면 refresh 쿠키로 1회 재발급, single-flight), TanStack Query 훅. 대시보드 백엔드만 호출한다 |
| 인증 | `src/auth/*`, `pages/LoginPage.tsx` | access token은 메모리에만 둔다. 새로고침하면 refresh 쿠키로 세션을 복원한다 |
| 디자인 토큰 | `src/index.css` | 다크(기본)/라이트 CSS 변수. 상태색(good/warning/serious/critical)은 한 곳에서 정의하고 항상 아이콘+텍스트와 같이 쓴다. 차트 색(파랑/주황)은 dataviz 검증 스크립트로 두 모드 모두 확인했다 |
| 대시보드 | `src/features/dashboard/*` | ① LED 매트릭스(장비 834대를 점 하나씩, 장애는 빨간색 깜빡임) + 장애 장비 목록 ② 유선/무선 클라이언트 현재값+추이 ③ 코어 트래픽 4포트 small multiples(공통 y축) + 포트 사용률 ④ 앱별 사용량 Top 10(+체감 품질) ⑤ 실시간 알람 피드(심각도 필터) |
| 페이지 | `src/pages/*` | 장비 목록/상세(포트 표, 포트 트래픽, 관리자 역할 지정), 알람 기록(커서 페이지), 수집 상태(poller, API 사용량), 사용자 관리(admin), 계정(비밀번호 변경) |
| 새로고침 | `src/api/queries.ts` | 요약/장비/알람 30초, 클라이언트/포트/트래픽 60초, 앱 5분. 탭이 보이지 않으면 멈춘다. 패널마다 데이터 신선도("n분 전", 지연이면 노란색) 표시 |

검증: `tsc -b`, `eslint --max-warnings 0`, `vite build` 통과. 실제 API + poller + Vite dev 서버를 띄우고 Playwright로 로그인부터 모든 페이지를 다크/라이트, 1920px/390px(모바일)에서 캡처해 확인했다(콘솔 오류 없음; 로그인 전 세션 복원 시도의 401만 있음).

## Phase 2 산출물 (backend/)
| 영역 | 파일 | 비고 |
|---|---|---|
| 설정 | `app/core/config.py` | pydantic-settings. env를 읽는 유일한 곳. live 모드는 필수 값을 검증한다 |
| 보안 | `app/core/security.py` | argon2id 해싱, JWT access/refresh(+token_version 폐기) |
| DB | `app/models/*`, `alembic/versions/0001_initial.py` | 12개 테이블. upgrade/downgrade/check 검증 완료 |
| Central 클라이언트 | `app/central/{readonly,auth,ratelimit,retry,client,endpoints,factory}.py` | GET만 허용(transport에서 강제), 토큰 선제 갱신, 토큰 버킷, 429/5xx 백오프, cursor/offset 페이지 처리, quota 헤더 추적 |
| Mock | `app/mock/{generator,transport}.py` | 834대 규모, 고객사 명명 규칙, 시간대별 패턴, 장애·알람 시뮬레이션, 429 주입 |
| 수집기 | `app/collectors/*` | 사이트, 장비(상태 이벤트, 집계), 클라이언트 수, 포트, 모니터링 포트 트래픽, 앱, 알람, 보존기간 정리 |
| Poller | `app/scheduler/{__main__,runner}.py` | advisory lock(단일 실행 보장), poll_runs 기록, quota 기반 skip, graceful shutdown |
| REST API | `app/api/v1/*`, `app/services/*` | `docs/API_SPEC.md` 전체 구현 (+ group_by=building) |
| 테스트 | `tests/unit` 57개, `tests/integration` 26개 (Phase 3 기준) | 모두 통과 |
| 정적 검사 | `scripts/check_readonly.py` | AST 기반. 주입한 위반을 잡아내는 것까지 검증했다 |

검증한 시나리오: 실제 `uvicorn` + `python -m app.scheduler` 2개를 동시에 실행했다 → 두 번째 poller는 lock을 기다리고, 관리자 시드, 로그인, 요약 API, 데이터 신선도 표시가 정상 동작했다. 종료 시 실행 중이던 잡은 `failed (Cancelled)`로 기록된다.

## Phase 1 → 2에서 바뀐 설계 (API 검증 결과 반영)
- Central API 경로를 `v1alpha1`에서 **`v1`**로 확정했다(`docs/ARCHITECTURE.md` §3.5).
- 일일 고정 예산(`CENTRAL_DAILY_BUDGET`)을 없앴다 → **시간당 quota 헤더 기반 자동 조절**(`CENTRAL_QUOTA_RESERVE_PCT`).
- 고객사 명명 규칙을 반영했다: `*-CORE`, `건물-AGG-n`, `건물-ACC-n`, `건물-층-AP-n`, `UBT-n`, `WLC-n`. devices 테이블에 `building`/`floor` 컬럼을 추가했다.
- `pg_trgm` 인덱스를 없앴다(장비 850대 규모에서는 필요 없고, 확장 의존도 없앤다).

## Phase 4 작업 계획 (다음 단계)
1. `docker/`: backend 이미지(API와 poller가 같은 이미지, 진입점만 다름), frontend 멀티 스테이지 빌드 → nginx 정적 서빙 + `/api` 리버스 프록시
2. `docker-compose.yml`: postgres(볼륨, healthcheck), migrate(일회성 `alembic upgrade head`), api, poller, nginx. 내부 VM용 `.env` 사용
3. `.github/workflows/ci.yml`: ruff, check_readonly, pytest(postgres 서비스), eslint, tsc, vite build
4. `.github/workflows/cd.yml`: GHCR 푸시 → SSH 배포(`docker compose pull && up -d`). 비밀값은 `${{ secrets.X }}`로만 참조
5. README: 설치, 배포, 운영(백업, 로그, 업그레이드, live 모드 전환) 가이드
6. 이 PC의 Docker 설치(사용자가 `sudo`로 직접 실행, 명령은 이전 대화에서 안내함)

## 결정 필요 사항 / 확인 사항
| # | 항목 | 현재 상태 |
|---|---|---|
| D1 | 테넌트 Central API 시간당 한도 | 미확인 → 응답 헤더로 자동 감지해 조절. 운영 시작 후 `/system/poller-status`에서 확인 |
| D2 | 스위치/AP 명명 규칙 | ✅ 반영 완료 |
| D3 | 게이트웨이 UBT/무선 구분 | ✅ 반영 완료 (`UBT-n` / `WLC-n`) |
| D4 | Application Visibility | ✅ 사용 가능. 유선/무선 구분 없이 앱별 합계만 쓰기로 확정 |
| D8 | 트래픽 모니터링 대상 | ✅ DC1/DC2-CORE `1/3/11`(유선), `1/4/11`(무선) 4개 포트 (`TRAFFIC_PORTS`) |
| D5 | nginx TLS 인증서 (사내 CA / 자체 서명 / HTTP만) | Phase 4 전에 결정 |
| D6 | 시계열 보존 기간 | 30일 (기본값) |
| D7 | interface-trends 바이트 값이 delta인지 counter인지 | ⚠ 실제 테넌트 연결 후 확인 → `CENTRAL_TREND_BYTES_MODE` |

## 실제 API 연결 시 체크리스트 (live 모드 전환)
1. GreenLake에서 New Central용 API 클라이언트를 **읽기 전용 역할**로 발급받는다
2. `.env`: `USE_MOCK_DATA=false`, `HPE_CLIENT_ID/SECRET`, `CENTRAL_BASE_URL`(Central > API Gateway)
3. poller 로그와 `/system/poller-status`에서 잡이 모두 `success`인지, `quota_*` 값이 나오는지 확인한다
4. 장비 분류 결과(`/devices?device_class=...`)가 명명 규칙대로 나오는지 확인한다. 예외 장비는 역할을 수동으로 지정한다
5. 대시보드 "코어 트래픽" 4개 포트 값이 Central 장비 화면 값과 비슷한지 확인한다(D7). 포트를 못 찾으면 `poll_traffic`이 `partial`로 기록되고 오류에 장비명이 나온다

## 변경 이력
- 2026-12-11: Phase 1 완료 — 설계 문서 및 저장소 초기화
- 2026-12-11: Phase 2 완료 — 백엔드, Central 읽기 전용 클라이언트, Mock, Poller, REST API, 테스트 80개
- 2026-12-11: Phase 3 완료 — 프론트엔드 대시보드, 트래픽 포트 지정/앱 합계로 백엔드 변경, 테스트 83개
