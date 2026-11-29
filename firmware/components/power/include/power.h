#pragma once

#include <cstdint>

/**
 * Power, Battery ADC Telemetry, RGB Status LED, and Light Sleep component.
 *
 * - Reads battery voltage on ADC1 (GPIO 1) with 16-sample moving average for 2 x 100k divider
 * - Bench USB auto-detection: ADC < 300 mV reports usb_powered=true & battery=100%
 * - Controls onboard WS2812 RGB LED on GPIO 48
 * - Enters ESP32-S3 Light Sleep with GPIO 0 active-LOW wakeup
 */

enum class LedStatus : uint8_t {
    OFF = 0,
    CONNECTING,     // Cyan
    KWS_LISTEN,     // Dim Blue (awake, listening for wake/button)
    STREAMING,      // Solid Red (streaming mic to server)
    THINKING,       // Solid Purple (server STT/LLM/TTS)
    SPEAKING,       // Solid Green (playing TTS audio)
    ERROR_BLINK,    // Blinking Red
    PARKED_AMBER,   // Dim Amber (replaced by code 4000; press button to reconnect)
};

struct BatteryTelemetry {
    int percent = 100;       // Whole integer 0..100 for {"type":"status","battery":N}
    float battery_mv = 5000.0f;
    float adc_mv = 0.0f;
    bool usb_powered = true;
};

void powerInit();
void powerSetAudioRail(bool enabled);
void powerSetLed(LedStatus status);
void powerUpdateLed();
BatteryTelemetry powerReadBattery();
void powerEnterLightSleep();
