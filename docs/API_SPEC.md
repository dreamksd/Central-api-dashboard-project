# 백엔드 REST API 명세 (v1)

- Base URL: `/api/v1` (운영에서는 nginx가 같은 출처로 프록시한다)
- 이 API는 **DB만 조회한다.** 어떤 엔드포인트도 HPE Central을 호출하지 않으며, Central 쪽 상태를 바꾸는 엔드포인트는 존재하지 않는다.
- 쓰기 엔드포인트(🔒admin)는 **대시보드 로컬 DB**(사용자, 장비 역할 메타데이터)만 변경한다.
- FastAPI가 OpenAPI 문서를 자동 생성한다: `/api/v1/docs` (운영에서는 `ENABLE_API_DOCS=false`로 끌 수 있다)

## 0. 공통 규약

### 인증
- 헤더 `Authorization: Bearer <access_token>`
- 표기: 🔓 인증 불필요 / 👤 로그인 사용자(viewer 이상) / 🔒 admin

### 응답 형식
목록 응답:
```json
{
  "data": [ ... ],
  "meta": { "total": 650, "page": 1, "page_size": 50, "generated_at": "2026-12-11T05:00:00Z", "data_as_of": "2026-12-11T04:58:00Z" }
}
```
단일 객체 응답: `{ "data": { ... }, "meta": { "data_as_of": "..." } }`

- `data_as_of`: 이 데이터를 만든 poller 잡의 마지막 성공 시각이다. 프론트엔드는 이 값이 오래되면 stale 경고를 띄운다.

에러 응답:
```json
{ "error": { "code": "NOT_FOUND", "message": "Device not found", "details": null } }
```

| HTTP | code | 상황 |
|---|---|---|
| 400 | `BAD_REQUEST` | 잘못된 파라미터 조합 |
| 401 | `UNAUTHORIZED` | 토큰 없음/만료/위조 |
| 403 | `FORBIDDEN` | 권한 부족 |
| 404 | `NOT_FOUND` | 리소스 없음 |
| 409 | `CONFLICT` | 중복(사용자명 등) |
| 422 | `VALIDATION_ERROR` | 스키마 검증 실패 |
| 423 | `ACCOUNT_LOCKED` | 로그인 실패 누적으로 잠김 |
| 429 | `TOO_MANY_REQUESTS` | 로그인 시도 과다 |

### 공통 파라미터
| 이름 | 설명 |
|---|---|
| `site_id` | 내부 사이트 ID. 생략하면 전체 사이트 |
| `from`, `to` | ISO8601(UTC). 기본값은 `to=now`, `from=to-24h` |
| `bucket` | 시계열 집계 간격: `5m`, `15m`, `1h`, `1d`. 생략하면 기간에 따라 자동 선택(≤6h→5m, ≤48h→15m, ≤14d→1h, 그 이상→1d) |
| `page`, `page_size` | 기본값 1 / 50, 최대 page_size 500 |

### 열거값
- `device_type`: `switch | ap | gateway`
- `device_class`: `switch-core | switch-aggregation | switch-access | ap | gateway-ubt | gateway-wireless | gateway-unknown`
- `status`: `up | down | unknown`
- `severity`: `critical | major | minor | warning | info`
- `connection_type`: `wired | wireless`

---

## 1. 인증 `/auth`

### `POST /auth/login` 🔓
```json
// request
{ "username": "admin", "password": "********" }
// 200
{ "data": { "access_token": "eyJ...", "token_type": "bearer", "expires_in": 1800,
            "user": { "id": 1, "username": "admin", "role": "admin" } } }
```
- Refresh 토큰은 `Set-Cookie: refresh_token=...; HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth`로 내려준다.
- 실패하면 401을 응답한다(사용자명 존재 여부를 노출하지 않음). 5회 실패하면 10분간 423을 응답한다.

### `POST /auth/refresh` 🔓 (refresh 쿠키 필요)
- 200이면 새 access token을 준다(login과 같은 형식). Refresh 토큰은 회전(rotation)한다.

### `POST /auth/logout` 👤
- refresh 쿠키를 삭제한다. 204

### `GET /auth/me` 👤
```json
{ "data": { "id": 1, "username": "admin", "role": "admin", "last_login_at": "..." } }
```

### `PUT /auth/me/password` 👤
```json
{ "current_password": "...", "new_password": "..." }   // 204, 새 비밀번호 최소 12자
```

## 2. 사용자 관리 `/users` 🔒 (로컬 DB 전용)

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/users` | 목록 |
| POST | `/users` | 생성 `{username, password, role}` → 201 |
| PATCH | `/users/{id}` | `{role?, is_active?, password?}` 변경 |
| DELETE | `/users/{id}` | 삭제 (자기 자신과 마지막 admin은 삭제 불가) → 204 |

## 3. 사이트 `/sites`

### `GET /sites` 👤
```json
{ "data": [ { "id": 1, "name": "SITE-A", "device_counts": { "switch": 45, "ap": 160, "gateway": 1 } } ] }
```

## 4. 메인 대시보드 `/dashboard`

### `GET /dashboard/summary?site_id=` 👤
첫 화면 상단 KPI 카드를 한 번의 호출로 제공한다.
```json
{
  "data": {
    "devices": {
      "total": 834, "up": 826, "down": 8, "unknown": 0,
      "by_class": {
        "switch-core":        { "up": 4,   "down": 0 },
        "switch-aggregation": { "up": 16,  "down": 0 },
        "switch-access":      { "up": 158, "down": 2 },
        "ap":                 { "up": 644, "down": 6 },
        "gateway-ubt":        { "up": 2,   "down": 0 },
        "gateway-wireless":   { "up": 2,   "down": 0 }
      }
    },
    "clients": { "wired": 2410, "wireless": 5873, "total": 8283 },
    "alerts_active": { "critical": 1, "major": 4, "minor": 12, "warning": 20, "info": 3 },
    "ports": { "total": 8640, "active": 5122, "utilization_pct": 59.3 }
  },
  "meta": { "data_as_of": "2026-12-11T04:58:00Z" }
}
```

## 5. 장비 `/devices`

### `GET /devices/status-summary` 👤 — 사이트별 Up/Down 매트릭스
```json
{
  "data": [
    {
      "site": { "id": 1, "name": "SITE-A" },
      "by_class": { "switch-core": { "up": 1, "down": 0, "unknown": 0 }, "...": {} },
      "down_count": 3,
      "health": "degraded"          // ok | degraded | critical (Core/Agg/GW가 down이면 critical)
    }
  ]
}
```

### `GET /devices` 👤 — 장비 목록
| 파라미터 | 설명 |
|---|---|
| `site_id`, `device_type`, `device_class`, `status` | 필터 (콤마로 여러 값 지정 가능: `status=down,unknown`) |
| `q` | 이름/시리얼/IP 부분 검색 |
| `sort` | `name`(기본) \| `-status_changed_at` \| `status` |
| `page`, `page_size` | |

```json
{
  "data": [
    { "serial": "MOCKSW0001", "name": "A-CORE-01", "device_type": "switch", "device_class": "switch-core",
      "model": "CX 8360", "ip_address": "10.0.0.1", "site": { "id": 1, "name": "SITE-A" },
      "status": "up", "status_changed_at": "...", "last_seen_at": "...", "uptime_s": 8640000,
      "firmware": "10.13.1000", "role_source": "auto" }
  ],
  "meta": { "total": 834, "page": 1, "page_size": 50 }
}
```

### `GET /devices/down` 👤 — 장애 장비 하이라이트
- `status <> 'up'`인 장비를 다운 시간이 긴 순으로 돌려준다. 각 항목에 `down_duration_s`와 관련 `active_alerts_count`를 포함한다.
- 정렬은 영향도(Core > Agg > GW > Access > AP) 우선이고, 같은 등급 안에서는 다운 시간순이다.

### `GET /devices/{serial}` 👤 — 상세
- 장비 정보와 최근 상태 변경 이력 20건, 활성 알람을 준다. 스위치이면 포트 요약도 포함한다.

### `PUT /devices/{serial}/role` 🔒 — 역할 수동 지정 (로컬 메타데이터)
```json
{ "switch_role": "aggregation" }        // 스위치
{ "gateway_role": "ubt" }               // 게이트웨이
{ "reset_to_auto": true }               // 자동 분류로 복귀
```
- `role_source='manual'`로 저장한다. **Central을 호출하지 않는다.**

## 6. 클라이언트 `/clients`

### `GET /clients/current?site_id=` 👤
```json
{ "data": { "wired": 2410, "wireless": 5873, "total": 8283,
            "by_site": [ { "site_id": 1, "name": "SITE-A", "wired": 800, "wireless": 2100 } ] },
  "meta": { "data_as_of": "..." } }
```

### `GET /clients/trend?site_id=&from=&to=&bucket=` 👤
```json
{ "data": { "bucket": "15m",
            "series": [ { "ts": "2026-12-11T00:00:00Z", "wired": 2380, "wireless": 5610 } ] } }
```

## 7. 스위치 포트·트래픽 `/switches`

### `GET /switches/port-usage` 👤 — 스위치별 포트 사용률
| 파라미터 | 설명 |
|---|---|
| `site_id`, `switch_role` | 필터 |
| `sort` | `-utilization`(기본) \| `name` |
```json
{ "data": [ { "serial": "...", "name": "A-B2F-ACC-03", "switch_role": "access", "site_id": 1,
              "total_ports": 48, "active_ports": 41, "utilization_pct": 85.4 } ],
  "meta": { "total": 180, "summary": { "total_ports": 8640, "active_ports": 5122, "utilization_pct": 59.3 } } }
```

### `GET /switches/traffic/top?metric=total&limit=10&window=15m` 👤 — 트래픽 상위 포트
- `metric`: `in` | `out` | `total`. 기본 대상은 업링크 포트이며 `uplink_only=false`로 바꿀 수 있다.
```json
{ "data": [ { "serial": "...", "switch_name": "A-CORE-01", "port_name": "1/1/49",
              "description": "UPLINK-TO-AGG-01", "in_bps": 4210000000, "out_bps": 3820000000,
              "speed_mbps": 10000, "utilization_pct": 42.1 } ] }
```

### `GET /switches/{serial}/ports` 👤 — 포트 목록(현재 상태)
### `GET /switches/{serial}/ports/{port_name}/traffic?from=&to=&bucket=` 👤
- `port_name`에는 `/`가 들어가므로 URL 인코딩한다(`1%2F1%2F49`).
```json
{ "data": { "series": [ { "ts": "...", "in_bps": 4100000000, "out_bps": 3700000000 } ] } }
```

## 8. 애플리케이션 `/applications`

### `GET /applications/top?connection_type=wireless&site_id=&window=1h&limit=10` 👤
- `window`: `15m` | `1h` | `24h` | `7d`
- 상위 `limit`개를 제외한 나머지는 `"Others"` 1개 항목으로 합산한다(도넛 차트용).
```json
{ "data": { "connection_type": "wireless", "window": "1h",
            "items": [ { "app_name": "Microsoft Teams", "category": "Collaboration",
                         "tx_bytes": 1.2e10, "rx_bytes": 3.4e10, "total_bytes": 4.6e10, "share_pct": 21.3 } ],
            "total_bytes": 2.16e11 } }
```

### `GET /applications/trend?app_name=&connection_type=&from=&to=` 👤
- 특정 앱의 시간대별 사용량 추이

## 9. 알람 `/alerts`

### `GET /alerts` 👤 — 알람 피드
| 파라미터 | 설명 |
|---|---|
| `severity` | 콤마 구분: `critical,major` |
| `status` | `active`(기본) \| `cleared` \| `all` |
| `site_id`, `device_serial` | 필터 |
| `since` | 이 시각 이후 raised된 알람만 (프론트 증분 갱신용) |
| `cursor`, `limit` | 키셋 페이지네이션 (`raised_at`, `id` 기준), 기본 limit 50 |
```json
{ "data": [ { "id": 991, "severity": "critical", "status": "active", "category": "Device",
              "alert_type": "DEVICE_DOWN", "summary": "Switch A-B2F-ACC-03 is down",
              "device": { "serial": "...", "name": "A-B2F-ACC-03", "device_class": "switch-access" },
              "site": { "id": 1, "name": "SITE-A" },
              "raised_at": "...", "cleared_at": null } ],
  "meta": { "next_cursor": "MjAyNi0xMi0xMVQwNDo1ODowMFp8OTkx" } }
```

### `GET /alerts/summary?site_id=` 👤
```json
{ "data": { "active": { "critical": 1, "major": 4, "minor": 12, "warning": 20, "info": 3 },
            "last_24h_raised": 57 } }
```

> 알람 acknowledge/clear는 Central 쪽 상태를 바꾸는 쓰기 작업이므로 **구현하지 않는다**.

## 10. 시스템 `/system`

### `GET /system/health` 🔓 — liveness/readiness
```json
{ "status": "ok", "db": "ok", "version": "0.1.0" }
```

### `GET /system/poller-status` 👤
```json
{ "data": {
    "mode": "mock",                       // mock | live
    "jobs": [ { "job_name": "poll_devices", "last_status": "success", "last_started_at": "...",
                "last_finished_at": "...", "last_duration_ms": 2140, "api_calls": 10,
                "rate_limited_count": 0, "next_run_at": "...", "stale": false } ],
    "api_usage_today": { "calls": 8120, "budget": 0, "rate_limited": 3 } } }
```

---

## 부록: 화면 ↔ API 매핑

| 대시보드 위젯 | API |
|---|---|
| 상단 KPI 카드 | `GET /dashboard/summary` |
| ① 사이트별 Up/Down 매트릭스 | `GET /devices/status-summary` |
| ① 장애 장비 하이라이트 | `GET /devices/down` |
| ② 유선/무선 클라이언트 현재값 + 추이 | `GET /clients/current`, `GET /clients/trend` |
| ③ 포트 사용률 | `GET /switches/port-usage` |
| ③ 업링크 트래픽 Top | `GET /switches/traffic/top`, `.../ports/{port}/traffic` |
| ④ 유선/무선 앱 Top N | `GET /applications/top?connection_type=wired|wireless` |
| ⑤ 실시간 알람 피드 | `GET /alerts?since=...`, `GET /alerts/summary` |
| 상태 바(데이터 신선도) | `GET /system/poller-status` |

**권장 프론트 새로고침 주기(TanStack Query `refetchInterval`):** summary/devices/alerts 30초, clients 60초, ports·traffic 60초, applications 5분. 화면이 보이지 않을 때(`refetchIntervalInBackground=false`)는 멈춘다.
