/*
 * TRMNL Hebrew Recipe Book — device firmware (XIAO ESP32-S3)
 *
 * Deliberately minimal: all recipe logic and Hebrew/RTL rendering live on the
 * Pi server. This firmware just wakes on a button press, fetches a
 * ready-made 800x480 1-bit bitmap over HTTP, draws it, and goes back to
 * deep sleep. It should rarely need to change.
 *
 * TODO before first flash:
 *  - Confirm the exact e-ink panel/controller model from Seeed's
 *    "Schematic of XIAO ePaper Display Dev Board" doc and set the matching
 *    GxEPD2 driver class below (panel init sequences differ per controller).
 *  - Wire a physical push button between BUTTON_PIN and GND (uses the
 *    internal pull-up). BUTTON_PIN must be an RTC-capable GPIO for
 *    esp_sleep_enable_ext0_wakeup to work on wake-from-deep-sleep.
 *  - Set SERVER_HOST to the Pi's mDNS hostname (e.g. "trmnl-server.local"),
 *    confirmed reachable via avahi/mDNS on the same LAN.
 *  - Install libraries: GxEPD2, WiFiManager, ArduinoJson (not required yet,
 *    kept out until needed) via Arduino Library Manager / PlatformIO.
 */

#include <WiFi.h>
#include <WiFiManager.h>
#include <HTTPClient.h>
#include <GxEPD2_BW.h>
#include "esp_sleep.h"

// ---- Configuration ----
#define BUTTON_PIN     GPIO_NUM_1     // TODO: confirm RTC-capable pin per board pinout
#define SERVER_HOST    "trmnl-server.local"
#define SERVER_PORT    8000
#define BATTERY_ADC_PIN A0            // XIAO ESP32-S3 battery voltage sense pin

// TODO: replace with the actual panel driver class for this kit's controller.
// GxEPD2_BW<GxEPD2_750_T7, GxEPD2_750_T7::HEIGHT> display(GxEPD2_750_T7(/*CS=*/ D1, /*DC=*/ D2, /*RST=*/ D3, /*BUSY=*/ D4));

RTC_DATA_ATTR int bootCount = 0;

void connectWiFi() {
  WiFiManager wm;
  // Opens a captive portal named "TRMNL-Recipes-Setup" the first time, or if
  // saved credentials fail — no hardcoded SSID/password to maintain.
  wm.setConfigPortalTimeout(120);
  wm.autoConnect("TRMNL-Recipes-Setup");
}

int readBatteryMillivolts() {
  int raw = analogRead(BATTERY_ADC_PIN);
  // TODO: calibrate against the board's actual divider ratio/reference voltage.
  return (raw * 3300) / 4095 * 2;
}

bool fetchAndDrawRecipe() {
  HTTPClient http;
  String url = String("http://") + SERVER_HOST + ":" + SERVER_PORT +
               "/device/next?battery_mv=" + readBatteryMillivolts();
  http.begin(url);
  int code = http.GET();
  if (code != 200) {
    http.end();
    return false;
  }

  WiFiClient *stream = http.getStreamPtr();
  // TODO: decode the BMP response and draw it via display.drawBitmap(...)
  // once the panel driver above is finalized. Keeping this as a stub so the
  // wake/sleep/network skeleton can be validated independently first.
  http.end();
  return true;
}

void goToSleep() {
  esp_sleep_enable_ext0_wakeup(BUTTON_PIN, LOW);
  esp_deep_sleep_start();
}

void setup() {
  Serial.begin(115200);
  bootCount++;

  pinMode(BUTTON_PIN, INPUT_PULLUP);

  connectWiFi();

  if (WiFi.status() == WL_CONNECTED) {
    fetchAndDrawRecipe();
  }

  WiFi.disconnect(true);
  goToSleep();
}

void loop() {
  // Never reached: setup() ends in deep sleep.
}
