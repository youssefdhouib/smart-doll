/**
 * Smart Doll — Mic -> Speaker echo test (ESP32-S3 N16R8), no Wi-Fi, no server.
 *
 * Loop: short beep ("speak now") -> record 3 s from the INMP441 -> play the
 * recording back on GPIO 6 through the same PDM path the doll uses -> pause.
 * Recording first and playing after (not live) avoids a feedback howl.
 * The recording is normalised so a quiet voice still plays at a clear level.
 * ECHO_USE_PWM=1 (default) plays through a 62.5 kHz LEDC PWM on GPIO 6 instead of the
 * I2S PDM driver, to tell a PDM problem from an amplifier or speaker problem.
 * Logs on UART0 at 115200 baud.
 */

#include <Arduino.h>
#include <cmath>
#include <cstdint>

#include "audio_in.h"
#include "audio_out.h"
#include "config.h"

#if ENABLE_SERIAL_DEBUG && ARDUINO_USB_MODE && !ARDUINO_USB_CDC_ON_BOOT
HWCDC DollUsbLog;  // the drivers' DOLL_LOG also writes here (defined in main.cpp for the doll firmware)
#endif

#ifndef ECHO_USE_PWM
#define ECHO_USE_PWM 1
#endif

namespace {

constexpr uint32_t kRecordMs = 3000;
constexpr size_t kRecordSamples = (AUDIO_SAMPLE_RATE_HZ * kRecordMs) / 1000UL;
constexpr float kTargetPeak = 28000.0f;
constexpr float kMaxBoost = 30.0f;
constexpr float kPlaybackGain = 0.6f;

int16_t* g_rec = nullptr;
int16_t g_frame[AUDIO_FRAME_SAMPLES];

#if ECHO_USE_PWM
void playPcm(const int16_t* pcm, size_t samples) {
    // 8-bit LEDC PWM at 62.5 kHz, one duty update per 16 kHz sample (same as speaker-diag test 4)
    if (!ledcAttach(PIN_SPEAKER_PDM_OUT, 62500, 8)) {
        Serial.println("ERROR: ledcAttach failed");
        return;
    }
    ledcWrite(PIN_SPEAKER_PDM_OUT, 128);
    uint32_t next_us = micros();
    for (size_t i = 0; i < samples; ++i) {
        int32_t duty = 128 + (static_cast<int32_t>(pcm[i]) >> 8);
        if (duty < 0) duty = 0;
        if (duty > 255) duty = 255;
        ledcWrite(PIN_SPEAKER_PDM_OUT, static_cast<uint32_t>(duty));
        next_us += 62;
        while (static_cast<int32_t>(micros() - next_us) < 0) {}
    }
    ledcWrite(PIN_SPEAKER_PDM_OUT, 0);
    ledcDetach(PIN_SPEAKER_PDM_OUT);
    pinMode(PIN_SPEAKER_PDM_OUT, OUTPUT);
    digitalWrite(PIN_SPEAKER_PDM_OUT, LOW);
}
#else
void playPcm(const int16_t* pcm, size_t samples) {
    audioOutBeginReply(AUDIO_SAMPLE_RATE_HZ);
    size_t sent = 0;
    while (sent < samples) {
        const size_t n = min<size_t>(AUDIO_FRAME_SAMPLES, samples - sent);
        const size_t accepted =
            audioOutEnqueuePcm(reinterpret_cast<const uint8_t*>(pcm + sent), n * sizeof(int16_t));
        sent += accepted / sizeof(int16_t);
        audioOutServicePlayback();
    }
    while (audioOutHasBufferedAudio()) {
        audioOutServicePlayback();
    }
    audioOutStopAndSilence();
}
#endif

void beep(float freq_hz, uint32_t ms) {
    const size_t samples = (AUDIO_SAMPLE_RATE_HZ * ms) / 1000UL;
    const float step = (2.0f * 3.14159265f * freq_hz) / static_cast<float>(AUDIO_SAMPLE_RATE_HZ);
    for (size_t i = 0; i < samples; ++i) {
        g_rec[i] = static_cast<int16_t>(20000.0f * sinf(step * static_cast<float>(i)));
    }
    playPcm(g_rec, samples);
}

}  // namespace

void setup() {
    Serial.begin(115200);
    delay(400);
    Serial.println("\n=== MIC -> SPEAKER ECHO TEST ===");

    g_rec = static_cast<int16_t*>(ps_malloc(kRecordSamples * sizeof(int16_t)));
    if (g_rec == nullptr) {
        Serial.println("ERROR: no PSRAM for the recording buffer");
        while (true) delay(1000);
    }
#if !ECHO_USE_PWM
    if (!audioOutInit()) {
        Serial.println("ERROR: speaker init failed");
        while (true) delay(1000);
    }
    audioOutSetGain(kPlaybackGain);
#endif
    if (!audioInInit()) {
        Serial.println("ERROR: mic init failed");
        while (true) delay(1000);
    }
    Serial.printf("Ready: mic SCK=%d WS=%d SD=%d, speaker GPIO %d, output %s\r\n",
                  PIN_MIC_SCK, PIN_MIC_WS, PIN_MIC_SD, PIN_SPEAKER_PDM_OUT,
                  ECHO_USE_PWM ? "LEDC PWM 62.5 kHz" : "I2S PDM");
}

void loop() {
    Serial.println("\n[beep] Speak after the beep (3 s)...");
    beep(1000.0f, 150);
    delay(100);

    audioInFlushDma();
    size_t got_total = 0;
    while (got_total < kRecordSamples) {
        const size_t want = min<size_t>(AUDIO_FRAME_SAMPLES, kRecordSamples - got_total);
        const size_t got = audioInReadSamples(g_frame, want, 50);
        memcpy(g_rec + got_total, g_frame, got * sizeof(int16_t));
        got_total += got;
    }

    int32_t peak = 0;
    double sum_sq = 0.0;
    for (size_t i = 0; i < kRecordSamples; ++i) {
        const int32_t a = abs(static_cast<int32_t>(g_rec[i]));
        if (a > peak) peak = a;
        sum_sq += static_cast<double>(g_rec[i]) * g_rec[i];
    }
    const double rms = sqrt(sum_sq / kRecordSamples);

    float boost = peak > 0 ? kTargetPeak / static_cast<float>(peak) : kMaxBoost;
    if (boost > kMaxBoost) boost = kMaxBoost;
    if (boost < 1.0f) boost = 1.0f;
    for (size_t i = 0; i < kRecordSamples; ++i) {
        float v = static_cast<float>(g_rec[i]) * boost;
        if (v > 32767.0f) v = 32767.0f;
        if (v < -32768.0f) v = -32768.0f;
        g_rec[i] = static_cast<int16_t>(v);
    }

    Serial.printf("[rec ] peak=%ld rms=%.0f -> boost x%.1f%s\r\n", static_cast<long>(peak), rms,
                  static_cast<double>(boost), peak < 300 ? "  (very quiet: is the mic wired?)" : "");
    Serial.println("[play] Playing your voice back...");
    playPcm(g_rec, kRecordSamples);
    Serial.println("[done]");
    delay(800);
}
