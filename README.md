<div align="center">

# ❄️ FrostIQ
### Intelligent Cold Chain Monitoring
**Every Degree Matters. Every Delivery Protected.**

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Tests](https://img.shields.io/badge/tests-54%20passing%20(local)-brightgreen)
![Hardware](https://img.shields.io/badge/hardware-not%20yet%20tested-orange)
![Data](https://img.shields.io/badge/demo%20data-simulated-blue)
![License](https://img.shields.io/badge/license-MIT-lightgrey)

<img src="docs/screenshots/dashboard.png" alt="FrostIQ dashboard" width="850">

</div>

> **Status, stated plainly.** The platform runs and is tested **locally with simulated data**.
> The ESP32 firmware and the AWS deployment are **written but not compiled, flashed or deployed**.
> No physical sensor has been tested. FrostIQ is operational monitoring and decision support; it makes
> no claim of regulatory compliance or of product safety.

## 1. Introduction
FrostIQ watches temperature and humidity of temperature-sensitive goods in storage and transport, raises
explainable alerts, keeps the history and gives operators a workflow to investigate and close each incident.

## 2. Problem statement
Food, vaccines and medicines can be damaged when conditions drift. Problems are found late, missing data is
mistaken for "all fine", sensor faults look like real excursions, and investigations are manual.

## 3. Proposed solution
| Problem | FrostIQ |
|---|---|
| Value outside limits | Configurable limits per product profile, persistence window, hysteresis, exact time outside limits |
| Humidity out of range | Configurable humidity range with its own incident type (can be disabled) |
| Sensor trouble | Separate *sensor fault* and *device offline* incidents, never counted as temperature excursions |
| Missing data | Gaps are recorded as "unknown", not as safe and not as exposure |
| Unusual readings | Explainable statistical flags (spike, outlier, trend, flatline) shown as hints only |
| Slow response | Incident workflow: acknowledge, checklist, notes, escalation, human-only resolution, audit trail |

## 4. Key features
- Live dashboard, shipment detail charts, device list with battery and last-seen, alert history
- Configurable alert rules per product profile (limits are **examples; set them from approved requirements**)
- Device registration with per-device API key; devices post readings to `POST /api/readings`
- Hardware abstraction (`SensorDriver`) plus a sensor simulator; every simulated reading is labelled SIMULATED
- Time-filtered history, CSV export, analytics, printable reports
- Transparent risk score with contributing factors, and a rule-based incident summary built from stored data
- Roles (viewer, operator, admin), audit log, input validation, login lockout
- Optional AWS deployment: IoT Core, Lambda, DynamoDB, SNS, Cognito (see `docs/deploy-aws.md`)

## 5. Architecture
```mermaid
flowchart LR
  S[Sensor DHT22] --> E[ESP32 firmware]
  SIM[Simulator] --> C[Device client]
  E -- "HTTP POST + device key" --> API[Backend API]
  C -- "HTTP POST + device key" --> API
  API --> V[Validation] --> D[Detection engine] --> DB[(SQLite or DynamoDB)]
  D --> I[Incidents + notifications]
  DB --> UI[Dashboard]
```
More diagrams (components, ER, device communication, AWS): [docs/architecture.md](docs/architecture.md).

## 6. Technology stack
| Layer | Choice | Why |
|---|---|---|
| Backend | Python 3.11+ standard library | Zero install, runs anywhere, same code in Lambda |
| Storage | SQLite locally, DynamoDB on AWS | Same small adapter API, tested on both (DynamoDB only on a fake table) |
| Frontend | Plain JavaScript + SVG charts | No build step, works offline. A React rewrite is on the roadmap |
| Firmware | Arduino framework for ESP32 + DHT22 | Common, cheap hardware |
| Analytics | Rolling statistics in pure Python | Explainable; no training data exists yet for ML |
| CI | GitHub Actions | Runs unit tests and syntax checks |

Full decision table: [docs/architecture.md](docs/architecture.md#technology-decisions).

## 7. Hardware requirements
Optional for the demo. For real sensing: ESP32 dev board, DHT22 (or compatible), 10 kΩ pull-up if your module lacks one, USB cable.
Wiring: [docs/hardware-setup.md](docs/hardware-setup.md). **Not yet tested on hardware.**

## 8. Software requirements
Python 3.11 or newer. Optional: Node 18+ (syntax check), Playwright (browser test), Arduino IDE (firmware), AWS CLI and SAM (cloud).

## 9. Installation
```bash
git clone https://github.com/TheArjun1/frostiq.git
cd frostiq
```
No packages to install. Details: [docs/installation.md](docs/installation.md).

## 10. Environment configuration
| Variable | Meaning |
|---|---|
| `FROSTIQ_PASSWORD` | Password for the local users admin / operator / viewer. Random if unset (printed at start) |

`.env.example` documents these; the app reads real environment variables (it does not load `.env` files).

## 11. Running locally
```powershell
python run.py            # Windows PowerShell
python3 run.py           # macOS / Linux
```
Open http://127.0.0.1:8000, sign in as `admin`. **Simulator lab → device → `sustained` → Start** creates an incident in about 30 s.
Use `python run.py --no-demo` to start without simulated devices.

## 12. API documentation
[docs/api-reference.md](docs/api-reference.md). Main routes: `POST /api/readings` (device key), `GET /api/shipments`, `GET /api/incidents`, incident actions, `GET /api/analytics`.

## 13. Hardware setup
[docs/hardware-setup.md](docs/hardware-setup.md) and [firmware/esp32](firmware/esp32/frostiq_esp32.ino).
No hardware? `python scripts/device_client.py` sends simulated readings through the same HTTP path (verified locally).

## 14. Dashboard screenshots
| Shipment detail | Incident investigation | Mobile |
|---|---|---|
| <img src="docs/screenshots/shipment.png" width="320"> | <img src="docs/screenshots/incident.png" width="320"> | <img src="docs/screenshots/mobile.png" width="140"> |

Screenshots come from the real app running on simulated data.

## 15. Testing
```bash
python -m unittest discover -s tests -v   # 54 tests
python tests/e2e_browser.py               # needs: pip install playwright && playwright install chromium
python scripts/evaluate_anomaly.py        # metrics on synthetic data
```
Results and the 15 mandatory scenarios: [docs/test-report.md](docs/test-report.md). Firmware, AWS and real sensors: **not executed**.

## 16. Roadmap
- [ ] Flash and test the ESP32 firmware on real hardware, then record results
- [ ] Deploy to AWS and verify end to end
- [ ] Move the UI to React/TypeScript with a dark control-room theme
- [ ] Evaluate Isolation Forest once real labelled data exists
- [ ] MQTT transport, user management page, data retention policy, PostgreSQL option

## 17. Limitations
- Never tested with physical sensors. AWS parts never run on a real account.
- Demo profiles use short windows and example limits; real limits must come from validated product requirements.
- Anomaly metrics (precision 0.87, recall 0.52 on synthetic data) say nothing about real shipments.
- "Incident summary" is a template, not a language model. Risk-score weights are hand-chosen, not validated.
- Local mode uses plain HTTP and fixed demo accounts: run it on a trusted network only.

## 18. Contributors
[Arjun Pandey](https://github.com/TheArjun1). See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).

## 19. License
MIT. See [LICENSE](LICENSE).
