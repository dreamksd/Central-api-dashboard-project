# 진행 상황 (Handoff 문서)

> 새 시스템에서 이어서 개발할 때는 이 문서 → `CLAUDE.md` → 해당 Phase의 설계 문서 순서로 읽는다.
> Claude Code에게는 "docs/PROGRESS.md 읽고 다음 Phase 이어서 진행해줘"라고 요청하면 된다.

## 이어서 작업하는 방법

```bash
git clone https://github.com/dreamksd/Central-api-dashboard-project.git
cd Central-api-dashboard-project
cp .env.example .env        # 값 채우기 (USE_MOCK_DATA=true면 HPE 자격 증명 불필요)
# 필요 도구: git, Docker + Compose v2, Python 3.11+ & uv, Node.js 20+
```

## Phase 현황

| Phase | 내용 | 상태 |
|---|---|---|
| 1 | 설계 및 초기화 (구조, CLAUDE.md, ERD, API 명세) | ✅ 완료 (2026-12-11) — 사용자 확인 대기 |
| 2 | 백엔드 & HPE API 수집기 (FastAPI, JWT, 모델/Alembic, Central 클라이언트, Mock, Poller, REST API, 테스트) | ⏳ 대기 |
| 3 | 프론트엔드 대시보드 (로그인, NOC UI, 다크/라이트, 5대 위젯, 자동 새로고침) | ⏳ 대기 |
| 4 | 컨테이너화 & CI/CD (Dockerfile, compose, nginx, ci.yml, cd.yml, README 운영 가이드) | ⏳ 대기 |

## Phase 1 산출물
- `CLAUDE.md` — 프로젝트 규칙 (Read-Only 강제, 시크릿, 컨벤션)
- `docs/ARCHITECTURE.md` — 시스템 구성, Central 클라이언트 설계, 폴링 스케줄/API 예산, 분류 규칙, Mock 설계
- `docs/DB_SCHEMA.md` — ERD(mermaid), 테이블/인덱스 설계, 마이그레이션 계획
- `docs/API_SPEC.md` — 백엔드 REST API 명세, 화면↔API 매핑
- `.env.example`, `.gitignore`, `.editorconfig`, 디렉토리 골격

## Phase 2 작업 계획 (다음 단계)
1. `backend/pyproject.toml`(uv), ruff/pytest 설정, `app/core/config.py`
2. DB: `db/`, `models/`, Alembic `0001_initial`
3. 인증: argon2 + JWT(access/refresh), 관리자 시드, `/auth/*`, `/users/*`
4. Central 클라이언트: `readonly.py` → `ratelimit.py` → `retry.py` → `auth.py` → `client.py` → `endpoints.py` (TDD: `test_readonly`, `test_retry`, `test_pagination`, `test_token`)
5. Mock: `mock/generator.py`, `mock/transport.py`
6. Collectors + 분류 규칙 + `scheduler/__main__.py` (advisory lock, poll_runs 기록, 예산 관리)
7. 대시보드 조회 API (`services/`, `api/v1/*`) + 테스트
8. `scripts/check_readonly.py`
9. Central 실제 API 경로를 Developer Hub에서 검증하고 `endpoints.py`에 확정

## 결정 필요 사항 (사용자 확인)
| # | 항목 | 기본값(가정) | 영향 |
|---|---|---|---|
| D1 | 테넌트 Central API 일일 호출 한도 | 미확인, `CENTRAL_DAILY_BUDGET=0` | 폴링 주기 (기본 설정은 약 22k 호출/일) |
| D2 | 스위치 이름 규칙 (Core/Agg 구분 가능 여부) | `-core`, `-agg`/`-dist` 포함 시 | 자동 분류 정확도 (안 되면 수동 지정 UI 사용) |
| D3 | 게이트웨이 UBT/무선 구분 방법 (이름 또는 클러스터명) | 이름에 `ubt`/`wlan` 포함 | 게이트웨이 분류 |
| D4 | Application Visibility 활성화/라이선스 여부 | 활성화되어 있다고 가정 | ④ 위젯 데이터 유무 |
| D5 | nginx TLS 인증서 (사내 CA / 자체 서명 / HTTP만) | 사내 CA 인증서를 볼륨으로 마운트 | Phase 4 |
| D6 | 시계열 보존 기간 | 30일 | DB 용량 |

## 변경 이력
- 2026-12-11: Phase 1 완료 — 설계 문서 및 저장소 초기화
