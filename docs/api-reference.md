# API reference
JSON over HTTP. Errors: `{"error": "..."}` with 400 (validation), 401 (no or bad credentials), 403 (role), 404, 409 (retry), 422 (reading rejected), 500.
User routes need `Authorization: Bearer <token>` (local: from `POST /api/login`; AWS: Cognito token).
Roles: viewer < operator < admin.

## Device ingestion
`POST /api/readings` with header `X-Device-Key`.
```json
{"device_id":"my-device-001","sequence_number":42,"measurement_timestamp":"2026-12-17T08:00:00Z",
 "temperature_c":5.2,"humidity_percent":44,"battery_percent":null,
 "sensor_status":"ok","source_type":"physical"}
```
`temperature_c` may be `null` with `sensor_status":"fault"`. `source_type` is `physical` or `simulated`.
Responses: `200 {"status":"accepted|late|duplicate"}`, `422 {"status":"rejected","reason":...}`, `401`.

## Read (viewer)
| Route | Notes |
|---|---|
| `GET /api/overview` | Counts and shipments |
| `GET /api/shipments`, `/api/shipments/{id}` | State, risk, connectivity |
| `GET /api/shipments/{id}/telemetry?limit=&before=&from=&to=` | `from`/`to` ISO-8601 inclusive; `next_before` for paging |
| `GET /api/shipments/{id}/export` | CSV |
| `GET /api/devices`, `/api/incidents`, `/api/incidents/{id}`, `/api/incidents/{id}/summary` | |
| `GET /api/analytics`, `/api/configs`, `/api/notifications` | |

## Operator
`POST /api/incidents/{id}/acknowledge | note | checklist | resolve`; `GET /api/audit`, `GET /api/rejected`.
Resolve needs a note of 10+ characters and a cleared condition.

## Admin
`POST /api/shipments`, `POST /api/devices` (returns `api_key` once), `POST /api/devices/{id}/rotate-key`,
`POST /api/devices/{id}/assign`, `POST /api/configs/{id}`.

## Local only
`POST /api/login`, `GET /api/lab`, `POST /api/lab/start | stop`.
