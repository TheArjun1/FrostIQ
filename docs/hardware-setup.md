# Hardware setup (ESP32 + DHT22)
**Status: not compiled and not tested on hardware.** Treat this as a starting point and record what you find.

## Parts
ESP32 dev board, DHT22 (module with pull-up, or bare sensor plus 10 kΩ pull-up), jumper wires, USB cable.

## Wiring
| DHT22 | ESP32 |
|---|---|
| VCC (+) | 3V3 |
| DATA | GPIO 4 (`DHT_PIN`) |
| GND (-) | GND |

## Steps
1. Install Arduino IDE, add the ESP32 board package, install libraries *DHT sensor library* and *Adafruit Unified Sensor*.
2. Start FrostIQ, register a device in **Devices**, assign it to a shipment, copy the key.
3. Copy `firmware/esp32/config.example.h` to `config.h` and fill in Wi-Fi, device id, key and `API_URL`
   (`http://<your-PC-IP>:8000/api/readings`; allow the port in your firewall). `config.h` is git-ignored.
4. Open `frostiq_esp32.ino`, pick *ESP32 Dev Module*, upload, open Serial Monitor at 115200.
5. Expected: `seq=0 temp=.. hum=.. -> HTTP 200`, and the shipment shows `physical` readings.

## Behaviour
Readings wait for Wi-Fi and NTP time; failed sends retry 3 times and the sequence number is kept in flash.
A failed DHT read is sent as a sensor fault. Plain HTTP is for a trusted local network only; for any other use,
serve the API over HTTPS and set `USE_TLS 1` with the server's root certificate.

## Other sensors
Add a `SensorDriver` subclass in `src/frostiq/sensors.py` (Python gateway) or change the read function in the sketch.

## Troubleshooting
| Symptom | Check |
|---|---|
| `waiting for Wi-Fi and clock sync` forever | SSID/password, 2.4 GHz network, internet for NTP |
| HTTP -1 | Wrong IP, firewall, server not running, ESP32 and PC on different networks |
| HTTP 401 | Wrong or rotated key, or `DEVICE_ID` differs from the registered id |
| HTTP 422 | Device not assigned to a shipment, or the reading failed validation (see Audit history) |
| temp `nan` | Wiring, power, wrong pin |
