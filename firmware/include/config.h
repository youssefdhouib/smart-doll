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
// Confirmed Sfax ESP32-S3 N16R8 Pinout
// ============================================================================
// INMP441 Digital MEMS Microphone -> I2S_NUM_1 (L/R tied to GND -> Left slot)
#define PIN_MIC_SCK                 42
#define PIN_MIC_WS                  40
#define PIN_MIC_SD                  41

// Speaker Output Mode Selection
//   MODE_PDM_ANALOG_LM386 (1, default): GPIO 6 PDM TX -> 1k + 10nF RC -> LM386 / FIT0449 -> 8 ohm speaker
//   MODE_EXTERNAL_I2S_DAC (0):          External PCM5102 I2S DAC + PAM8403 amp w/ XSMT mute
#define MODE_EXTERNAL_I2S_DAC       0
#define MODE_PDM_ANALOG_LM386       1

#ifndef SPEAKER_OUTPUT_MODE
#define SPEAKER_OUTPUT_MODE         MODE_PDM_ANALOG_LM386
#endif

// Hardware PDM TX pin on I2S_NUM_0 (active when SPEAKER_OUTPUT_MODE == MODE_PDM_ANALOG_LM386)
#define PIN_SPEAKER_PDM_OUT         6

// Optional External I2S DAC pins on I2S_NUM_0 (used only when SPEAKER_OUTPUT_MODE == MODE_EXTERNAL_I2S_DAC)
#define PIN_DAC_BCK                 15
#define PIN_DAC_WS                  16
#define PIN_DAC_DOUT                7
#define PIN_DAC_XSMT                17

// Push-to-Talk / Wake Button -> Onboard BOOT button or parallel belly switch (Active-LOW, INPUT_PULLUP)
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
// Audio Conditioning, Wake Detector, Sleep & Network Timings
// ============================================================================
// INMP441 24-bit left-aligned in 32-bit slot: >> 14 gives clean +12 dB voice boost over >> 16
#define INMP441_SHIFT_BITS          14
#define INMP441_SETTLE_DISCARD_MS   50UL
#define SPEAKER_DIGITAL_GAIN        1.0f

// Dual-mode wake trigger: hardware button is always active; acoustic wake is switchable
#define ENABLE_ACOUSTIC_WAKE        1
#define WAKE_RMS_THRESHOLD          650.0f  // Minimum speech RMS above noise floor (matches server VAD >= 300)
#define WAKE_SNR_RATIO              2.5f    // Frame RMS must exceed noise floor by 2.5x
#define WAKE_ZCR_MIN                0.02f   // Reject pure DC / sub-bass thumps
#define WAKE_ZCR_MAX                0.35f   // Reject broadband hiss / high-freq static
#define WAKE_MIN_ACTIVE_FRAMES      8U      // ~160 ms of voiced energy to trigger hands-free wake

// Protocol & lifecycle timers (matching docs/protocol.md)
#define BATTERY_REPORT_INTERVAL_MS  300000UL // Report battery every 5 minutes
#define IDLE_SLEEP_TIMEOUT_MS       120000UL // Enter light sleep after 120 s of inactivity
#define HEALTH_CHECK_TIMEOUT_MS     2000U
#define WIFI_CONNECT_TIMEOUT_MS     15000UL
#define RECONNECT_BACKOFF_MIN_MS    1000UL
#define RECONNECT_BACKOFF_MID_MS    2000UL
#define RECONNECT_BACKOFF_MAX_MS    5000UL
#define WS_HEARTBEAT_PING_MS        15000UL  // Client keepalive (server also pings every 20 s)
#define WS_HEARTBEAT_PONG_MS        5000UL
#define WS_HEARTBEAT_RETRIES        2U

// ============================================================================
// Debug Logging (Non-blocking USB Serial)
// ============================================================================
#ifndef ENABLE_SERIAL_DEBUG
#define ENABLE_SERIAL_DEBUG         1
#endif

#if ENABLE_SERIAL_DEBUG
#define DOLL_LOG(tag, fmt, ...)                                                    \
    do {                                                                           \
        if (Serial && Serial.availableForWrite() > 0) {                            \
            Serial.printf("[%s] " fmt "\r\n", tag, ##__VA_ARGS__);                 \
        }                                                                          \
    } while (0)
#else
#define DOLL_LOG(tag, fmt, ...)     do {} while (0)
#endif
