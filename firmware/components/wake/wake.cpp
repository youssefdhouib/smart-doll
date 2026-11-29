#include "wake.h"
#include "config.h"

#include <Arduino.h>

namespace {

bool g_stable_pressed = false;
bool g_last_raw_pressed = false;
uint32_t g_last_change_ms = 0;

// Calibrated offline acoustic wake detector state
float g_noise_floor_rms = 150.0f;
uint16_t g_active_voiced_frames = 0;

}  // namespace

void wakeInit() {
    pinMode(PIN_WAKE_BUTTON, INPUT_PULLUP);
    const bool initial = (digitalRead(PIN_WAKE_BUTTON) == LOW);
    g_stable_pressed = initial;
    g_last_raw_pressed = initial;
    g_last_change_ms = millis();
    wakeResetAcoustic();

    DOLL_LOG("wake", "Wake trigger ready (button=GPIO %d, acoustic_wake=%s)",
             PIN_WAKE_BUTTON, ENABLE_ACOUSTIC_WAKE ? "ON" : "OFF");
}

void wakeResetAcoustic() {
    g_active_voiced_frames = 0;
}

WakeEvent wakePollButton() {
    const bool raw_pressed = (digitalRead(PIN_WAKE_BUTTON) == LOW);
    const uint32_t now = millis();

    if (raw_pressed != g_last_raw_pressed) {
        g_last_raw_pressed = raw_pressed;
        g_last_change_ms = now;
    }

    if ((now - g_last_change_ms) >= WAKE_BUTTON_DEBOUNCE_MS && raw_pressed != g_stable_pressed) {
        g_stable_pressed = raw_pressed;
        return g_stable_pressed ? WakeEvent::BUTTON_PRESSED : WakeEvent::BUTTON_RELEASED;
    }

    return WakeEvent::NONE;
}

bool wakeIsButtonHeld() {
    return g_stable_pressed;
}

WakeEvent wakeFeedAudioFeatures(float frame_rms, float frame_zcr) {
#if !ENABLE_ACOUSTIC_WAKE
    (void)frame_rms;
    (void)frame_zcr;
    return WakeEvent::NONE;
#else
    const bool valid_speech_zcr = (frame_zcr >= WAKE_ZCR_MIN && frame_zcr <= WAKE_ZCR_MAX);
    const float dynamic_thresh = max(WAKE_RMS_THRESHOLD, g_noise_floor_rms * WAKE_SNR_RATIO);

    if (valid_speech_zcr && frame_rms >= dynamic_thresh) {
        ++g_active_voiced_frames;
        if (g_active_voiced_frames >= WAKE_MIN_ACTIVE_FRAMES) {
            g_active_voiced_frames = 0;
            DOLL_LOG("wake", "Acoustic wake triggered (rms=%.1f, floor=%.1f, zcr=%.3f)",
                     frame_rms, g_noise_floor_rms, frame_zcr);
            return WakeEvent::ACOUSTIC_WAKE;
        }
    } else {
        if (g_active_voiced_frames > 0) {
            --g_active_voiced_frames;
        }
        // Slowly adapt ambient room noise floor during non-voiced frames
        g_noise_floor_rms = (0.96f * g_noise_floor_rms) + (0.04f * frame_rms);
        if (g_noise_floor_rms < 50.0f) {
            g_noise_floor_rms = 50.0f;
        } else if (g_noise_floor_rms > 600.0f) {
            g_noise_floor_rms = 600.0f;
        }
    }

    return WakeEvent::NONE;
#endif
}

float wakeGetNoiseFloorRms() {
    return g_noise_floor_rms;
}
