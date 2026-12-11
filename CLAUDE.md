# CLAUDE.md — Central API Dashboard

이 파일은 이 저장소에서 작업하는 Claude(및 사람 개발자)를 위한 **프로젝트 규칙서**다.
새 환경에서 작업을 이어갈 때는 **반드시 `docs/PROGRESS.md`를 먼저 읽고** 현재 Phase와 다음 작업을 확인한다.

---

## 1. 프로젝트 개요

HPE New Central(HPE GreenLake 플랫폼) REST API에서 데이터를 **읽기 전용으로** 수집해 사내 NOC 운영 대시보드로 보여주는 모노레포.

- 대상 규모: 스위치 약 180대(Core/Aggregation/Access), 게이트웨이 4대(UBT 2대, 무선 2대), AP 600~700대, 사이트 3~5개
- 핵심 원칙: **프론트엔드는 HPE Central을 절대 직접 호출하지 않는다.** Poller가 수집해 PostgreSQL에 저장하고, 대시보드는 DB만 읽는다.

```
[HPE GreenLake SSO] ←(POST token만)─┐
[HPE New Central API] ←(GET만)──── [poller 컨테이너] ──write──> [PostgreSQL]
                                                                      │ read
[브라우저] ──HTTPS──> [nginx] ──/api──> [api 컨테이너(FastAPI)] ───────┘
                          └──/────> 정적 프론트엔드(React)
```

자세한 내용: `docs/ARCHITECTURE.md`, `docs/DB_SCHEMA.md`, `docs/API_SPEC.md`

## 2. 절대 규칙 (위반 금지)

### 2.1 HPE Central Read-Only
1. HPE Central로 나가는 HTTP 요청은 **`GET`만** 허용한다.
2. **유일한 예외:** GreenLake SSO 토큰 엔드포인트(`HPE_TOKEN_URL`)에 보내는 OAuth2 `POST`(client_credentials).
3. 이 규칙은 리뷰가 아니라 **코드로 강제**한다:
   - `backend/app/central/readonly.py`의 `ReadOnlyTransport`가 모든 요청을 가로채, 허용되지 않은 메서드/URL이면 요청을 내보내기 전에 `ReadOnlyViolationError`를 발생시킨다.
   - `CentralClient`의 공개 메서드는 `get()`과 `paginate()`뿐이다. `post/put/patch/delete` 메서드는 **만들지 않는다**.
   - `scripts/check_readonly.py`가 CI에서 `backend/app/{central,collectors,scheduler,mock}`를 AST로 스캔해 쓰기 계열 호출을 찾으면 빌드를 실패시킨다. `api/`, `services/`가 `app.central`을 import해도 실패시킨다.
   - `backend/tests/unit/test_readonly.py`가 차단 동작을 검증한다. 이 테스트를 지우거나 skip하지 않는다.
4. 장비 리부트, 포트 shut/no shut, 설정 push, 펌웨어 업그레이드, 알람 acknowledge 같은 **Central 쪽 상태를 바꾸는 기능이나 엔드포인트는 어떤 형태로도 구현하지 않는다.** 요청을 받더라도 이 규칙을 근거로 거절한다.
5. 대시보드 자체 DB에 쓰는 기능(로컬 사용자 관리, 장비 역할 수동 지정 등)은 허용한다. 이 기능은 Central을 호출하지 않는다.

### 2.2 시크릿
- HPE Client ID/Secret, DB 비밀번호, JWT Secret, 관리자 초기 비밀번호는 **환경 변수로만** 주입한다. 코드, 테스트 픽스처, 문서 예시, 커밋 메시지에 실제 값을 넣지 않는다.
- `.env`는 커밋하지 않는다(.gitignore). 새 변수를 추가하면 **반드시 `.env.example`에 같이 추가**한다(값은 비우거나 placeholder).
- **이 저장소는 Public이다.** 실제 사이트명, 사내 호스트명/IP, 장비 시리얼, 테넌트 ID도 커밋하지 않는다. Mock 데이터는 가상의 이름만 쓴다.
- CI/CD의 민감 정보는 GitHub Secrets(`${{ secrets.X }}`)로만 참조한다.

### 2.3 인증
- 대시보드 로그인은 로컬 계정 + JWT만 쓴다. AD/LDAP 연동은 하지 않는다.
- 비밀번호는 **argon2id**(`argon2-cffi`)로 해싱한다. 평문 비밀번호는 로그로 남기지 않는다.
- 초기 관리자 계정은 `ADMIN_USERNAME`/`ADMIN_PASSWORD`로 시드한다. users 테이블이 비어 있을 때만 생성한다.
- `/api/v1/system/health`와 `/api/v1/auth/login`, `/api/v1/auth/refresh`를 제외한 모든 API는 인증이 필요하다.

## 3. 기술 스택

| 영역 | 스택 |
|---|---|
| Backend | Python 3.11+, FastAPI, SQLAlchemy 2.x (async, asyncpg), Alembic, APScheduler 3.x, httpx, pydantic-settings, argon2-cffi, PyJWT |
| DB | PostgreSQL 16 |
| Frontend | React 19 + Vite 8 + TypeScript 6.0 (strict), Tailwind CSS 4, Recharts 3, TanStack Query v5, React Router, Node.js 22.22+ |
| 인프라 | Docker, Docker Compose, Nginx(리버스 프록시 + 정적 서빙) |
| CI/CD | GitHub Actions, GHCR, SSH 배포 |

## 4. 디렉토리 구조 (요약)

```
backend/app/
  core/        설정(pydantic-settings), 보안(JWT, argon2), 로깅
  db/          async 엔진/세션, Base
  models/      SQLAlchemy ORM 모델
  schemas/     Pydantic 요청/응답 스키마
  api/v1/      FastAPI 라우터 (DB만 읽음. Central 호출 금지)
  services/    대시보드 조회·집계 로직
  central/     HPE Central 클라이언트 (auth, readonly, client, pagination, ratelimit, endpoints)
  mock/        Mock 데이터 생성기 + httpx MockTransport (가짜 Central)
  collectors/  Central 응답 → 정규화 → DB upsert (장비/클라이언트/포트/앱/알람)
  scheduler/   APScheduler 기반 poller 진입점 (`python -m app.scheduler`)
frontend/src/  api/, components/, features/, hooks/, pages/, lib/
docker/        Dockerfile들, nginx 설정
scripts/       check_readonly.py 등 보조 스크립트
docs/          설계 문서 + PROGRESS.md(진행 상황)
```

## 5. 아키텍처 규칙

- **계층 의존 방향:** `api → services → models/db`, `scheduler → collectors → central + models/db`. `api/`와 `services/`는 `central/`을 import하지 않는다.
- **poller와 api는 별도 프로세스(컨테이너)다.** 같은 이미지에서 진입점만 다르다. uvicorn 워커 수와 무관하게 폴링이 중복되지 않게 한다. poller는 시작할 때 PostgreSQL advisory lock을 잡아 단일 인스턴스를 보장한다.
- **Mock 모드는 transport 계층에서 구현한다.** `USE_MOCK_DATA=true`이면 `CentralClient`에 `MockCentralTransport`(httpx.MockTransport)를 주입한다. collectors, pagination, 재시도, 토큰 로직은 실제와 똑같은 코드 경로를 탄다. collectors 안에 `if mock:` 분기를 넣지 않는다.
- **Central 엔드포인트 경로는 `central/endpoints.py` 한 곳에만 정의한다.** Central 응답 필드명에 대한 지식은 `collectors/normalize.py` 한 곳에만 둔다(엔드포인트마다 필드명과 enum이 조금씩 다르다. 예: `ONLINE` vs `Online`).
- 장비 분류(Core/AGG/ACC, UBT/WLC, 건물/층)는 고객사 명명 규칙 정규식(`.env`)으로 한다. 규칙은 `docs/ARCHITECTURE.md` §5에 있다.
- Central 응답은 collectors에서 **내부 정규화 모델로 변환한 뒤** 저장한다. 원본은 디버깅용으로 `raw`(JSONB)에 저장할 수 있지만, API 응답에 원본 필드를 그대로 노출하지 않는다.
- 모든 시각은 DB에 **UTC `timestamptz`**로 저장한다. 표시용 변환(Asia/Seoul)은 프론트엔드에서 한다.

## 6. HPE Central 클라이언트 규칙

- **토큰:** `expires_in`에서 `TOKEN_REFRESH_MARGIN_S`(기본 300초)를 뺀 시점에 선제 갱신한다. 401을 받으면 토큰을 1회 강제 갱신하고 재시도한다. 동시에 여러 요청이 갱신하지 않도록 `asyncio.Lock`을 쓴다.
- **Rate limit:** Central 한도는 계정 전체 초당 10회이고, 시간당 한도는 `X-RateLimit-*` 헤더로 온다. 토큰 버킷(`CENTRAL_MAX_RPS`, 기본 5)으로 요청 속도를 미리 제한하고, 헤더의 남은 비율이 `CENTRAL_QUOTA_RESERVE_PCT`보다 낮아지면 우선순위가 낮은 잡을 건너뛴다. 429/503을 받으면 `Retry-After`를 우선 따르고, 없으면 지수 백오프에 full jitter를 적용한다(`min(BACKOFF_MAX, BASE * 2^attempt) * random()`). 최대 `CENTRAL_MAX_RETRIES`회 재시도한다.
- **재시도 대상:** 429, 500, 502, 503, 504, 네트워크 타임아웃. 4xx(401 제외)는 재시도하지 않는다.
- **Pagination:** 반드시 `paginate()` 제너레이터를 쓴다. 응답의 `next` 커서(또는 `offset`/`total`)로 끝까지 순회하고, 무한 루프 방지를 위해 `max_pages` 안전장치를 둔다.
- **API 사용량 관측:** 모든 호출 수, 429 횟수, 재시도 횟수를 `poll_runs`에 기록한다.

## 7. 코딩 컨벤션

### 공통
- 코드, 식별자, 코드 주석은 **영어**로 쓴다. 문서(`docs/`, README, CLAUDE.md)와 커밋 본문 설명은 한국어로 써도 된다.
- 커밋 메시지는 Conventional Commits 형식(`feat:`, `fix:`, `docs:`, `chore:`, `test:`, `ci:`, `refactor:`)을 따른다.

### Backend (Python)
- 포맷/린트: `ruff format` + `ruff check` (line-length 100). 타입 힌트를 필수로 단다. `mypy`는 권장한다.
- 모든 I/O는 async로 작성한다(`AsyncSession`, `httpx.AsyncClient`). 이벤트 루프에서 블로킹 호출을 하지 않는다.
- 설정은 `app.core.config.Settings`(pydantic-settings) 하나로만 읽는다. 코드에서 `os.environ`을 직접 읽지 않는다.
- DB 스키마 변경은 반드시 Alembic 마이그레이션으로 한다. `Base.metadata.create_all()`은 테스트에서만 쓴다.
- 대량 저장은 `INSERT ... ON CONFLICT DO UPDATE`(upsert)와 배치(`executemany`)로 한다. 장비 850대를 행 단위로 커밋하지 않는다.
- 로깅은 구조화 로그(JSON)를 쓴다. 토큰, 비밀번호, Authorization 헤더는 로그에 남기지 않는다.
- 테스트: `pytest` + `pytest-asyncio`. Central 연동 테스트는 `MockCentralTransport`나 `respx`를 쓰고 실제 네트워크에 붙지 않는다.

### Frontend (TypeScript)
- `strict: true`를 켠다. `any`를 금지한다(불가피하면 `unknown`과 타입 가드를 쓴다).
- 서버 상태는 **TanStack Query만** 쓴다(`refetchInterval`로 자동 새로고침). 전역 상태 라이브러리는 꼭 필요할 때만 쓴다.
- API 호출은 `src/api/` 모듈에 모은다. 컴포넌트에서 fetch를 직접 하지 않는다.
- 스타일은 Tailwind만 쓰고, 다크/라이트 모드는 `class` 전략을 쓴다. 상태 색상(up/down/critical/major/minor)은 디자인 토큰 한 곳에서 정의한다.
- 린트: `eslint` + `prettier`. 빌드는 `tsc -b && vite build`이다(`npm run build`). 디자인 토큰(색, 상태색)은 `src/index.css` 한 곳에 있다.

## 8. 자주 쓰는 명령

```bash
# --- Backend 개발 환경 (pip 또는 uv 둘 다 가능; pyproject는 PEP 621 표준) ---
cd backend
python3 -m venv .venv && .venv/bin/pip install -e ".[dev,localdb]"   # localdb = Docker 없이 쓰는 내장 PostgreSQL
# (uv 사용 시) uv venv && uv pip install -e ".[dev,localdb]"

# 테스트: 단위 테스트는 외부 의존이 없다. 통합 테스트는 PostgreSQL을 자동으로 고른다.
#   TEST_DATABASE_URL이 있으면 그 DB를, 없고 pgserver가 설치되어 있으면 내장 PG를 쓰고, 둘 다 없으면 skip한다.
.venv/bin/pytest -q
.venv/bin/ruff check . && .venv/bin/ruff format --check .
python3 ../scripts/check_readonly.py

# DB 마이그레이션 (DATABASE_URL 또는 POSTGRES_* 환경 변수 사용)
.venv/bin/alembic upgrade head
.venv/bin/alembic revision --autogenerate -m "describe change"   # 생성 후 반드시 검토
.venv/bin/alembic check                                            # 모델과 마이그레이션 차이 검출

# 로컬 실행 (Mock 모드). Phase 4 이후에는 docker compose로 대체한다.
.venv/bin/uvicorn app.main:app --reload --port 8000    # API  → http://localhost:8000/api/v1/docs
.venv/bin/python -m app.scheduler                      # Poller (별도 프로세스)

# --- Frontend (Phase 3 이후) ---
cd frontend && npm ci && npm run dev
npm run lint && npm run build
```

## 9. 작업 방식

- Phase 단위로 진행하고, 각 Phase가 끝나면 `docs/PROGRESS.md`를 갱신한 뒤 커밋하고 push한다.
- 새 Central 엔드포인트를 추가하면 `docs/ARCHITECTURE.md`의 "Central API 매핑" 표와 API 호출 예산(budget) 계산을 같이 갱신한다.
- 백엔드 API를 바꾸면 `docs/API_SPEC.md`를 같은 커밋에서 갱신한다.
