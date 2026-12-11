# Central API Dashboard

HPE New Central(HPE GreenLake) API를 **읽기 전용**으로 연동하는 사내 네트워크 운영(NOC) 대시보드입니다.

- 규모: 스위치 약 180대 / 게이트웨이 4대 / AP 600~700대 / 사이트 3~5개
- 구조: Poller가 Central API를 주기적으로 수집해 PostgreSQL에 저장하고, 대시보드는 DB만 조회합니다.
- 보안: Central에는 `GET`만 보내도록 코드로 강제합니다(OAuth2 토큰 발급 `POST`만 예외). 대시보드는 로컬 계정 + JWT로 로그인합니다.
- `USE_MOCK_DATA=true`이면 HPE 자격 증명 없이 실제 규모를 모사한 데이터로 동작합니다.

## 문서
| 문서 | 내용 |
|---|---|
| [CLAUDE.md](CLAUDE.md) | 개발 규칙 (Read-Only, 시크릿, 컨벤션) |
| [docs/PROGRESS.md](docs/PROGRESS.md) | 진행 상황 및 이어서 작업하는 방법 |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 시스템 아키텍처 |
| [docs/DB_SCHEMA.md](docs/DB_SCHEMA.md) | DB 스키마 / ERD |
| [docs/API_SPEC.md](docs/API_SPEC.md) | 백엔드 REST API 명세 |

## 기술 스택
FastAPI · SQLAlchemy(async) · APScheduler · httpx · PostgreSQL 16 · React(Vite + TS) · Tailwind · Recharts · TanStack Query · Docker Compose · Nginx · GitHub Actions(GHCR)

> 설치, 배포, 운영 가이드는 Phase 4에서 작성합니다.
