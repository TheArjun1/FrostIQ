# FrostIQ architecture

## High-level architecture
```mermaid
flowchart LR
  subgraph Edge
    S[DHT22 sensor] --> E[ESP32 firmware]
    SIM[SimulatedSensor] --> C[scripts/device_client.py]
  end
  E -- "HTTP(S) + X-Device-Key" --> API
  C -- "HTTP + X-Device-Key" --> API
  subgraph Backend
    API[api / server / lambdas] --> SV[service] --> EN[engine + anomaly + risk]
    SV --> ST[(store: SQLite or DynamoDB)]
  end
  UI[Dashboard] -- "login token" --> API
```

## Data flow of one reading
```mermaid
sequenceDiagram
  participant D as Device
  participant A as API
  participant V as Validation
  participant E as Engine
  participant DB as Store
  D->>A: POST /api/readings (key)
  A->>A: check device key
  A->>V: validate fields, ranges, time
  V-->>A: rejected (logged) or normalised reading
  A->>DB: create telemetry record (key = time#sequence, so a duplicate is ignored)
  A->>E: apply to shipment state (late readings stored, not applied)
  E-->>A: events (open / update / clear)
  A->>DB: incidents, notification outbox, audit
```

## Components
| Module | Responsibility |
|---|---|
| `validation.py` | Payload checks; unusable temperature becomes `sensor_fault`, never an excursion |
| `engine.py` | Deterministic state machine: persistence, hysteresis, gaps, humidity, offline |
| `anomaly.py` | Explainable flags: sudden change, z-score outlier, trend, flatline |
| `risk.py` | Additive risk score with listed factors and stated limitations |
| `service.py` | Idempotent ingestion, incidents, notifications outbox, audit, device keys |
| `api.py` | Routing and role checks, shared by local server and Lambda |
| `sensors.py` | `SensorDriver` abstraction and `SimulatedSensor` |
| `store.py` | One small adapter API over SQLite and DynamoDB with versioned writes |

## Database entity relationships
```mermaid
erDiagram
  CONFIG ||--o{ SHIPMENT : "monitoring profile"
  SHIPMENT ||--o| DEVICE : "assigned"
  DEVICE ||--o| DEVKEY : "credential hash"
  SHIPMENT ||--|| STATE : "detection state"
  SHIPMENT ||--o{ TELEMETRY : "readings"
  SHIPMENT ||--o{ INCIDENT : "raises"
  INCIDENT ||--o{ NOTIFICATION : "outbox"
  INCIDENT ||--o{ AUDIT : "events"
```
One table, keys `pk` / `sk`: `TEL#<shipment>` / `<time>#<sequence>`, `INCIDENT` / `<id>`, `STATE` / `<shipment>`, `AUDIT` / `<time>#<random>`, etc.

## Device communication
```mermaid
sequenceDiagram
  ESP32->>Backend: POST reading, X-Device-Key
  Backend-->>ESP32: 200 accepted / duplicate / late
  Backend-->>ESP32: 422 rejected (do not retry)
  Backend-->>ESP32: 401 bad key (check configuration)
  Note over ESP32: network error or 5xx: keep sequence, retry next cycle
```

## AWS deployment (optional, not verified)
```mermaid
flowchart LR
  D[Device] --> API[HTTP API] --> L[Lambda api] --> DB[(DynamoDB)]
  DB -- stream --> N[Lambda notify] --> SNS
  T[Schedule 1 min] --> TK[Lambda tick] --> DB
  U[Dashboard] -- Cognito JWT --> API
```

## Technology decisions
| Decision | Chosen | Alternatives considered | Reason |
|---|---|---|---|
| Backend | Python stdlib | FastAPI | Nothing to install, identical code in Lambda. FastAPI is a reasonable later move |
| Database | SQLite / DynamoDB | PostgreSQL | Zero setup locally; serverless on AWS. PostgreSQL on roadmap |
| Frontend | Plain JS + SVG | React + Recharts | No build step; React rewrite planned |
| Transport | HTTP POST | MQTT | Simpler on ESP32 and easy to demo; MQTT path exists via AWS IoT scripts |
| Anomaly detection | Rolling statistics | Isolation Forest | No representative data yet; statistics are explainable |
| Notifications | Outbox table, delivered separately | Send inline | A failed email can never block incident creation |

## Reliability rules
Duplicates are ignored by key; late readings are stored but never change state; versioned writes retry on
conflict; deterministic incident ids make reprocessing safe; failed notifications stay `failed` and can be retried.
