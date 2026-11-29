#pragma once

#include <cstddef>
#include <cstdint>

/**
 * Microphone capture component (INMP441 on I2S_NUM_1, 16 kHz, 16-bit mono PCM).
 * Ported from verified ESP-IDF 5 driver/i2s_std.h implementation.
 */

bool audioInInit();
void audioInFlushDma();
size_t audioInReadSamples(int16_t* out_pcm16, size_t sample_count, uint32_t timeout_ms);
float audioInComputeRms(const int16_t* pcm16, size_t sample_count);
float audioInComputeZcr(const int16_t* pcm16, size_t sample_count);
