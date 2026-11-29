#pragma once

#include <cstdint>

/**
 * Power, Battery ADC Telemetry, RGB Status LED, and Buttonless Acoustic Sniff-Sleep component.
 *
 * - Reads battery voltage on ADC1 (GPIO 1) with 16-sample moving average for 2 x 100k divider
 * - Bench USB auto-detection: ADC < 300 mV reports usb_powered=true & battery=100%
 * - Controls onboard WS2812 RGB LED on GPIO 48
 * - Scales CPU between 80 MHz (Wi-Fi-off Stage-1 Sniff Sleep) and 240 MHz (Neural Verify / Active)
 *   so the sleeping doll wakes up 100% by voice with zero physical button wiring.
 */

enum class LedStatus : uint8_t {
    OFF = 0,
    CONNECTING,     // Cyan (blinking)
    KWS_LISTEN,     // Dim Blue (awake, listening for "Hey Jarvis")
    STREAMING,      // Solid Red (streaming child's question)
    THINKING,       // Solid Purple (server STT/LLM/TTS)
    SPEAKING,       // Solid Green (playing TTS audio)
    ERROR_BLINK,    // Blinking Red
    PARKED_AMBER,   // Dim Amber (replaced by code 4000; say "Hey Jarvis" to reconnect)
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

/** Drops CPU to 80 MHz and turns off LED for Wi-Fi-off Stage-1 Acoustic Sniff Sleep. */
void powerEnterSniffSleepMode();

/** Boosts CPU back to 240 MHz for Stage-2 neural wake verification or active Wi-Fi turns. */
void powerExitSniffSleepMode();

uint32_t powerGetCpuFreqMhz();
