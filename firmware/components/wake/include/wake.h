#pragma once

#include <cstdint>

/**
 * Dual-mode wake and push-to-talk trigger component:
 *   1. Hardware button on GPIO 0 (Active-LOW, 30 ms software debounce): instant wake, PTT, barge-in.
 *   2. Offline acoustic voice-wake detector (adaptive noise floor + RMS + ZCR gating).
 *
 * Components never call each other directly: main/app_fsm passes RMS & ZCR computed from audio_in.
 */

enum class WakeEvent : uint8_t {
    NONE = 0,
    BUTTON_PRESSED,
    BUTTON_RELEASED,
    ACOUSTIC_WAKE,
};

void wakeInit();
void wakeResetAcoustic();
WakeEvent wakePollButton();
bool wakeIsButtonHeld();
WakeEvent wakeFeedAudioFeatures(float frame_rms, float frame_zcr);
float wakeGetNoiseFloorRms();
