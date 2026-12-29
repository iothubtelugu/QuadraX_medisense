#ifndef MEDISENSE_CONFIG_H
#define MEDISENSE_CONFIG_H

/**
 * MediSense AI — ESP32 Hardware Configuration & Pin Mapping
 *
 * ELECTRICAL SAFETY WARNINGS:
 * 1. NEVER power SG90 servo motors from the ESP32 3.3V pin or onboard regulator.
 *    Use a dedicated regulated external 5V DC supply (minimum 2A for 4x SG90).
 * 2. Connect the external 5V supply GND to ESP32 GND (common ground).
 * 3. ESP32 GPIO pins are NOT 5V tolerant. If an IR sensor outputs 5V logic,
 *    power it from 3.3V or use a voltage divider / level shifter on the signal pin.
 * 4. Avoid ESP32 boot-strapping pins (GPIO 0, 2, 12, 15) for servo control.
 */

// ---------------------------------------------------------------------------
// Wi-Fi & Laptop Backend Server Configuration
// ---------------------------------------------------------------------------
static const char* WIFI_SSID     = "YOUR_HOTSPOT_SSID";
static const char* WIFI_PASSWORD = "YOUR_HOTSPOT_PASSWORD";
static const char* SERVER_HOST   = "192.168.43.100";   // Laptop IPv4 on hotspot
static const int   SERVER_PORT   = 8000;

// Local HTTP port exposed by ESP32 WebServer in HARDWARE mode
static const int   ESP32_HTTP_PORT = 80;

// ---------------------------------------------------------------------------
// I2C Bus (DS3231 RTC + 16x2 I2C LCD)
// ---------------------------------------------------------------------------
static const int PIN_I2C_SDA = 21;
static const int PIN_I2C_SCL = 22;
static const uint8_t LCD_I2C_ADDR = 0x27;  // Common alternatives: 0x3F
static const int LCD_COLS = 16;
static const int LCD_ROWS = 2;

// ---------------------------------------------------------------------------
// 4x SG90 Servo Motors (PWM-capable non-strapping GPIOs)
// ---------------------------------------------------------------------------
static const int SERVO_PINS[4] = {13, 14, 27, 26};
static const int SERVO_CLOSED_ANGLE[4] = {0, 0, 0, 0};
static const int SERVO_OPEN_ANGLE[4]   = {90, 90, 90, 90};

// ---------------------------------------------------------------------------
// 4x IR Passage Sensors (GPIOs 34 & 35 are input-only — ideal for IR digital out)
// Verify external pull-up/down & 3.3V safe output!
// ---------------------------------------------------------------------------
static const int IR_PINS[4] = {32, 33, 34, 35};

// Set to true for modules outputting LOW when beam is broken / object detected.
// Set to false for modules outputting HIGH when triggered.
static const bool IR_ACTIVE_LOW = true;

// ---------------------------------------------------------------------------
// Indicators & Physical Push Buttons
// ---------------------------------------------------------------------------
static const int PIN_BUZZER     = 25;   // Active buzzer (via transistor if >12mA)
static const int PIN_LED_GREEN  = 18;   // Status / ACK OK LED (with 220-330 ohm resistor)
static const int PIN_LED_RED    = 19;   // Fault / SOS LED (with 220-330 ohm resistor)
static const int PIN_BTN_ACK    = 16;   // Green ACK button (to GND, INPUT_PULLUP)
static const int PIN_BTN_SOS    = 17;   // Red SOS button (to GND, INPUT_PULLUP)

// ---------------------------------------------------------------------------
// Timing & Safety Parameters
// ---------------------------------------------------------------------------
static const unsigned long DISPENSING_TIMEOUT_MS = 8000;
static const unsigned long ACK_TIMEOUT_MS        = 15000;
static const unsigned long HEARTBEAT_INTERVAL_MS = 10000;
static const unsigned long DEBOUNCE_MS           = 250;

#endif  // MEDISENSE_CONFIG_H
