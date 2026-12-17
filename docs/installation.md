# Installation
## Run the dashboard locally
1. Install Python 3.11+ from python.org (tick "Add to PATH") and check `python --version`.
2. `git clone https://github.com/TheArjun1/frostiq.git` then `cd frostiq`.
3. `python run.py`. Note the password printed in the terminal (or set `$env:FROSTIQ_PASSWORD` first).
4. Open http://127.0.0.1:8000. Delete the `data` folder to reset.

## Send readings from a client
Register a device in **Devices** (admin), copy the key shown once, assign it to a shipment, then:
```powershell
$env:FROSTIQ_DEVICE_KEY="fq_..."
python scripts/device_client.py --url http://127.0.0.1:8000 --device-id my-device-001 --scenario sustained
```
## Tests
`python -m unittest discover -s tests -v`. Browser test: `pip install playwright`, `playwright install chromium`, `python tests/e2e_browser.py`.

## Troubleshooting
| Problem | Fix |
|---|---|
| `python` not found | Reinstall Python with "Add to PATH", reopen the terminal |
| Port 8000 busy | `python run.py --port 8010` |
| Login fails | Use the password printed at start-up; five wrong tries lock the user for a minute |
| Device client says key rejected | Rotate the key in Devices and use the new one |
