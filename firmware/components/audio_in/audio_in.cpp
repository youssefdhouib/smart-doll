#include "audio_in.h"
#include "config.h"

#include <Arduino.h>
#include <cmath>
#include <driver/i2s_std.h>

namespace {

i2s_chan_handle_t g_mic_rx_chan = nullptr;
int32_t g_mic_raw32_scratch[AUDIO_FRAME_SAMPLES];

inline int16_t convertInmp441Sample(int32_t raw_sample_32) {
    int32_t shifted = raw_sample_32 >> INMP441_SHIFT_BITS;
    if (shifted > 32767) {
        shifted = 32767;
    } else if (shifted < -32768) {
        shifted = -32768;
    }
    return static_cast<int16_t>(shifted);
}

}  // namespace

bool audioInInit() {
    if (g_mic_rx_chan != nullptr) {
        return true;
    }

    i2s_chan_config_t rx_chan_cfg = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_1, I2S_ROLE_MASTER);
    rx_chan_cfg.dma_desc_num = I2S_MIC_DMA_BUF_COUNT;
    rx_chan_cfg.dma_frame_num = I2S_MIC_DMA_BUF_LEN;

    if (i2s_new_channel(&rx_chan_cfg, nullptr, &g_mic_rx_chan) != ESP_OK) {
        DOLL_LOG("audio_in", "ERROR: Failed to allocate I2S_NUM_1 RX channel");
        return false;
    }

    i2s_std_config_t std_cfg = {};
    std_cfg.clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(AUDIO_SAMPLE_RATE_HZ);
    std_cfg.slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(
        I2S_DATA_BIT_WIDTH_32BIT,
        I2S_SLOT_MODE_MONO);
    // INMP441 L/R pin tied to GND -> Left slot only
    std_cfg.slot_cfg.slot_mask = I2S_STD_SLOT_LEFT;

    std_cfg.gpio_cfg.mclk = I2S_GPIO_UNUSED;
    std_cfg.gpio_cfg.bclk = static_cast<gpio_num_t>(PIN_MIC_SCK);
    std_cfg.gpio_cfg.ws = static_cast<gpio_num_t>(PIN_MIC_WS);
    std_cfg.gpio_cfg.dout = I2S_GPIO_UNUSED;
    std_cfg.gpio_cfg.din = static_cast<gpio_num_t>(PIN_MIC_SD);
    std_cfg.gpio_cfg.invert_flags.mclk_inv = false;
    std_cfg.gpio_cfg.invert_flags.bclk_inv = false;
    std_cfg.gpio_cfg.invert_flags.ws_inv = false;

    if (i2s_channel_init_std_mode(g_mic_rx_chan, &std_cfg) != ESP_OK) {
        DOLL_LOG("audio_in", "ERROR: Failed to init I2S_NUM_1 STD RX (SCK=%d WS=%d SD=%d)",
                 PIN_MIC_SCK, PIN_MIC_WS, PIN_MIC_SD);
        return false;
    }

    if (i2s_channel_enable(g_mic_rx_chan) != ESP_OK) {
        DOLL_LOG("audio_in", "ERROR: Failed to enable I2S_NUM_1 RX channel");
        return false;
    }

    // Discard initial 50 ms of power-on MEMS DC settling transient
    const uint32_t settle_samples = (AUDIO_SAMPLE_RATE_HZ * INMP441_SETTLE_DISCARD_MS) / 1000UL;
    uint32_t discarded = 0;
    while (discarded < settle_samples) {
        const size_t chunk = min(static_cast<uint32_t>(AUDIO_FRAME_SAMPLES), settle_samples - discarded);
        size_t bytes_read = 0;
        const esp_err_t err = i2s_channel_read(
            g_mic_rx_chan,
            g_mic_raw32_scratch,
            chunk * sizeof(int32_t),
            &bytes_read,
            50);
        if (err != ESP_OK || bytes_read == 0) {
            break;
        }
        discarded += bytes_read / sizeof(int32_t);
    }

    DOLL_LOG("audio_in", "INMP441 ready on I2S_NUM_1 (SCK=%d WS=%d SD=%d, settled %lu samples)",
             PIN_MIC_SCK, PIN_MIC_WS, PIN_MIC_SD, static_cast<unsigned long>(discarded));
    return true;
}

void audioInFlushDma() {
    if (g_mic_rx_chan == nullptr) {
        return;
    }
    for (int i = 0; i < I2S_MIC_DMA_BUF_COUNT; ++i) {
        size_t bytes_read = 0;
        const esp_err_t err = i2s_channel_read(
            g_mic_rx_chan,
            g_mic_raw32_scratch,
            sizeof(g_mic_raw32_scratch),
            &bytes_read,
            0);
        if (err != ESP_OK || bytes_read == 0) {
            break;
        }
    }
}

size_t audioInReadSamples(int16_t* out_pcm16, size_t sample_count, uint32_t timeout_ms) {
    if (g_mic_rx_chan == nullptr || out_pcm16 == nullptr || sample_count == 0) {
        return 0;
    }

    size_t total_samples = 0;
    while (total_samples < sample_count) {
        const size_t chunk_samples = min(static_cast<size_t>(AUDIO_FRAME_SAMPLES), sample_count - total_samples);
        size_t bytes_read = 0;
        const esp_err_t err = i2s_channel_read(
            g_mic_rx_chan,
            g_mic_raw32_scratch,
            chunk_samples * sizeof(int32_t),
            &bytes_read,
            timeout_ms);
        if (err != ESP_OK || bytes_read == 0) {
            break;
        }

        const size_t got_samples = bytes_read / sizeof(int32_t);
        for (size_t i = 0; i < got_samples; ++i) {
            out_pcm16[total_samples + i] = convertInmp441Sample(g_mic_raw32_scratch[i]);
        }
        total_samples += got_samples;

        if (got_samples < chunk_samples) {
            break;
        }
    }
    return total_samples;
}

float audioInComputeRms(const int16_t* pcm16, size_t sample_count) {
    if (pcm16 == nullptr || sample_count == 0) {
        return 0.0f;
    }
    double sum_sq = 0.0;
    for (size_t i = 0; i < sample_count; ++i) {
        const double v = static_cast<double>(pcm16[i]);
        sum_sq += v * v;
    }
    return static_cast<float>(sqrt(sum_sq / static_cast<double>(sample_count)));
}

float audioInComputeZcr(const int16_t* pcm16, size_t sample_count) {
    if (pcm16 == nullptr || sample_count < 2) {
        return 0.0f;
    }
    size_t crossings = 0;
    for (size_t i = 1; i < sample_count; ++i) {
        if ((pcm16[i - 1] >= 0 && pcm16[i] < 0) || (pcm16[i - 1] < 0 && pcm16[i] >= 0)) {
            ++crossings;
        }
    }
    return static_cast<float>(crossings) / static_cast<float>(sample_count - 1);
}
