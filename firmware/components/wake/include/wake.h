#pragma once

#include <cstddef>
#include <cstdint>

/**
 * Neural Wake-Word Spotting ("Hey Jarvis", INT8 TFLite Micro on Core 0),
 * Stage-1 Acoustic Sniff Detector, Hands-Free Post-Wake VAD, and optional
 * onboard GPIO 0 BOOT button shortcut.
 *
 * Strictly obeys docs/architecture.md: never includes or calls audio_in, net, or power.
 * Driven purely by 20 ms (320 samples @ 16 kHz) int16_t PCM frames passed in by main/app_fsm.
 */

enum class WakeEvent : uint8_t {
    NONE = 0,
    NEURAL_WAKE,      // Confirmed "Hey Jarvis" from Core-0 INT8 CNN
    BUTTON_PRESSED,   // Optional onboard PCB BOOT button shortcut (bench testing)
    BUTTON_RELEASED,
};

enum class VadStatus : uint8_t {
    WAITING_FOR_SPEECH = 0,
    SPEAKING,
    NO_SPEECH_TIMEOUT,  // 4.0 s elapsed after wake with no voice activity
    END_OF_SPEECH,      // 900 ms sustained silence after speech (or 10 s cap)
};

/** Initializes TFLite Micro interpreter in OPI PSRAM, microfrontend, and Core-0 worker task. */
bool wakeInit();

/** Enables or pauses Core-0 neural inference (paused during 80 MHz Stage-1 Sniff & STREAMING). */
void wakeSetNeuralActive(bool active);

/** Resets TFLite Micro streaming resource variables, frontend state, and sliding window. */
void wakeResetNeural();

/**
 * Non-blocking push of a 20 ms (320-sample) int16_t PCM frame to Core-0 neural worker.
 * Safe to call from Core 1 audio loop with zero blocking jitter.
 */
bool wakeFeedPcmFrame(const int16_t* pcm16, size_t sample_count);

/** Polls whether Core-0 neural engine confirmed the wake phrase ("Hey Jarvis"). */
bool wakePollNeuralDetection(float* out_confidence = nullptr);

/** Model runs and the highest single score since the last call (for the sleep heartbeat log). */
void wakeTakeStats(uint32_t* runs, float* max_prob);

/** Stage-1 ultra-light acoustic sniff detector for 80 MHz Wi-Fi-off sleep. */
void wakeResetSniff();
bool wakeFeedSniffFrame(float frame_rms);

/** Hands-free post-wake Voice Activity Detector (for automatic {"type":"end"} cutoff). */
void wakeVadReset();
VadStatus wakeVadUpdate(float frame_rms, uint32_t frame_ms);

/** Optional onboard PCB BOOT button (GPIO 0) — bench testing shortcut only. */
WakeEvent wakePollButton();
bool wakeIsButtonHeld();

/** Telemetry helpers. */
size_t wakeGetArenaUsedBytes();
float wakeGetNoiseFloorRms();
