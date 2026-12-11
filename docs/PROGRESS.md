# 진행 상황 (Handoff 문서)

> 새 시스템에서 이어서 개발할 때는 이 문서 → `CLAUDE.md` → 해당 Phase의 설계 문서 순서로 읽는다.
> Claude Code에게는 "docs/PROGRESS.md 읽고 다음 Phase 이어서 진행해줘"라고 요청하면 된다.

## 이어서 작업하는 방법

```bash
git clone https://github.com/dreamksd/Central-api-dashboard-project.git
cd Central-api-dashboard-project
cp .env.example .env        # 값 채우기 (USE_MOCK_DATA=true면 HPE 자격 증명 불필요)
cd backend && python3 -m venv .venv && .venv/bin/pip install -e ".[dev,localdb]"
.venv/bin/pytest -q         # 80 tests (통합 테스트는 내장 PostgreSQL을 자동으로 띄운다)
# 필요 도구: git, Python 3.11+ (Phase 3: Node.js 20+, Phase 4: Docker + Compose v2)
```

## Phase 현황

| Phase | 내용 | 상태 |
|---|---|---|
| 1 | 설계 및 초기화 (구조, CLAUDE.md, ERD, API 명세) | ✅ 완료 (2026-12-11) |
| 2 | 백엔드 & HPE API 수집기 | ✅ 완료 (2026-12-11) — 사용자 확인 대기 |
| 3 | 프론트엔드 대시보드 (로그인, NOC UI, 다크/라이트, 5대 위젯, 자동 새로고침) | ⏳ 다음 |
| 4 | 컨테이너화 & CI/CD (Dockerfile, compose, nginx, ci.yml, cd.yml, README 운영 가이드) | ⏳ 대기 |

## Phase 2 산출물 (backend/)
| 영역 | 파일 | 비고 |
|---|---|---|
| 설정 | `app/core/config.py` | pydantic-settings. env를 읽는 유일한 곳. live 모드는 필수 값을 검증한다 |
| 보안 | `app/core/security.py` | argon2id 해싱, JWT access/refresh(+token_version 폐기) |
| DB | `app/models/*`, `alembic/versions/0001_initial.py` | 12개 테이블. upgrade/downgrade/check 검증 완료 |
| Central 클라이언트 | `app/central/{readonly,auth,ratelimit,retry,client,endpoints,factory}.py` | GET만 허용(transport에서 강제), 토큰 선제 갱신, 토큰 버킷, 429/5xx 백오프, cursor/offset 페이지 처리, quota 헤더 추적 |
| Mock | `app/mock/{generator,transport}.py` | 834대 규모, 고객사 명명 규칙, 시간대별 패턴, 장애·알람 시뮬레이션, 429 주입 |
| 수집기 | `app/collectors/*` | 사이트, 장비(상태 이벤트, 집계), 클라이언트 수, 포트, 업링크 트래픽, 앱, 알람, 보존기간 정리 |
| Poller | `app/scheduler/{__main__,runner}.py` | advisory lock(단일 실행 보장), poll_runs 기록, quota 기반 skip, graceful shutdown |
| REST API | `app/api/v1/*`, `app/services/*` | `docs/API_SPEC.md` 전체 구현 (+ group_by=building, source_connection_type) |
| 테스트 | `tests/unit` 55개, `tests/integration` 25개 | 모두 통과 |
| 정적 검사 | `scripts/check_readonly.py` | AST 기반. 주입한 위반을 잡아내는 것까지 검증했다 |

검증한 시나리오: 실제 `uvicorn` + `python -m app.scheduler` 2개를 동시에 실행했다 → 두 번째 poller는 lock을 기다리고, 관리자 시드, 로그인, 요약 API, 데이터 신선도 표시가 정상 동작했다. 종료 시 실행 중이던 잡은 `failed (Cancelled)`로 기록된다.

## Phase 1 → 2에서 바뀐 설계 (API 검증 결과 반영)
- Central API 경로를 `v1alpha1`에서 **`v1`**로 확정했다(`docs/ARCHITECTURE.md` §3.5).
- 일일 고정 예산(`CENTRAL_DAILY_BUDGET`)을 없앴다 → **시간당 quota 헤더 기반 자동 조절**(`CENTRAL_QUOTA_RESERVE_PCT`).
- 고객사 명명 규칙을 반영했다: `*-CORE`, `건물-AGG-n`, `건물-ACC-n`, `건물-층-AP-n`, `UBT-n`, `WLC-n`. devices 테이블에 `building`/`floor` 컬럼을 추가했다.
- `pg_trgm` 인덱스를 없앴다(장비 850대 규모에서는 필요 없고, 확장 의존도 없앤다).

## Phase 3 작업 계획 (다음 단계)
1. `frontend/`: Vite + React 18 + TS(strict) + Tailwind(class 다크모드) + TanStack Query v5 + Recharts + React Router
2. 인증: 로그인 페이지, access token은 메모리에 보관, refresh 쿠키로 자동 재발급하는 인터셉터, 401 처리
3. NOC 메인 대시보드: KPI 카드 → ① 사이트/건물별 Up/Down 매트릭스와 장애 장비 → ② 유선/무선 클라이언트 추이 → ③ 포트 사용률과 업링크 Top 트래픽 → ④ 유선/무선 앱 Top N 도넛(+체감 품질) → ⑤ 알람 피드(심각도 필터)
4. 상세 페이지: 장비 목록/상세, 알람 전체, 시스템(poller) 상태, 사용자 관리(admin), 장비 역할 수동 지정(admin)
5. 데이터 신선도 배지(`data_as_of`, `stale`), 자동 새로고침(`refetchInterval`), 화면이 보이지 않으면 일시 정지
6. Vite dev proxy `/api` → `localhost:8000`

## 결정 필요 사항 / 확인 사항
| # | 항목 | 현재 상태 |
|---|---|---|
| D1 | 테넌트 Central API 시간당 한도 | 미확인 → 응답 헤더로 자동 감지해 조절. 운영 시작 후 `/system/poller-status`에서 확인 |
| D2 | 스위치/AP 명명 규칙 | ✅ 반영 완료 |
| D3 | 게이트웨이 UBT/무선 구분 | ✅ 반영 완료 (`UBT-n` / `WLC-n`) |
| D4 | Application Visibility | ✅ 사용 가능(사용자 확인). ⚠ 유선/무선 구분 필터는 실제 API에서 확인 필요(거부되면 자동으로 합계로 전환) |
| D5 | nginx TLS 인증서 (사내 CA / 자체 서명 / HTTP만) | Phase 4 전에 결정 |
| D6 | 시계열 보존 기간 | 30일 (기본값) |
| D7 | interface-trends 바이트 값이 delta인지 counter인지 | ⚠ 실제 테넌트 연결 후 확인 → `CENTRAL_TREND_BYTES_MODE` |

## 실제 API 연결 시 체크리스트 (live 모드 전환)
1. GreenLake에서 New Central용 API 클라이언트를 **읽기 전용 역할**로 발급받는다
2. `.env`: `USE_MOCK_DATA=false`, `HPE_CLIENT_ID/SECRET`, `CENTRAL_BASE_URL`(Central > API Gateway)
3. poller 로그와 `/system/poller-status`에서 잡이 모두 `success`인지, `quota_*` 값이 나오는지 확인한다
4. 장비 분류 결과(`/devices?device_class=...`)가 명명 규칙대로 나오는지 확인한다. 예외 장비는 역할을 수동으로 지정한다
5. 업링크 트래픽 값이 장비 화면 값과 비슷한지 확인한다(D7)

## 변경 이력
- 2026-12-11: Phase 1 완료 — 설계 문서 및 저장소 초기화
- 2026-12-11: Phase 2 완료 — 백엔드, Central 읽기 전용 클라이언트, Mock, Poller, REST API, 테스트 80개
