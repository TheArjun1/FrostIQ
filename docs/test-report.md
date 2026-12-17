# Test report

Run on 17 Dec 2026, Linux, Python 3.13, **local only**. 54 automated tests passed (`test_output.txt`).
Scenarios 01-15 ran on SQLite and again through the DynamoDB adapter using an in-memory fake table.
Not executed: real AWS, real sensors, ESP32 firmware (not compiled), Windows.

| ID | Scenario | Input | Expected | Result | Evidence |
|---|---|---|---|---|---|
| T01 | Normal readings | 10 x 5 C | No incident, zero exposure | Passed (2 stores) | `test_01_*` |
| T02 | Above limit once | 5, 9 C | No incident yet; risk shows pending | Passed (2 stores) | `test_02_*` |
| T03 | Sustained excursion | 6 x 11 C | One warning incident, 25 s exposure | Passed (2 stores) | `test_03_*` |
| T04 | Short excursion | 9, 9 then 5 C | No incident; 10 s exposure kept | Passed (2 stores) | `test_04_*` |
| T05 | Gradual warming | +0.2 C per 5 s | One excursion incident | Passed (2 stores) | `test_05_*` |
| T06 | Sudden spike | jump to 15 C | Anomaly flag first, then critical incident | Passed (2 stores) | `test_06_*` |
| T07 | Missing readings | 100 s gap | Gap recorded, not counted as exposure | Passed (2 stores) | `test_07_*` |
| T08 | Disconnection | 30 s silence | One offline incident; clears, stays open for a human | Passed (2 stores) | `test_08_*` |
| T09 | Duplicate | same message twice | Second ignored and counted | Passed (2 stores) | `test_09_*` |
| T10 | Out of order | older message | Stored as late, state unchanged | Passed (2 stores) | `test_10_*` |
| T11 | Invalid payload | 12 bad forms + wrong topic | All rejected and logged | Passed (2 stores) | `test_11_*` |
| T12 | Unauthorised API | no user / low role | 401 / 403 | Passed (2 stores) | `test_12_*` |
| T13 | Database failure | state write raises, then retry | No duplicate incident or alert | Passed (2 stores) | `test_13_*` |
| T14 | Notification failure | sender raises | Incident kept, marked failed, sent once on retry | Passed (2 stores) | `test_14_*` |
| T15 | Concurrent devices | 4 threads x 30 | 4 incidents, 120 readings accepted | Passed (2 stores) | `test_15_*` |

## Added since v0 (all passed)
Humidity rule (open, clear, blip, gap, disable, validation), device keys (hash only, rotate, wrong device),
`POST /api/readings` over real HTTP, Lambda route without user, time filter, simulated sensor label.
A mutation check (humidity rule disabled) made the new tests fail, so they do detect the behaviour.
`scripts/device_client.py` was also run against a live local server: 25 simulated humid readings produced one humidity incident; a wrong key was rejected.

## Browser walkthrough (Chromium)
```
PASS login and dashboard
PASS started sustained scenario from lab
PASS excursion incident appeared from simulated readings
PASS shipment detail with charts
PASS acknowledged incident
PASS checklist update in timeline
PASS condition cleared after recovery, incident still needs a human
PASS resolved with note
PASS page shipments
PASS page devices
PASS page copilot
PASS page analytics
PASS page audit
PASS page settings
PASS page twin/SHP-001
PASS grounded incident summary
PASS created shipment; HTML input shown as text
PASS device registered, API key shown once
PASS API key not shown again after reload
PASS mobile width without page overflow
browser errors: []
server error lines: []
local alerts: 1
exit 0
```

## Anomaly flags on synthetic data
```
Dataset: synthetic, seeds 1000-1049 (thresholds were tuned on seeds 100-149), 120 readings per run, 2 s interval
normal             {'tp': 0, 'fp': 0, 'fn': 0, 'tn': 6000, 'precision': 0.0, 'recall': 0.0, 'f1': 0.0, 'false_positive_rate': 0.0}
spike              {'tp': 450, 'fp': 450, 'fn': 50, 'tn': 5050, 'precision': 0.5, 'recall': 0.9, 'f1': 0.643, 'false_positive_rate': 0.0818}
short_excursion    {'tp': 150, 'fp': 444, 'fn': 0, 'tn': 5406, 'precision': 0.253, 'recall': 1.0, 'f1': 0.403, 'false_positive_rate': 0.0759}
sustained          {'tp': 450, 'fp': 0, 'fn': 5050, 'tn': 500, 'precision': 1.0, 'recall': 0.082, 'f1': 0.151, 'false_positive_rate': 0.0}
gradual_warming    {'tp': 4937, 'fp': 0, 'fn': 513, 'tn': 550, 'precision': 1.0, 'recall': 0.906, 'f1': 0.951, 'false_positive_rate': 0.0}
ALL                {'tp': 5987, 'fp': 894, 'fn': 5613, 'tn': 17506, 'precision': 0.87, 'recall': 0.516, 'f1': 0.648, 'false_positive_rate': 0.0486}
```
Overall precision 0.87, recall 0.52, F1 0.65, false-positive rate 4.9% on our own simulator data (not used for tuning).
This says nothing about real shipments. Recall on sustained excursions is low because a steady high value is not statistically unusual;
the threshold rules catch those. Spikes cause extra flags during recovery.

## Defects found and fixed
- Sensor noise flagged as warming trend.
- Retry after database failure could queue a duplicate alert.
- Temperature anomaly dots drawn on the humidity chart.
- Local alerts labelled sent although only printed.
