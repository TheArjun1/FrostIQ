// Copy this file to config.h and edit it. config.h is ignored by Git: never commit real credentials.
#pragma once

#define WIFI_SSID "your-wifi-name"
#define WIFI_PASSWORD "your-wifi-password"

// Must match a device registered in the FrostIQ dashboard (Devices page). The key is shown once.
#define DEVICE_ID "my-device-001"
#define DEVICE_KEY "fq_paste-the-key-shown-after-registering"

// Local test on your own network (plain HTTP, key is not encrypted):
#define USE_TLS 0
#define API_URL "http://192.168.1.50:8000/api/readings"
// Deployed server: set USE_TLS 1, use the https:// URL and paste the server's root CA certificate here.
// #define ROOT_CA_PEM "-----BEGIN CERTIFICATE-----\n...\n-----END CERTIFICATE-----\n"

#define DHT_PIN 4              // GPIO connected to the DHT22 data pin
#define SEND_INTERVAL_MS 10000 // time between readings
