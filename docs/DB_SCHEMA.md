# DB 스키마 설계 (PostgreSQL 16)

- 모든 시각 컬럼은 `timestamptz`(UTC)다.
- 테이블은 **현재 상태 테이블**(upsert)과 **시계열 샘플 테이블**(append-only)로 나뉜다.
- Enum은 PostgreSQL native enum 대신 `text + CHECK` 제약을 쓴다. 값을 추가할 때 마이그레이션이 단순해진다.
- 원본 응답 `raw jsonb`는 디버깅용이며 API에 그대로 노출하지 않는다.

## 1. ERD

```mermaid
erDiagram
    users {
        bigint id PK
        text username UK
        text password_hash
        text role "admin|viewer"
        bool is_active
        int failed_login_count
        timestamptz locked_until
        int token_version
        timestamptz last_login_at
        timestamptz created_at
        timestamptz updated_at
    }

    sites {
        bigint id PK
        text central_site_id UK
        text name
        text address
        text timezone
        text health
        bool is_present
        jsonb raw
        timestamptz updated_at
    }

    devices {
        bigint id PK
        text serial UK
        text mac
        text name
        text device_type "switch|ap|gateway"
        text model
        text firmware
        text ip_address
        bigint site_id FK
        text building
        text floor
        text status "up|down|unknown"
        text switch_role "core|aggregation|access|null"
        text gateway_role "ubt|wireless|unknown|null"
        text role_source "auto|manual"
        int client_count
        bigint uptime_s
        timestamptz last_seen_at
        timestamptz status_changed_at
        bool is_present
        jsonb raw
        timestamptz updated_at
    }

    device_status_events {
        bigint id PK
        bigint device_id FK
        text old_status
        text new_status
        timestamptz occurred_at
    }

    switch_ports {
        bigint id PK
        bigint device_id FK
        text port_name
        int port_index
        text admin_status "up|down"
        text oper_status "up|down"
        int speed_mbps
        bool is_uplink
        text description
        text vlan_mode
        text neighbour
        bigint in_bps
        bigint out_bps
        timestamptz traffic_updated_at
        timestamptz updated_at
    }

    port_traffic_samples {
        timestamptz ts PK
        bigint device_id PK
        text port_name PK
        bigint in_bps
        bigint out_bps
        bigint in_errors
        bigint out_errors
    }

    port_usage_samples {
        timestamptz ts PK
        bigint device_id PK
        int total_ports
        int active_ports
    }

    device_status_samples {
        timestamptz ts PK
        bigint site_id PK
        text device_class PK
        int up_count
        int down_count
        int unknown_count
    }

    client_count_samples {
        timestamptz ts PK
        bigint site_id PK
        text connection_type PK "wired|wireless"
        int client_count
    }

    app_usage_samples {
        timestamptz ts PK
        bigint site_id PK
        text connection_type PK "wired|wireless|all"
        text app_name PK
        text category
        text health "good|fair|poor"
        bigint tx_bytes
        bigint rx_bytes
    }

    alerts {
        bigint id PK
        text central_alert_id UK
        text severity "critical|major|minor|warning|info"
        text status "active|cleared"
        text category
        text alert_type
        text summary
        text device_type
        bigint device_id FK
        bigint site_id FK
        timestamptz raised_at
        timestamptz cleared_at
        jsonb raw
        timestamptz updated_at
    }

    poll_runs {
        bigint id PK
        text job_name
        timestamptz started_at
        timestamptz finished_at
        text status "running|success|partial|failed|skipped"
        int items_processed
        int api_calls
        int rate_limited_count
        int retry_count
        int quota_limit
        int quota_remaining
        text error_message
    }

    sites ||--o{ devices : "has"
    devices ||--o{ device_status_events : "status history"
    devices ||--o{ switch_ports : "has (switch only)"
    devices ||--o{ port_traffic_samples : "traffic"
    devices ||--o{ port_usage_samples : "port usage"
    sites ||--o{ device_status_samples : "up/down trend"
    sites ||--o{ client_count_samples : "clients"
    sites ||--o{ app_usage_samples : "apps"
    sites ||--o{ alerts : "scope"
    devices |o--o{ alerts : "source"
```

## 2. 테이블 상세

### 2.1 `users` — 대시보드 로컬 계정
| 컬럼 | 타입 | 제약 / 비고 |
|---|---|---|
| id | bigint identity | PK |
| username | text | UNIQUE, NOT NULL, 소문자 정규화 |
| password_hash | text | argon2id 해시 문자열 |
| role | text | CHECK in ('admin','viewer'), 기본값 'viewer' |
| is_active | boolean | 기본값 true |
| failed_login_count | int | 기본값 0. `LOGIN_MAX_FAILURES`에 도달하면 잠그고 0으로 되돌린다 |
| locked_until | timestamptz | NULL 허용 |
| token_version | int | 로그아웃/비밀번호 변경 시 +1 → 기존 refresh 토큰 무효화 |
| last_login_at, created_at, updated_at | timestamptz | |

### 2.2 `sites`
- `central_site_id`가 UNIQUE이고 upsert 키다. Central에서 사라진 사이트는 `is_present=false`로 둔다(행은 삭제하지 않음).

### 2.3 `devices` — 장비 현재 상태 (약 850행)
- upsert 키는 `serial`이다.
- `device_class`는 저장하지 않는 **파생 값**이다. `switch_role`과 `gateway_role`로 계산한다:
  `switch-core | switch-aggregation | switch-access | ap | gateway-ubt | gateway-wireless | gateway-unknown`
- `role_source='manual'`이면 poller가 `switch_role`/`gateway_role`을 덮어쓰지 않는다.
- `status`가 바뀌면 같은 트랜잭션에서 `status_changed_at`을 갱신하고 `device_status_events`에 INSERT한다.
- 인덱스:
  - `ix_devices_site_type_status (site_id, device_type, status)` — 사이트별 Up/Down 요약
  - `ix_devices_down (status_changed_at DESC) WHERE status <> 'up' AND is_present` — 장애 장비 하이라이트(부분 인덱스)
- 장비 검색(`q`)은 `ILIKE`로 한다. 약 850행이라 인덱스 없이도 1ms 미만이며, contrib 확장(`pg_trgm`)에 의존하지 않는다.
- `building`/`floor`는 명명 규칙에서 추출한다(`docs/ARCHITECTURE.md` §5). `client_count`는 AP 목록의 `clientCount`다.

### 2.4 `switch_ports` — 포트 현재 상태
- **물리 포트(`1/1/1` 형식)만** 저장한다. LAG, VLAN, loopback 인터페이스는 제외한다.
- `in_bps`/`out_bps`/`traffic_updated_at`은 `poll_key_ports`가 업링크 최신 트래픽으로 갱신한다("Top 트래픽" 위젯용).
- UNIQUE `(device_id, port_name)`이고 upsert 키다.
- `is_uplink`: Central 메타데이터(업링크 플래그)를 우선 쓰고, 없으면 포트 description 정규식(`UPLINK_PORT_DESC_REGEX`)이나 고속 포트(≥10G)로 추정한다.
- 인덱스: `(device_id)`, `(device_id) WHERE is_uplink`

### 2.5 시계열 샘플 테이블 (공통 설계)

| 테이블 | PK (= 조회 패턴) | 주기 | 예상 행/일 |
|---|---|---|---|
| `device_status_samples` | (site_id, device_class, ts) | 2분 | 4×7×720 ≈ 20k |
| `client_count_samples` | (site_id, connection_type, ts) | 5분 | 4×2×288 ≈ 2.3k |
| `port_traffic_samples` | (device_id, port_name, ts) | 5분 (Core/AGG 업링크, Central 샘플 시각 그대로) | 30대×2~4포트×288 ≈ 17~35k |
| `port_usage_samples` | (device_id, ts) | 60분 | 180×24 ≈ 4.3k |
| `app_usage_samples` | (site_id, connection_type, app_name, ts) | 15분 | 4×2×Top50×96 ≈ 38k (`health`는 Central `experience` 중 비중이 가장 큰 등급) |

- **PK 컬럼 순서는 "필터 → ts" 순서**다. `WHERE site_id=? AND connection_type=? AND ts BETWEEN ...` 조회가 PK 인덱스만으로 처리된다.
- 모든 샘플 테이블에 **`BRIN (ts)` 인덱스**를 둔다. 기간 전체 집계와 보존기간 삭제(`DELETE WHERE ts < now() - interval`)가 빨라진다. append-only라 BRIN 효율이 높다.
- `app_usage_samples`에는 Top N 조회를 위해 `(connection_type, ts)` 인덱스를 추가한다.
- `ts`는 수집 주기 경계로 **정렬**(truncate)해 저장한다. 예: 5분 잡은 `date_bin('5 min', now())`. 재시도로 같은 주기가 다시 수집되면 `ON CONFLICT DO UPDATE`로 덮어쓴다(멱등).
- 30일 보존 기준 총 행 수는 수백만 수준이다. 일반 테이블로 충분하며, PK에 `ts`가 있어 나중에 월 파티셔닝으로 옮길 수 있다.

**추이 조회 예시 (시간대별 클라이언트 수):**
```sql
SELECT date_bin(:bucket, ts, TIMESTAMPTZ '2000-01-01') AS bucket,
       connection_type,
       SUM(client_count) / COUNT(DISTINCT ts) AS avg_clients   -- 사이트 합산 후 버킷 평균
FROM client_count_samples
WHERE ts >= :from AND ts < :to
  AND (:site_id IS NULL OR site_id = :site_id)
GROUP BY 1, 2
ORDER BY 1;
```

### 2.6 `alerts`
- upsert 키는 `central_alert_id`다.
- 매 수집마다 Central의 **Active 알람 전체**를 가져와 upsert한다. DB에는 active인데 Central 목록에 없는 알람은 `cleared`(cleared_at=수집 시각)로 바꾼다. 첫 수집 때만 최근 Cleared 알람 최대 500건을 가져와 이력을 채운다.
- 장비 연결: Central 알람에는 장비 시리얼이 없다. 그래서 `summary` 문장에서 장비명을 찾아 `device_id`를 채우고, 사이트는 장비의 사이트로 정한다.
- 한계: 한 수집 주기(기본 60초) 안에 발생했다가 해소된 알람은 놓칠 수 있다.
- severity는 Central 값을 정규화한다: `CRITICAL→critical`, `MAJOR→major`, `MINOR→minor`, `WARNING→warning`, `INFO→info`.
- 인덱스:
  - `ix_alerts_feed (raised_at DESC)` — 최신 피드
  - `ix_alerts_active_sev (severity, raised_at DESC) WHERE status='active'` — 심각도 필터
  - `(site_id, raised_at DESC)`, `(device_id)`

### 2.7 `poll_runs`
- 잡 실행마다 1행을 남긴다. `/system/poller-status`가 잡별 최신 행을 보여준다.
- 인덱스: `(job_name, started_at DESC)`

## 3. 마이그레이션 계획 (Alembic)

| 리비전 | 내용 |
|---|---|
| `0001_initial` | 위의 모든 테이블, 제약, 인덱스 (확장 의존 없음) |
| 이후 | 컬럼 추가 시 `server_default`로 무중단 적용 |

- naming convention(`ix_%(table_name)s_%(column_0_name)s`, `uq_...`, `fk_...`, `ck_...`)을 `Base.metadata`에 지정해 autogenerate 결과를 안정적으로 만든다.
- CI에서 `alembic upgrade head` → `alembic check`(모델과 마이그레이션 차이 검출)를 실행한다.
