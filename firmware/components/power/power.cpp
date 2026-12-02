#include "power.h"
#include "config.h"

#include <Arduino.h>

namespace {

LedStatus g_led_status = LedStatus::OFF;
bool g_blink_on = true;
uint32_t g_last_blink_ms = 0;

void writeRgb(uint8_t r, uint8_t g, uint8_t b) {
#if defined(ESP_ARDUINO_VERSION_MAJOR) && (ESP_ARDUINO_VERSION_MAJOR >= 3)
    rgbLedWrite(PIN_RGB_LED, r, g, b);
#else
    neopixelWrite(PIN_RGB_LED, r, g, b);
#endif
}

void writeExternalLeds(bool green, bool yellow, bool red) {
#if ENABLE_EXTERNAL_STATUS_LEDS
    digitalWrite(PIN_LED_GREEN, green ? HIGH : LOW);
    digitalWrite(PIN_LED_YELLOW, yellow ? HIGH : LOW);
    digitalWrite(PIN_LED_RED, red ? HIGH : LOW);
#else
    (void)green;
    (void)yellow;
    (void)red;
#endif
}

void renderLed(LedStatus status, bool blink_phase) {
    constexpr uint8_t kBright = RGB_LED_BRIGHTNESS;
    constexpr uint8_t kDim = RGB_LED_BRIGHTNESS / 3;

    switch (status) {
        case LedStatus::OFF:
            writeRgb(0, 0, 0);
            writeExternalLeds(false, false, false);
            break;
        case LedStatus::CONNECTING:
            writeRgb(0, blink_phase ? kBright : kDim / 2, blink_phase ? kBright : kDim / 2);
            writeExternalLeds(false, blink_phase, false);
            break;
        case LedStatus::KWS_LISTEN:
            writeRgb(0, 0, kDim);
            writeExternalLeds(true, false, false);   // Green = Listening
            break;
        case LedStatus::STREAMING:
            writeRgb(kBright, 0, 0);
            writeExternalLeds(true, false, false);   // Green = Actively listening to child
            break;
        case LedStatus::THINKING:
            writeRgb(kBright, 0, kBright);
            writeExternalLeds(false, true, false);   // Yellow = Thinking
            break;
        case LedStatus::SPEAKING:
            writeRgb(0, kBright, 0);
            writeExternalLeds(false, false, true);   // Red = Speaking
            break;
        case LedStatus::ERROR_BLINK:
            writeRgb(blink_phase ? kBright : 0, 0, 0);
            writeExternalLeds(false, false, blink_phase);  // Blinking Red = Error
            break;
        case LedStatus::PARKED_AMBER:
            writeRgb(kDim, kDim / 2, 0);
            writeExternalLeds(false, true, false);   // Yellow = Parked
            break;
    }
}

}  // namespace

void powerInit() {
    setCpuFrequencyMhz(CPU_FREQ_ACTIVE_MHZ);

#if ENABLE_EXTERNAL_STATUS_LEDS
    pinMode(PIN_LED_GREEN, OUTPUT);
    pinMode(PIN_LED_YELLOW, OUTPUT);
    pinMode(PIN_LED_RED, OUTPUT);
    writeExternalLeds(false, false, false);
#endif

    if (PIN_AUDIO_PWR_EN >= 0) {
        pinMode(PIN_AUDIO_PWR_EN, OUTPUT);
        powerSetAudioRail(true);
    }

    analogReadResolution(12);
    analogSetPinAttenuation(PIN_BATTERY_ADC, ADC_11db);

    powerSetLed(LedStatus::CONNECTING);
    DOLL_LOG("power", "Power ready (CPU=%lu MHz, ADC=GPIO %d, LED=GPIO %d)",
             static_cast<unsigned long>(getCpuFrequencyMhz()), PIN_BATTERY_ADC, PIN_RGB_LED);
}

void powerSetAudioRail(bool enabled) {
    if (PIN_AUDIO_PWR_EN >= 0) {
        digitalWrite(PIN_AUDIO_PWR_EN, enabled ? HIGH : LOW);
    }
}

void powerSetLed(LedStatus status) {
    g_led_status = status;
    g_blink_on = true;
    g_last_blink_ms = millis();
    renderLed(g_led_status, true);
}

void powerUpdateLed() {
    if (g_led_status != LedStatus::CONNECTING && g_led_status != LedStatus::ERROR_BLINK) {
        return;
    }
    const uint32_t interval_ms = (g_led_status == LedStatus::ERROR_BLINK) ? 250UL : 500UL;
    const uint32_t now = millis();
    if ((now - g_last_blink_ms) >= interval_ms) {
        g_last_blink_ms = now;
        g_blink_on = !g_blink_on;
        renderLed(g_led_status, g_blink_on);
    }
}

BatteryTelemetry powerReadBattery() {
    uint32_t sum_mv = 0;
    for (uint32_t i = 0; i < BATTERY_AVG_SAMPLES; ++i) {
        sum_mv += analogReadMilliVolts(PIN_BATTERY_ADC);
        delayMicroseconds(100);
    }

    BatteryTelemetry reading;
    reading.adc_mv = static_cast<float>(sum_mv) / static_cast<float>(BATTERY_AVG_SAMPLES);

    // Bench USB auto-detection: divider not wired yet (< 0.3 V on ADC pin) -> clean 100% USB status
    if (reading.adc_mv < BATTERY_USB_DETECT_MV) {
        reading.usb_powered = true;
        reading.battery_mv = 5000.0f;
        reading.percent = 100;
        return reading;
    }

    reading.usb_powered = false;
    reading.battery_mv = reading.adc_mv * BATTERY_DIVIDER_RATIO;

    const float span = BATTERY_FULL_MV - BATTERY_EMPTY_MV;
    float pct = ((reading.battery_mv - BATTERY_EMPTY_MV) / span) * 100.0f;
    if (pct < 0.0f) {
        pct = 0.0f;
    } else if (pct > 100.0f) {
        pct = 100.0f;
    }
    reading.percent = static_cast<int>(pct + 0.5f);
    return reading;
}

void powerEnterSniffSleepMode() {
    powerSetLed(LedStatus::OFF);
    if (getCpuFrequencyMhz() != CPU_FREQ_SNIFF_MHZ) {
        setCpuFrequencyMhz(CPU_FREQ_SNIFF_MHZ);
    }
    DOLL_LOG("power", "Entered Acoustic Sniff Sleep (CPU=%lu MHz, Wi-Fi OFF, mic sniffing)",
             static_cast<unsigned long>(getCpuFrequencyMhz()));
}

void powerExitSniffSleepMode() {
    if (getCpuFrequencyMhz() != CPU_FREQ_ACTIVE_MHZ) {
        setCpuFrequencyMhz(CPU_FREQ_ACTIVE_MHZ);
    }
    DOLL_LOG("power", "Boosted CPU to %lu MHz for neural wake / active session",
             static_cast<unsigned long>(getCpuFrequencyMhz()));
}

uint32_t powerGetCpuFreqMhz() {
    return getCpuFrequencyMhz();
}
