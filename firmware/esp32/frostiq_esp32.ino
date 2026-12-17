// FrostIQ ESP32 firmware (Arduino framework) - DHT22 temperature and humidity over Wi-Fi.
//
// STATUS: written but NOT compiled and NOT tested on physical hardware.
// Copy config.example.h to config.h and fill it in. Never commit config.h.
//
// Libraries (Arduino Library Manager): "DHT sensor library" by Adafruit, "Adafruit Unified Sensor".
// Board: "ESP32 Dev Module" (Arduino-ESP32 core 2.x or 3.x).

#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <Preferences.h>
#include <DHT.h>
#include <math.h>
#include <time.h>
#include "config.h"

DHT dht(DHT_PIN, DHT22);
Preferences prefs;
uint32_t sequenceNumber = 0;

static bool timeSynced() { return time(nullptr) > 1700000000; }

static void connectWifi() {
  if (WiFi.status() == WL_CONNECTED) return;
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  uint32_t start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 20000) delay(250);
}

static void isoNow(char *out, size_t size) {
  time_t now = time(nullptr);
  struct tm utc;
  gmtime_r(&now, &utc);
  strftime(out, size, "%Y-%m-%dT%H:%M:%SZ", &utc);
}

// Returns the HTTP status code, or a negative value when the request could not be made.
static int sendReading(float temperature, float humidity, bool fault) {
  char stamp[25];
  isoNow(stamp, sizeof(stamp));
  char temp[16] = "null", hum[16] = "null";
  if (!isnan(temperature)) snprintf(temp, sizeof(temp), "%.2f", temperature);
  if (!isnan(humidity)) snprintf(hum, sizeof(hum), "%.1f", humidity);
  char body[320];
  snprintf(body, sizeof(body),
           "{\"device_id\":\"%s\",\"sequence_number\":%lu,\"measurement_timestamp\":\"%s\","
           "\"temperature_c\":%s,\"humidity_percent\":%s,\"battery_percent\":null,"
           "\"sensor_status\":\"%s\",\"source_type\":\"physical\"}",
           DEVICE_ID, (unsigned long)sequenceNumber, stamp, temp, hum, fault ? "fault" : "ok");

  HTTPClient http;
  WiFiClientSecure secure;
  WiFiClient plain;
#if USE_TLS
  secure.setCACert(ROOT_CA_PEM);  // verify the server; never use setInsecure() in production
  http.begin(secure, API_URL);
#else
  http.begin(plain, API_URL);  // plain HTTP: local testing only, the key is sent unencrypted
#endif
  http.addHeader("Content-Type", "application/json");
  http.addHeader("X-Device-Key", DEVICE_KEY);
  http.setTimeout(10000);
  int status = http.POST((uint8_t *)body, strlen(body));
  http.end();
  return status;
}

void setup() {
  Serial.begin(115200);
  dht.begin();
  prefs.begin("frostiq", false);
  sequenceNumber = prefs.getUInt("seq", 0);  // survives reboots so sequence numbers keep growing
  connectWifi();
  configTime(0, 0, "pool.ntp.org", "time.google.com");
}

void loop() {
  connectWifi();
  if (WiFi.status() != WL_CONNECTED || !timeSynced()) {
    Serial.println("waiting for Wi-Fi and clock sync");
    delay(2000);
    return;
  }
  float humidity = dht.readHumidity();
  float temperature = dht.readTemperature();
  bool fault = isnan(temperature);  // the backend treats this as a sensor fault, not an excursion

  int status = -1;
  for (int attempt = 0; attempt < 3 && !(status == 200 || status == 422); attempt++) {
    status = sendReading(temperature, humidity, fault);
    if (!(status == 200 || status == 422)) delay(1000 * (attempt + 1));
  }
  Serial.printf("seq=%lu temp=%.2f hum=%.1f -> HTTP %d\n", (unsigned long)sequenceNumber,
                temperature, humidity, status);
  if (status == 200 || status == 422) {  // delivered or permanently rejected
    sequenceNumber++;
    prefs.putUInt("seq", sequenceNumber);
  }
  delay(SEND_INTERVAL_MS);
}
