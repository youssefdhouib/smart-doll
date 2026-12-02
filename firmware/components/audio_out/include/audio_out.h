#pragma once

#include <cstddef>
#include <cstdint>

/**
 * Speaker output component on I2S_NUM_0 backed by a 512 KB OPI PSRAM ring buffer.
 *
 * Default hardware mode (SPEAKER_OUTPUT_MODE == MODE_PDM_ANALOG_LM386):
 *   ESP32-S3 One-Line DAC Hardware PDM TX on GPIO 6 -> 1k + 10nF RC filter -> LM386 / FIT0449 -> 8 ohm speaker.
 * Optional mode (SPEAKER_OUTPUT_MODE == MODE_EXTERNAL_I2S_DAC):
 *   External PCM5102 I2S DAC + PAM8403 amplifier with XSMT mute pin.
 *
 * Supports dynamic sample-rate adaptation and automatic 44-byte RIFF/WAV header
 * stripping so neither raw PCM nor WAV-wrapped replies cause speaker pops.
 */

struct AudioOutReplyStats {
    uint32_t rx_frames = 0;
    uint32_t rx_bytes = 0;
    int32_t rx_peak = 0;
    uint32_t ring_drops = 0;
    uint32_t played_bytes = 0;
    uint32_t i2s_errors = 0;
    int32_t last_i2s_err = 0;
    uint32_t start_ms = 0;
    uint32_t play_ms = 0;
    uint32_t sample_rate_hz = 16000U;
};

bool audioOutInit();
void audioOutBeginReply(uint32_t sample_rate_hz);
size_t audioOutEnqueuePcm(const uint8_t* data, size_t len);
size_t audioOutServicePlayback();
bool audioOutHasBufferedAudio();
size_t audioOutBufferedBytes();
size_t audioOutFreeSpace();
void audioOutStopAndSilence();
void audioOutSilence();
void audioOutSetGain(float gain);
float audioOutGetGain();
AudioOutReplyStats audioOutGetReplyStats();
