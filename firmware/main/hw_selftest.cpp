/**
 * Smart Doll — Stage 1 Bench Hardware Self-Test (ESP32-S3 N16R8)
 *
 * Verifies breadboard wiring BEFORE connecting Wi-Fi or the PC server:
 *   1. Prints Flash (16 MB) & OPI PSRAM (8 MB) verification on UART0 (115200 baud)
 *   2. Blinks 3 external status LEDs sequentially:
 *        Green  = GPIO 15 (Listening)
 *        Yellow = GPIO 16 (Thinking)
 *        Red    = GPIO 17 (Speaking / Error)
 *   3. Outputs a clean 440 Hz -> 660 Hz test beep on GPIO 6 (I2S_NUM_0 One-Line PDM TX)
 *      capped at 65% max amplitude (safe for PAM8403 temporarily on 3.3 V rail),
 *      then silences GPIO 6 cleanly.
 *   4. Continuously reads INMP441 I2S microphone (SCK=42, WS=40, SD=41, L/R=GND)
 *      and prints live RMS / Peak / ASCII meter at 115200 baud while lighting
 *      Green (quiet) / Yellow (voice >= 300 RMS) / Red (loud clap >= 1500 RMS).
 *
 * Never touches GPIOs 35, 36, 37 (reserved for Octal PSRAM).
 */

#include <Arduino.h>
#include <cmath>
#include <cstdint>

#include "audio_in.h"
#include "audio_out.h"
#include "config.h"

namespace {

int16_t g_mic_buf[AUDIO_FRAME_SAMPLES];
int16_t g_tone_buf[AUDIO_FRAME_SAMPLES];

void setLeds(bool g, bool y, bool r) {
    digitalWrite(PIN_LED_GREEN, g ? HIGH : LOW);
    digitalWrite(PIN_LED_YELLOW, y ? HIGH : LOW);
    digitalWrite(PIN_LED_RED, r ? HIGH : LOW);
}

void playTestToneHz(float freq_hz, uint32_t duration_ms, float amplitude_fraction) {
    const uint32_t total_samples = (AUDIO_SAMPLE_RATE_HZ * duration_ms) / 1000UL;
    const float peak = 32767.0f * amplitude_fraction;  // Capped <= 65% for 3.3 V PAM8403 safety
    const float phase_step = (2.0f * 3.14159265f * freq_hz) / static_cast<float>(AUDIO_SAMPLE_RATE_HZ);

    audioOutBeginReply(AUDIO_SAMPLE_RATE_HZ);

    float phase = 0.0f;
    uint32_t generated = 0;
    while (generated < total_samples) {
        const size_t n = min<size_t>(AUDIO_FRAME_SAMPLES, total_samples - generated);
        for (size_t i = 0; i < n; ++i) {
            g_tone_buf[i] = static_cast<int16_t>(peak * sinf(phase));
            phase += phase_step;
            if (phase >= 6.2831853f) {
                phase -= 6.2831853f;
            }
        }
        // Enqueue directly (note: audioOutServicePlayback also applies SPEAKER_DIGITAL_GAIN=0.65;
        // we keep peak at full 1.0 in tone buffer so final PDM output is exactly 65% max amplitude!)
        audioOutEnqueuePcm(reinterpret_cast<const uint8_t*>(g_tone_buf), n * sizeof(int16_t));
        while (audioOutHasBufferedAudio()) {
            audioOutServicePlayback();
        }
        generated += n;
    }

    audioOutStopAndSilence();
}

}  // namespace

void setup() {
    Serial.begin(115200);
    delay(400);

    Serial.println();
    Serial.println("============================================================");
    Serial.println("  SMART DOLL — STAGE 1 HARDWARE SELF-TEST (ESP32-S3 N16R8)");
    Serial.println("============================================================");
    Serial.printf("Flash Size: %lu bytes | PSRAM: %s (%lu bytes, free %lu bytes)\r\n",
                  static_cast<unsigned long>(ESP.getFlashChipSize()),
                  psramFound() ? "OK (OPI)" : "MISSING!",
                  static_cast<unsigned long>(ESP.getPsramSize()),
                  static_cast<unsigned long>(ESP.getFreePsram()));

    // ------------------------------------------------------------------------
    // Step 1: Status LEDs sequential check (GPIO 15 = Green, 16 = Yellow, 17 = Red)
    // ------------------------------------------------------------------------
    pinMode(PIN_LED_GREEN, OUTPUT);
    pinMode(PIN_LED_YELLOW, OUTPUT);
    pinMode(PIN_LED_RED, OUTPUT);
    setLeds(false, false, false);

    Serial.println("\n[1/3] Blinking Status LEDs (Green=GPIO15, Yellow=GPIO16, Red=GPIO17)...");
    for (int cycle = 0; cycle < 2; ++cycle) {
        Serial.println("  -> GREEN  (GPIO 15) ON");
        setLeds(true, false, false);
        delay(450);

        Serial.println("  -> YELLOW (GPIO 16) ON");
        setLeds(false, true, false);
        delay(450);

        Serial.println("  -> RED    (GPIO 17) ON");
        setLeds(false, false, true);
        delay(450);
    }
    setLeds(false, false, false);

    // ------------------------------------------------------------------------
    // Step 2: Speaker PDM TX test beep on GPIO 6 at 65% max amplitude
    // ------------------------------------------------------------------------
    Serial.println("\n[2/3] Initializing I2S_NUM_0 One-Line PDM TX on GPIO 6...");
    if (!audioOutInit()) {
        Serial.println("  ERROR: audioOutInit() FAILED!");
        setLeds(false, false, true);
        while (true) {
            delay(500);
        }
    }

    Serial.println("  -> Playing 440 Hz beep (400 ms @ 65% amplitude)...");
    setLeds(false, false, true);
    // audioOutServicePlayback scales by SPEAKER_DIGITAL_GAIN (0.65f), so amplitude_fraction=1.0 -> 65% output
    playTestToneHz(440.0f, 400, 1.0f);
    delay(150);

    Serial.println("  -> Playing 660 Hz beep (350 ms @ 65% amplitude)...");
    playTestToneHz(660.0f, 350, 1.0f);
    setLeds(false, false, false);
    Serial.println("  -> Speaker silenced cleanly (GPIO 6 neutral).");

    // ------------------------------------------------------------------------
    // Step 3: INMP441 I2S Microphone live level meter (SCK=42, WS=40, SD=41)
    // ------------------------------------------------------------------------
    Serial.println("\n[3/3] Initializing INMP441 on I2S_NUM_1 (SCK=42, WS=40, SD=41, L/R=GND)...");
    if (!audioInInit()) {
        Serial.println("  ERROR: audioInInit() FAILED!");
        setLeds(false, false, true);
        while (true) {
            delay(500);
        }
    }

    Serial.println("  -> Live mic meter running! Speak or clap near the INMP441:");
    Serial.println("     (LEDs: Green=quiet, Yellow=voice >=300 RMS, Red=loud >=1500 RMS)");
}

void loop() {
    static uint32_t last_print_ms = 0;
    static float max_rms_window = 0.0f;
    static int32_t max_peak_window = 0;

    const size_t got = audioInReadSamples(g_mic_buf, AUDIO_FRAME_SAMPLES, 30);
    if (got > 0) {
        const float rms = audioInComputeRms(g_mic_buf, got);
        if (rms > max_rms_window) {
            max_rms_window = rms;
        }
        for (size_t i = 0; i < got; ++i) {
            const int32_t a = abs(static_cast<int32_t>(g_mic_buf[i]));
            if (a > max_peak_window) {
                max_peak_window = a;
            }
        }
    }

    const uint32_t now = millis();
    if ((now - last_print_ms) >= 150UL) {
        last_print_ms = now;

        // LED visual loudness feedback
        if (max_rms_window >= 1500.0f) {
            setLeds(false, false, true);   // Red: loud / clap
        } else if (max_rms_window >= 300.0f) {
            setLeds(false, true, false);   // Yellow: speech level (passes server VAD_MIN_RMS=300)
        } else {
            setLeds(true, false, false);   // Green: ambient / quiet
        }

        // 30-char ASCII bar graph
        int bars = static_cast<int>(max_rms_window / 120.0f);
        if (bars > 30) bars = 30;
        char meter[32];
        for (int i = 0; i < 30; ++i) {
            meter[i] = (i < bars) ? '#' : '.';
        }
        meter[30] = '\0';

        Serial.printf("MIC | RMS=%6.1f | PEAK=%5ld | [%s]\r\n",
                      max_rms_window,
                      static_cast<long>(max_peak_window),
                      meter);

        max_rms_window = 0.0f;
        max_peak_window = 0;
    }
}
