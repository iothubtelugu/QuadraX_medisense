/**
 * MediSense AI — ESP32 DevKit Firmware
 * Intelligent 4-Compartment Medication Dispenser & Emergency Response System
 *
 * Required Arduino Libraries:
 *   - ESP32Servo
 *   - Wire (built-in)
 *   - RTClib (Adafruit)
 *   - LiquidCrystal_I2C
 *   - WiFi (built-in for ESP32)
 *   - HTTPClient (built-in for ESP32)
 *   - WebServer (built-in for ESP32)
 *
 * NOTE: See config.h for electrical safety warnings (external 5V servo supply,
 * common GND, and 3.3V-safe IR sensor outputs).
 */

#include <Wire.h>
#include <WiFi.h>
#include <WebServer.h>
#include <HTTPClient.h>
#include <ESP32Servo.h>
#include <RTClib.h>
#include <LiquidCrystal_I2C.h>
#include "config.h"

// Hardware objects
Servo servos[4];
RTC_DS3231 rtc;
LiquidCrystal_I2C lcd(LCD_I2C_ADDR, LCD_COLS, LCD_ROWS);
WebServer server(ESP32_HTTP_PORT);

bool rtcAvailable = false;

enum DoseState {
  ST_SCHEDULED = 0,
  ST_DISPENSED,
  ST_PASSAGE_DETECTED,
  ST_ACKNOWLEDGED,
  ST_MISSED_DOSE,
  ST_DISPENSE_FAULT
};

DoseState slotState[4] = {ST_SCHEDULED, ST_SCHEDULED, ST_SCHEDULED, ST_SCHEDULED};
unsigned long slotDeadlineMs[4] = {0, 0, 0, 0};

bool emergencyActive = false;
String buzzerPattern = "OFF";
unsigned long lastHeartbeatMs = 0;
unsigned long lastBuzzerToggleMs = 0;
bool buzzerOn = false;
unsigned long lastAckPressMs = 0;
unsigned long lastSosPressMs = 0;

// ---------------------------------------------------------------------------
// Helpers: LCD, Buzzer, LEDs, IR, Servos
// ---------------------------------------------------------------------------
void updateLcd(const String& line1, const String& line2) {
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.print(line1.substring(0, LCD_COLS));
  lcd.setCursor(0, 1);
  lcd.print(line2.substring(0, LCD_COLS));
}

void setServoGate(int slotIdx, bool openGate) {
  if (slotIdx < 0 || slotIdx >= 4) return;
  if (openGate) {
    // Strictly open ONLY the requested compartment
    for (int i = 0; i < 4; i++) {
      servos[i].write(i == slotIdx ? SERVO_OPEN_ANGLE[i] : SERVO_CLOSED_ANGLE[i]);
    }
  } else {
    servos[slotIdx].write(SERVO_CLOSED_ANGLE[slotIdx]);
  }
}

bool isIrTriggered(int slotIdx) {
  int val = digitalRead(IR_PINS[slotIdx]);
  return IR_ACTIVE_LOW ? (val == LOW) : (val == HIGH);
}

String getRtcTimestamp() {
  if (!rtcAvailable) return "";
  DateTime now = rtc.now();
  char buf[24];
  snprintf(buf, sizeof(buf), "%04d-%02d-%02d %02d:%02d:%02d",
           now.year(), now.month(), now.day(),
           now.hour(), now.minute(), now.second());
  return String(buf);
}

void setBuzzer(const String& pattern) {
  buzzerPattern = pattern;
  if (pattern == "OFF") {
    digitalWrite(PIN_BUZZER, LOW);
    buzzerOn = false;
  } else if (pattern == "ACK") {
    digitalWrite(PIN_BUZZER, HIGH);
    delay(120);
    digitalWrite(PIN_BUZZER, LOW);
    buzzerPattern = "OFF";
  }
}

void serviceBuzzerAndLeds() {
  unsigned long now = millis();
  if (buzzerPattern == "SOS") {
    if (now - lastBuzzerToggleMs >= 250) {
      lastBuzzerToggleMs = now;
      buzzerOn = !buzzerOn;
      digitalWrite(PIN_BUZZER, buzzerOn ? HIGH : LOW);
      digitalWrite(PIN_LED_RED, buzzerOn ? HIGH : LOW);
      digitalWrite(PIN_LED_GREEN, LOW);
    }
    return;
  }
  if (buzzerPattern == "REMINDER") {
    if (now - lastBuzzerToggleMs >= 700) {
      lastBuzzerToggleMs = now;
      buzzerOn = !buzzerOn;
      digitalWrite(PIN_BUZZER, buzzerOn ? HIGH : LOW);
    }
    return;
  }
  if (buzzerPattern == "FAULT") {
    if (now - lastBuzzerToggleMs >= 500) {
      lastBuzzerToggleMs = now;
      buzzerOn = !buzzerOn;
      digitalWrite(PIN_BUZZER, buzzerOn ? HIGH : LOW);
      digitalWrite(PIN_LED_RED, buzzerOn ? HIGH : LOW);
    }
    return;
  }
  digitalWrite(PIN_BUZZER, LOW);
  digitalWrite(PIN_LED_GREEN, emergencyActive ? LOW : HIGH);
  digitalWrite(PIN_LED_RED, emergencyActive ? HIGH : LOW);
}

// ---------------------------------------------------------------------------
// Backend HTTP Event Reporting (Gracefully degrades if Wi-Fi drops)
// ---------------------------------------------------------------------------
void reportEventToBackend(const String& eventName, int slotOneBased = 0, const String& msg = "") {
  if (WiFi.status() != WL_CONNECTED) return;

  HTTPClient http;
  String url = String("http://") + SERVER_HOST + ":" + String(SERVER_PORT) + "/api/hardware/event";
  http.begin(url);
  http.setTimeout(2500);
  http.addHeader("Content-Type", "application/json");

  String payload = "{\"event\":\"" + eventName + "\"";
  if (slotOneBased >= 1 && slotOneBased <= 4) {
    payload += ",\"slot\":" + String(slotOneBased);
  }
  String rtcStr = getRtcTimestamp();
  if (rtcStr.length() > 0) {
    payload += ",\"rtc_time\":\"" + rtcStr + "\"";
  }
  if (msg.length() > 0) {
    payload += ",\"message\":\"" + msg + "\"";
  }
  payload += "}";

  http.POST(payload);
  http.end();
}

// ---------------------------------------------------------------------------
// Lightweight JSON integer/string extractor (avoids extra library dependency)
// ---------------------------------------------------------------------------
int extractJsonInt(const String& body, const String& key, int fallback = -1) {
  int idx = body.indexOf("\"" + key + "\"");
  if (idx < 0) return fallback;
  int colon = body.indexOf(':', idx);
  if (colon < 0) return fallback;
  return body.substring(colon + 1).toInt();
}

String extractJsonString(const String& body, const String& key, const String& fallback = "") {
  int idx = body.indexOf("\"" + key + "\"");
  if (idx < 0) return fallback;
  int colon = body.indexOf(':', idx);
  if (colon < 0) return fallback;
  int q1 = body.indexOf('"', colon + 1);
  if (q1 < 0) return fallback;
  int q2 = body.indexOf('"', q1 + 1);
  if (q2 < 0) return fallback;
  return body.substring(q1 + 1, q2);
}

// ---------------------------------------------------------------------------
// ESP32 Local HTTP Server Endpoints (called by Laptop Backend in HARDWARE mode)
// ---------------------------------------------------------------------------
void handleDispense() {
  String body = server.arg("plain");
  int slot = extractJsonInt(body, "slot", -1);
  String action = extractJsonString(body, "action", "OPEN");
  if (slot < 1 || slot > 4) {
    server.send(400, "application/json", "{\"ok\":false,\"error\":\"Invalid slot\"}");
    return;
  }
  int idx = slot - 1;
  if (action == "OPEN") {
    setServoGate(idx, true);
    slotState[idx] = ST_DISPENSED;
    slotDeadlineMs[idx] = millis() + DISPENSING_TIMEOUT_MS;
    if (!emergencyActive) {
      updateLcd("Dispensing Med..", "Slot " + String(slot));
      setBuzzer("REMINDER");
    }
  } else {
    setServoGate(idx, false);
  }
  server.send(200, "application/json", "{\"ok\":true}");
}

void handleLcd() {
  String body = server.arg("plain");
  String l1 = extractJsonString(body, "line1", "MEDISENSE AI");
  String l2 = extractJsonString(body, "line2", "System Ready");
  if (!emergencyActive) updateLcd(l1, l2);
  server.send(200, "application/json", "{\"ok\":true}");
}

void handleBuzzer() {
  String body = server.arg("plain");
  String pat = extractJsonString(body, "pattern", "OFF");
  if (!emergencyActive) setBuzzer(pat);
  server.send(200, "application/json", "{\"ok\":true}");
}

void handleResolve() {
  emergencyActive = false;
  setBuzzer("OFF");
  updateLcd("MEDISENSE AI", "System Ready");
  server.send(200, "application/json", "{\"ok\":true}");
}

void handleStatus() {
  String rtcStr = getRtcTimestamp();
  String json = "{\"ok\":true,\"emergency\":" + String(emergencyActive ? "true" : "false")
              + ",\"rtc_time\":\"" + rtcStr + "\"}";
  server.send(200, "application/json", json);
}

// ---------------------------------------------------------------------------
// Setup & Main Loop
// ---------------------------------------------------------------------------
void setup() {
  Serial.begin(115200);
  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL);

  pinMode(PIN_BUZZER, OUTPUT);
  pinMode(PIN_LED_GREEN, OUTPUT);
  pinMode(PIN_LED_RED, OUTPUT);
  pinMode(PIN_BTN_ACK, INPUT_PULLUP);
  pinMode(PIN_BTN_SOS, INPUT_PULLUP);
  digitalWrite(PIN_BUZZER, LOW);
  digitalWrite(PIN_LED_GREEN, HIGH);
  digitalWrite(PIN_LED_RED, LOW);

  for (int i = 0; i < 4; i++) {
    pinMode(IR_PINS[i], INPUT);
    servos[i].setPeriodHertz(50);
    servos[i].attach(SERVO_PINS[i], 500, 2400);
    servos[i].write(SERVO_CLOSED_ANGLE[i]);
  }

  lcd.init();
  lcd.backlight();
  updateLcd("MEDISENSE AI", "Booting...");

  rtcAvailable = rtc.begin();
  if (rtcAvailable && rtc.lostPower()) {
    rtc.adjust(DateTime(F(__DATE__), F(__TIME__)));
  }

  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  unsigned long startWait = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - startWait < 10000) {
    delay(250);
  }

  if (WiFi.status() == WL_CONNECTED) {
    updateLcd("Wi-Fi Connected", WiFi.localIP().toString());
    reportEventToBackend("HEARTBEAT");
  } else {
    updateLcd("MEDISENSE AI", "Offline Mode");
  }

  server.on("/dispense", HTTP_POST, handleDispense);
  server.on("/lcd", HTTP_POST, handleLcd);
  server.on("/buzzer", HTTP_POST, handleBuzzer);
  server.on("/resolve", HTTP_POST, handleResolve);
  server.on("/status", HTTP_GET, handleStatus);
  server.begin();
}

void loop() {
  server.handleClient();
  serviceBuzzerAndLeds();
  unsigned long now = millis();

  // 1. Independent high-priority SOS push button (works offline & online)
  if (digitalRead(PIN_BTN_SOS) == LOW && (now - lastSosPressMs) > DEBOUNCE_MS) {
    lastSosPressMs = now;
    emergencyActive = true;
    setBuzzer("SOS");
    updateLcd("EMERGENCY ALERT", "HELP REQUESTED");
    reportEventToBackend("SOS", 0, "Physical SOS button pressed");
  }

  // 2. Physical Green ACK button
  if (digitalRead(PIN_BTN_ACK) == LOW && (now - lastAckPressMs) > DEBOUNCE_MS) {
    lastAckPressMs = now;
    for (int i = 0; i < 4; i++) {
      if (slotState[i] == ST_PASSAGE_DETECTED) {
        slotState[i] = ST_ACKNOWLEDGED;
        slotDeadlineMs[i] = 0;
        if (!emergencyActive) {
          setBuzzer("ACK");
          updateLcd("Dose Acknowledged", "S" + String(i + 1) + " Unverified");
        }
        reportEventToBackend("ACK", i + 1);
        break;
      }
    }
  }

  // 3. Per-slot IR passage detection & timeout checks
  for (int i = 0; i < 4; i++) {
    if (slotState[i] == ST_DISPENSED) {
      if (isIrTriggered(i)) {
        setServoGate(i, false);
        slotState[i] = ST_PASSAGE_DETECTED;
        slotDeadlineMs[i] = now + ACK_TIMEOUT_MS;
        if (!emergencyActive) updateLcd("Passage Detected", "Press ACK S" + String(i + 1));
        reportEventToBackend("IR_PASSAGE", i + 1);
      } else if (slotDeadlineMs[i] > 0 && now > slotDeadlineMs[i]) {
        setServoGate(i, false);
        slotState[i] = ST_DISPENSE_FAULT;
        slotDeadlineMs[i] = 0;
        if (!emergencyActive) {
          setBuzzer("FAULT");
          updateLcd("DISPENSE FAULT", "Check Slot " + String(i + 1));
        }
        reportEventToBackend("JAM", i + 1, "No IR passage before timeout");
      }
    } else if (slotState[i] == ST_PASSAGE_DETECTED && slotDeadlineMs[i] > 0 && now > slotDeadlineMs[i]) {
      slotState[i] = ST_MISSED_DOSE;
      slotDeadlineMs[i] = 0;
      if (!emergencyActive) {
        setBuzzer("FAULT");
        updateLcd("Missed Dose", "Slot " + String(i + 1));
      }
    }
  }

  // 4. Periodic heartbeat with DS3231 RTC timestamp
  if (now - lastHeartbeatMs >= HEARTBEAT_INTERVAL_MS) {
    lastHeartbeatMs = now;
    reportEventToBackend("HEARTBEAT");
  }
}
