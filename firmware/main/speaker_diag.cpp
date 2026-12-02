/**
 * Smart Doll — 4-Mode GPIO 6 Speaker Diagnostic (ESP32-S3 N16R8)
 *
 * Loops 4 distinct audio output modes on GPIO 6 so we can immediately isolate
 * whether silence is caused by the I2S PDM driver or breadboard/PAM8403 wiring:
 *
 *   GREEN  LED (GPIO 15) -> Test 1: Raw digital square wave tone() on GPIO 6 (440 -> 880 Hz)
 *   YELLOW LED (GPIO 16) -> Test 2: I2S_NUM_0 PDM One-Line DAC (clk=UNUSED, our current mode)
 *   RED    LED (GPIO 17) -> Test 3: I2S_NUM_0 PDM Standard (clk=GPIO 5, dout=GPIO 6)
 *   ALL 3  LEDs          -> Test 4: High-freq 62.5 kHz LEDC PWM DAC on GPIO 6
 */

#include <Arduino.h>
#include <cmath>
#include <cstdint>
#include <driver/i2s_pdm.h>

#include "config.h"

namespace {

constexpr uint32_t kRate = 16000U;
constexpr size_t kChunkSamples = 320U;
int16_t g_buf[kChunkSamples];

void setLeds(bool g, bool y, bool r) {
    digitalWrite(PIN_LED_GREEN, g ? HIGH : LOW);
    digitalWrite(PIN_LED_YELLOW, y ? HIGH : LOW);
    digitalWrite(PIN_LED_RED, r ? HIGH : LOW);
}

void writeSineToI2s(i2s_chan_handle_t ch, float freq_hz, uint32_t dur_ms) {
    const uint32_t total = (kRate * dur_ms) / 1000UL;
    const float peak = 32767.0f * SPEAKER_DIGITAL_GAIN;
    const float step = (2.0f * 3.14159265f * freq_hz) / static_cast<float>(kRate);
    float phase = 0.0f;
    uint32_t done = 0;
    uint32_t total_written = 0;
    uint32_t errs = 0;

    while (done < total) {
        const size_t n = min<size_t>(kChunkSamples, total - done);
        for (size_t i = 0; i < n; ++i) {
            g_buf[i] = static_cast<int16_t>(peak * sinf(phase));
            phase += step;
            if (phase >= 6.2831853f) phase -= 6.2831853f;
        }
        size_t bw = 0;
        esp_err_t e = i2s_channel_write(ch, g_buf, n * sizeof(int16_t), &bw, 100);
        if (e != ESP_OK) ++errs;
        total_written += static_cast<uint32_t>(bw);
        done += n;
    }
    Serial.printf("    -> freq=%.0f Hz wrote=%lu B errs=%lu\r\n",
                  static_cast<double>(freq_hz),
                  static_cast<unsigned long>(total_written),
                  static_cast<unsigned long>(errs));
}

void runTest1RawTone() {
    Serial.println("\n[TEST 1 - GREEN LED] Raw square wave tone() on GPIO 6 (440 Hz -> 880 Hz)");
    setLeds(true, false, false);
    pinMode(PIN_SPEAKER_PDM_OUT, OUTPUT);
    tone(PIN_SPEAKER_PDM_OUT, 440, 700);
    delay(750);
    tone(PIN_SPEAKER_PDM_OUT, 880, 700);
    delay(750);
    noTone(PIN_SPEAKER_PDM_OUT);
    digitalWrite(PIN_SPEAKER_PDM_OUT, LOW);
    setLeds(false, false, false);
}

void runTest2PdmDac(bool use_dummy_clk) {
    if (!use_dummy_clk) {
        Serial.println("\n[TEST 2 - YELLOW LED] I2S_NUM_0 PDM One-Line DAC (clk=UNUSED, dout=GPIO 6)");
        setLeds(false, true, false);
    } else {
        Serial.println("\n[TEST 3 - RED LED] I2S_NUM_0 PDM Standard (clk=GPIO 5, dout=GPIO 6)");
        setLeds(false, false, true);
    }

    i2s_chan_handle_t ch = nullptr;
    i2s_chan_config_t chan_cfg = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
    chan_cfg.dma_desc_num = 8;
    chan_cfg.dma_frame_num = 320;
    chan_cfg.auto_clear = true;

    esp_err_t e1 = i2s_new_channel(&chan_cfg, &ch, nullptr);
    if (e1 != ESP_OK) {
        Serial.printf("    ERROR: i2s_new_channel=%d\r\n", static_cast<int>(e1));
        setLeds(false, false, false);
        return;
    }

    i2s_pdm_tx_config_t cfg = {};
    if (!use_dummy_clk) {
        cfg.clk_cfg = I2S_PDM_TX_CLK_DAC_DEFAULT_CONFIG(kRate);
        cfg.slot_cfg = I2S_PDM_TX_SLOT_DAC_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_MONO);
        cfg.gpio_cfg.clk = I2S_GPIO_UNUSED;
    } else {
        cfg.clk_cfg = I2S_PDM_TX_CLK_DEFAULT_CONFIG(kRate);
        cfg.slot_cfg = I2S_PDM_TX_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_MONO);
        cfg.gpio_cfg.clk = GPIO_NUM_5;
    }
    cfg.gpio_cfg.dout = static_cast<gpio_num_t>(PIN_SPEAKER_PDM_OUT);
#if SOC_I2S_PDM_MAX_TX_LINES > 1
    cfg.gpio_cfg.dout2 = I2S_GPIO_UNUSED;
#endif
    cfg.gpio_cfg.invert_flags.clk_inv = false;

    esp_err_t e2 = i2s_channel_init_pdm_tx_mode(ch, &cfg);
    esp_err_t e3 = (e2 == ESP_OK) ? i2s_channel_enable(ch) : e2;
    Serial.printf("    init=%d enable=%d\r\n", static_cast<int>(e2), static_cast<int>(e3));
    if (e2 == ESP_OK && e3 == ESP_OK) {
        writeSineToI2s(ch, 440.0f, 700);
        writeSineToI2s(ch, 880.0f, 700);
        i2s_channel_disable(ch);
    }
    i2s_del_channel(ch);
    setLeds(false, false, false);
}

void runTest4LedcPwm() {
    Serial.println("\n[TEST 4 - ALL 3 LEDs] High-freq 62.5 kHz LEDC PWM DAC on GPIO 6 (440 -> 880 Hz)");
    setLeds(true, true, true);
    if (!ledcAttach(PIN_SPEAKER_PDM_OUT, 62500, 8)) {
        Serial.println("    ERROR: ledcAttach failed");
        setLeds(false, false, false);
        return;
    }
    const float freqs[2] = {440.0f, 880.0f};
    for (int f = 0; f < 2; ++f) {
        const float step = (2.0f * 3.14159265f * freqs[f]) / 16000.0f;
        float phase = 0.0f;
        const uint32_t samples = 16000U * 700U / 1000U;
        uint32_t next_us = micros();
        for (uint32_t i = 0; i < samples; ++i) {
            const float v = 128.0f + (127.0f * SPEAKER_DIGITAL_GAIN) * sinf(phase);
            ledcWrite(PIN_SPEAKER_PDM_OUT, static_cast<uint32_t>(v));
            phase += step;
            if (phase >= 6.2831853f) phase -= 6.2831853f;
            next_us += 62;  // ~16 kHz
            while (static_cast<int32_t>(micros() - next_us) < 0) {}
        }
    }
    ledcWrite(PIN_SPEAKER_PDM_OUT, 0);
    ledcDetach(PIN_SPEAKER_PDM_OUT);
    setLeds(false, false, false);
}

}  // namespace

void setup() {
    Serial.begin(115200);
    delay(400);
    pinMode(PIN_LED_GREEN, OUTPUT);
    pinMode(PIN_LED_YELLOW, OUTPUT);
    pinMode(PIN_LED_RED, OUTPUT);
    setLeds(false, false, false);

    Serial.println("\n============================================================");
    Serial.println("  SMART DOLL — 4-MODE GPIO 6 SPEAKER DIAGNOSTIC");
    Serial.println("============================================================");
    Serial.println("  GREEN  LED = Test 1: Raw tone() square wave on GPIO 6");
    Serial.println("  YELLOW LED = Test 2: I2S PDM One-Line DAC (clk=UNUSED)");
    Serial.println("  RED    LED = Test 3: I2S PDM Standard (clk=GPIO 5)");
    Serial.println("  ALL 3 LEDs = Test 4: 62.5 kHz LEDC PWM DAC on GPIO 6");
    Serial.println("============================================================");
}

void loop() {
    runTest1RawTone();
    delay(800);
    runTest2PdmDac(false);
    delay(800);
    runTest2PdmDac(true);
    delay(800);
    runTest4LedcPwm();
    delay(1500);
}
