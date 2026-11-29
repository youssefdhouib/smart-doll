#include "power.h"
#include "config.h"

#include <Arduino.h>
#include <driver/gpio.h>
#include <esp_sleep.h>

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

void renderLed(LedStatus status, bool blink_phase) {
    constexpr uint8_t kBright = RGB_LED_BRIGHTNESS;
    constexpr uint8_t kDim = RGB_LED_BRIGHTNESS / 3;

    switch (status) {
        case LedStatus::OFF:
            writeRgb(0, 0, 0);
            break;
        case LedStatus::CONNECTING:
            writeRgb(0, blink_phase ? kBright : kDim / 2, blink_phase ? kBright : kDim / 2);
            break;
        case LedStatus::KWS_LISTEN:
            writeRgb(0, 0, kDim);
            break;
        case LedStatus::STREAMING:
            writeRgb(kBright, 0, 0);
            break;
        case LedStatus::THINKING:
            writeRgb(kBright, 0, kBright);
            break;
        case LedStatus::SPEAKING:
            writeRgb(0, kBright, 0);
            break;
        case LedStatus::ERROR_BLINK:
            writeRgb(blink_phase ? kBright : 0, 0, 0);
            break;
        case LedStatus::PARKED_AMBER:
            writeRgb(kDim, kDim / 2, 0);
            break;
    }
}

}  // namespace

void powerInit() {
    if (PIN_AUDIO_PWR_EN >= 0) {
        pinMode(PIN_AUDIO_PWR_EN, OUTPUT);
        powerSetAudioRail(true);
    }

    analogReadResolution(12);
    analogSetPinAttenuation(PIN_BATTERY_ADC, ADC_11db);

    powerSetLed(LedStatus::CONNECTING);
    DOLL_LOG("power", "Power & ADC1 battery monitor ready (ADC=GPIO %d, LED=GPIO %d)",
             PIN_BATTERY_ADC, PIN_RGB_LED);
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

void powerEnterLightSleep() {
    DOLL_LOG("power", "Entering Light Sleep (press GPIO %d to wake)...", PIN_WAKE_BUTTON);
    if (Serial) {
        Serial.flush();
    }

    powerSetLed(LedStatus::OFF);
    powerSetAudioRail(false);

    // Configure GPIO 0 (active-LOW BOOT / belly switch) as Light Sleep wakeup source
    gpio_wakeup_enable(static_cast<gpio_num_t>(PIN_WAKE_BUTTON), GPIO_INTR_LOW_LEVEL);
    esp_sleep_enable_gpio_wakeup();

    esp_light_sleep_start();

    // Disable GPIO wakeup after resume to avoid spurious interrupts while awake
    gpio_wakeup_disable(static_cast<gpio_num_t>(PIN_WAKE_BUTTON));
    powerSetAudioRail(true);

    // Wait briefly so the wake button press does not immediately double-trigger an action
    const uint32_t wake_ms = millis();
    while (digitalRead(PIN_WAKE_BUTTON) == LOW && (millis() - wake_ms) < 500UL) {
        delay(10);
    }
    delay(WAKE_BUTTON_DEBOUNCE_MS);

    powerSetLed(LedStatus::CONNECTING);
    DOLL_LOG("power", "Woke up from Light Sleep");
}
