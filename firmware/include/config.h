#pragma once

#include <Arduino.h>
#include <cstddef>
#include <cstdint>

// ============================================================================
// Local Wi-Fi & Server Credentials (copy wifi_secrets.example.h -> wifi_secrets.h)
// ============================================================================
#if defined(__has_include)
#if __has_include("wifi_secrets.h")
#include "wifi_secrets.h"
#endif
#endif

#ifndef WIFI_SSID
#define WIFI_SSID               "YOUR_WIFI_SSID"
#endif
#ifndef WIFI_PASSWORD
#define WIFI_PASSWORD           "YOUR_WIFI_PASSWORD"
#endif
#ifndef SERVER_HOST
#define SERVER_HOST             "192.168.1.100"
#endif
#ifndef SERVER_PORT
#define SERVER_PORT             8000
#endif
#ifndef DOLL_TOKEN
#define DOLL_TOKEN              "change-me"
#endif

// ============================================================================
// Audio Contract (Matches docs/protocol.md Section 1)
// ============================================================================
#define AUDIO_SAMPLE_RATE_HZ        16000U
#define AUDIO_BITS_PER_SAMPLE       16U
#define AUDIO_NUM_CHANNELS          1U
#define AUDIO_BYTES_PER_SAMPLE      2U

// Recommended 20 ms chunk: 320 samples = 640 bytes (signed int16 LE mono)
#define AUDIO_FRAME_MS              20U
#define AUDIO_FRAME_SAMPLES         320U
#define AUDIO_FRAME_BYTES           (AUDIO_FRAME_SAMPLES * AUDIO_BYTES_PER_SAMPLE)

#define I2S_MIC_DMA_BUF_COUNT       8
#define I2S_MIC_DMA_BUF_LEN         AUDIO_FRAME_SAMPLES
#define I2S_SPK_DMA_BUF_COUNT       8
#define I2S_SPK_DMA_BUF_LEN         AUDIO_FRAME_SAMPLES

// ============================================================================
// Confirmed Sfax ESP32-S3 N16R8 Pinout (Zero External Button Required)
// ============================================================================
// INMP441 Digital MEMS Microphone -> I2S_NUM_1 (L/R tied to GND -> Left slot)
#define PIN_MIC_SCK                 42
#define PIN_MIC_WS                  40
#define PIN_MIC_SD                  41

// Speaker Output Mode Selection
//   MODE_PDM_ANALOG_LM386 (1, default): GPIO 6 PDM TX -> 1k + 10nF RC -> analog amp -> speaker
//                                       (the doll uses a PAM8403 board; LM386 / FIT0449 also work; the name is historical)
//   MODE_EXTERNAL_I2S_DAC (0):          External PCM5102 I2S DAC + PAM8403 amp w/ XSMT mute
#define MODE_EXTERNAL_I2S_DAC       0
#define MODE_PDM_ANALOG_LM386       1

#ifndef SPEAKER_OUTPUT_MODE
#define SPEAKER_OUTPUT_MODE         MODE_PDM_ANALOG_LM386
#endif

// Hardware PDM TX pin on I2S_NUM_0 (active when SPEAKER_OUTPUT_MODE == MODE_PDM_ANALOG_LM386)
#define PIN_SPEAKER_PDM_OUT         6

// Optional External I2S DAC pins on I2S_NUM_0 (used only when SPEAKER_OUTPUT_MODE == MODE_EXTERNAL_I2S_DAC)
// (Avoids GPIOs 15/16/17 which drive our 3 breadboard status LEDs, and 35/36/37 used by OPI PSRAM)
#define PIN_DAC_BCK                 12
#define PIN_DAC_WS                  13
#define PIN_DAC_DOUT                7
#define PIN_DAC_XSMT                14

// 3 External Breadboard Status LEDs (each through 220 ohm resistor to GND)
#define ENABLE_EXTERNAL_STATUS_LEDS 1
#define PIN_LED_GREEN               16      // Listening / Ready (confirmed breadboard pin)
#define PIN_LED_YELLOW              15      // Thinking / Connecting (confirmed breadboard pin)
#define PIN_LED_RED                 17      // Speaking / Error (confirmed breadboard pin)

// Optional onboard PCB BOOT button (GPIO 0, Active-LOW) — bench convenience only, no external switch needed
#define ENABLE_BOOT_BUTTON_SHORTCUT 1
#define PIN_WAKE_BUTTON             0
#define WAKE_BUTTON_DEBOUNCE_MS     30UL

// Onboard Addressable RGB Status LED (WS2812 on ESP32-S3-DevKitC-1)
#define PIN_RGB_LED                 48
#define RGB_LED_BRIGHTNESS          36

// Battery Voltage Monitor (ADC1_CH0 = GPIO 1 via 2 x 100k voltage divider)
#define PIN_BATTERY_ADC             1
#define BATTERY_DIVIDER_RATIO       2.0f    // R_top = 100k, R_bot = 100k -> Vbat = 2.0 * Vadc
#define BATTERY_EMPTY_MV            3000.0f // 3.0 V = 0%
#define BATTERY_FULL_MV             4200.0f // 4.2 V = 100%
#define BATTERY_USB_DETECT_MV       300.0f  // < 0.3 V on ADC pin => divider not wired (5 V USB bench mode)
#define BATTERY_AVG_SAMPLES         16U

// Optional Audio Rail Power Switch (set to -1 if not wired yet)
#define PIN_AUDIO_PWR_EN            (-1)

// ============================================================================
// OPI PSRAM Buffers (8 MB Octal PSRAM on N16R8)
// ============================================================================
#define UPLINK_RING_BUFFER_BYTES    262144U // 256 KB (~8.19 s of 16 kHz 16-bit PCM)
#define DOWNLINK_RING_BUFFER_BYTES  524288U // 512 KB (~16.38 s of 16 kHz 16-bit PCM)

// ============================================================================
// On-Device INT8 Neural Wake Word (microWakeWord v2 "Hey Jarvis" on Core 0)
// ============================================================================
#define WAKE_WORD_PHRASE            "Hey Jarvis"
#define WAKE_FEATURE_SIZE           40U     // 40-channel Mel filterbank
#define WAKE_FEATURE_DURATION_MS    30U     // 30 ms analysis window (480 samples)
#define WAKE_FEATURE_STEP_MS        10U     // 10 ms stride (2 feature slices per 20 ms frame)
#define WAKE_SLIDING_WINDOW_SIZE    5U      // Matches hey_jarvis.json manifest
#define WAKE_MIN_WARMUP_SLICES      74U     // Ignore initial startup transient (~0.74 s)
#define WAKE_PROB_THRESHOLD         0.85f   // Tunable [0.80..0.97]; manifest cutoff is 0.97 (0.90 missed too often, 2026-12-04)
#define WAKE_COOLDOWN_MS            1500UL  // Post-trigger refractory cooldown
#define WAKE_TENSOR_ARENA_BYTES     36864U  // 36 KB in OPI PSRAM (manifest minimum: 22,860 B)
#define WAKE_VAR_ARENA_BYTES        8192U   // 8 KB in OPI PSRAM for MicroResourceVariables
#define WAKE_TASK_CORE              0       // Dedicated Core 0 inference worker
#define WAKE_TASK_STACK_BYTES       8192U
#define WAKE_TASK_PRIORITY          3
#define WAKE_PCM_QUEUE_FRAMES       96U     // 96 x 20 ms = 1.9 s Core 1 -> Core 0 queue (in PSRAM): holds the 1 s pre-roll + live audio

// ============================================================================
// Hands-Free Post-Wake End-of-Speech VAD
// ============================================================================
// Tuned after the first voice test (2026-12-04): one 20 ms click counted as "speech started", then
// 0.3 + 0.9 s of quiet ended the turn, so a child who was still thinking was cut off after ~1.3 s.
#define POST_WAKE_SPEECH_START_MS   8000UL  // Thinking time: max wait for the child to start talking
#define VAD_SPEECH_SNR_RATIO        2.5f    // Speech frame RMS > noise_floor * 2.5
#define VAD_MIN_SPEECH_RMS          320.0f  // Minimum voiced RMS (aligned with server VAD_MIN_RMS=300)
#define VAD_MIN_SPEECH_ONSET_MS     160UL   // Voiced time needed before it counts as speech (ignores clicks, taps)
#define VAD_END_SILENCE_MS          1200UL  // Sustained post-speech silence -> send {"type":"end"} (children pause mid-sentence)
#define VAD_HANGOVER_MS             300UL   // Bridges brief inter-word pauses
#define VAD_MAX_UTTERANCE_MS        12000UL // Hard safety cap per utterance, counted from the start of speech

// ============================================================================
// Buttonless Two-Stage Acoustic Sniff Sleep (80 MHz Sniff -> 240 MHz Neural Verify)
// ============================================================================
#define IDLE_SLEEP_TIMEOUT_MS       60000UL  // 60 s inactivity (was 180 s; sleep still hears the wake word) -> enter Sniff Sleep (Wi-Fi OFF); also after the server says "idle"
#define CPU_FREQ_ACTIVE_MHZ         240U
#define CPU_FREQ_SNIFF_MHZ          80U
#define SNIFF_WAKE_SNR_RATIO        3.0f     // Stage 1 energy threshold: 3x ambient noise floor
#define SNIFF_WAKE_MIN_RMS          400.0f
#define SNIFF_CONSECUTIVE_FRAMES    2U       // 2 consecutive 20 ms frames -> Stage 2 neural check
// Wake-word test (2026-12-04): asleep, "Hey Jarvis" was caught ~1 time in 20. The model was reset at "Hey" and
// had only 0.3 s of sound before it, so it was still settling when the phrase ended. Now it gets 1 s of the
// room before "Hey" and a longer window, and the doll no longer sleeps right after each conversation.
// Second test the same day: awake it now wakes, but from sleep it still missed. So by default sleep keeps the
// wake-word model running (Wi-Fi off, CPU at 240 MHz): it costs some battery, but the doll always hears you.
// Set to 0 to go back to the two-stage sniff (lower power, misses more often).
#define SLEEP_KEEPS_WAKE_WORD_ON    1
#define SNIFF_VERIFY_WINDOW_MS      4000UL   // 4.0 s neural verification window at 240 MHz
#define SNIFF_PREROLL_FRAMES        50U      // 1 s pre-roll ring: lets the model and its noise filter settle before "Hey"
// ============================================================================
// Audio Conditioning & Network Timings (matching docs/protocol.md)
// ============================================================================
#define INMP441_SHIFT_BITS          14
#define INMP441_SETTLE_DISCARD_MS   50UL
// Clean unclipped gain for PAM8403 (24 dB fixed gain on 3.3 V rail); tunable live in Parent App #debug
#define SPEAKER_DIGITAL_GAIN        0.35f

#define BATTERY_REPORT_INTERVAL_MS  300000UL // Report battery every 5 minutes
#define HEALTH_CHECK_TIMEOUT_MS     2000U
#define WIFI_CONNECT_TIMEOUT_MS     15000UL
#define RECONNECT_BACKOFF_MIN_MS    1000UL
#define RECONNECT_BACKOFF_MID_MS    2000UL
#define RECONNECT_BACKOFF_MAX_MS    5000UL
// Slow Wi-Fi must not freeze the doll: the core's write() could block ~10 s per frame (2026-12-04: 40-55 s
// freezes on a bad hotspot). A frame now gets at most WS_SEND_DEADLINE_MS; audio waits in the uplink ring
// while the link is busy; a link that takes nothing for WS_SEND_STALL_MS is dropped and reconnected.
#define WS_SEND_DEADLINE_MS         1000UL
#define WS_SEND_STALL_MS            4000UL
#define WS_SLOW_SEND_LOG_MS         250UL

// ============================================================================
// Debug Logging (Non-blocking USB Serial)
// ============================================================================
#ifndef ENABLE_SERIAL_DEBUG
#define ENABLE_SERIAL_DEBUG         1
#endif

#if ENABLE_SERIAL_DEBUG && ARDUINO_USB_MODE && !ARDUINO_USB_CDC_ON_BOOT
#include "HWCDC.h"
// The log goes to the UART port (Serial) and also to the native USB port used for flashing (DollUsbLog,
// defined in main.cpp), so one cable is enough to read it. Nothing is written when no terminal is open.
extern HWCDC DollUsbLog;
#define HWCDCSerial DollUsbLog
#define DOLL_LOG(tag, fmt, ...)                                                    \
    do {                                                                           \
        if (Serial && Serial.availableForWrite() > 0) {                            \
            Serial.printf("[%s] " fmt "\r\n", tag, ##__VA_ARGS__);                 \
        }                                                                          \
        if (HWCDCSerial && HWCDCSerial.availableForWrite() > 0) {                  \
            HWCDCSerial.printf("[%lu %s] " fmt "\r\n", millis(), tag, ##__VA_ARGS__); \
        }                                                                          \
    } while (0)
#elif ENABLE_SERIAL_DEBUG
#define DOLL_LOG(tag, fmt, ...)                                                    \
    do {                                                                           \
        if (Serial && Serial.availableForWrite() > 0) {                            \
            Serial.printf("[%s] " fmt "\r\n", tag, ##__VA_ARGS__);                 \
        }                                                                          \
    } while (0)
#else
#define DOLL_LOG(tag, fmt, ...)     do {} while (0)
#endif
