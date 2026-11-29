#include "audio_out.h"
#include "config.h"
#include "psram_ring_buffer.h"

#include <Arduino.h>
#include <cstring>

#if SPEAKER_OUTPUT_MODE == MODE_PDM_ANALOG_LM386
#include <driver/i2s_pdm.h>
#else
#include <driver/i2s_std.h>
#endif

namespace {

i2s_chan_handle_t g_spk_tx_chan = nullptr;
PsramRingBuffer g_downlink_ring;
uint32_t g_current_sample_rate = AUDIO_SAMPLE_RATE_HZ;

int16_t g_spk_play_scratch[AUDIO_FRAME_SAMPLES];
int16_t g_spk_silence_frame[AUDIO_FRAME_SAMPLES] = {0};

// Optional 44-byte RIFF/WAV header detector on first chunk of a reply
bool g_probe_wav_header = false;
uint8_t g_header_probe_buf[44];
size_t g_header_probe_len = 0;

// Residual odd-byte carry across fragmented WebSocket binary frames
bool g_has_odd_byte = false;
uint8_t g_odd_byte = 0;

inline uint32_t readLe32(const uint8_t* p) {
    return static_cast<uint32_t>(p[0]) |
           (static_cast<uint32_t>(p[1]) << 8) |
           (static_cast<uint32_t>(p[2]) << 16) |
           (static_cast<uint32_t>(p[3]) << 24);
}

inline int16_t applyClampedGain(int16_t sample, float gain) {
    if (gain == 1.0f) {
        return sample;
    }
    const float scaled = static_cast<float>(sample) * gain;
    if (scaled >= 32767.0f) {
        return 32767;
    }
    if (scaled <= -32768.0f) {
        return -32768;
    }
    return static_cast<int16_t>(scaled);
}

void setAmpMute(bool muted) {
#if SPEAKER_OUTPUT_MODE == MODE_EXTERNAL_I2S_DAC
    if (PIN_DAC_XSMT >= 0) {
        digitalWrite(PIN_DAC_XSMT, muted ? LOW : HIGH);
    }
#else
    (void)muted;
#endif
}

bool reconfigureSampleRate(uint32_t new_rate_hz) {
    if (g_spk_tx_chan == nullptr || new_rate_hz < 8000U || new_rate_hz > 48000U) {
        return false;
    }
    if (new_rate_hz == g_current_sample_rate) {
        return true;
    }

    if (i2s_channel_disable(g_spk_tx_chan) != ESP_OK) {
        return false;
    }

#if SPEAKER_OUTPUT_MODE == MODE_PDM_ANALOG_LM386
    i2s_pdm_tx_clk_config_t clk_cfg = I2S_PDM_TX_CLK_DAC_DEFAULT_CONFIG(new_rate_hz);
    const esp_err_t err = i2s_channel_reconfig_pdm_tx_clock(g_spk_tx_chan, &clk_cfg);
#else
    i2s_std_clk_config_t clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(new_rate_hz);
    const esp_err_t err = i2s_channel_reconfig_std_clock(g_spk_tx_chan, &clk_cfg);
#endif

    const esp_err_t en_err = i2s_channel_enable(g_spk_tx_chan);
    if (err == ESP_OK && en_err == ESP_OK) {
        g_current_sample_rate = new_rate_hz;
        DOLL_LOG("audio_out", "Reconfigured I2S_NUM_0 playback clock to %lu Hz",
                 static_cast<unsigned long>(new_rate_hz));
        return true;
    }
    return false;
}

size_t enqueueAlignedPcm(const uint8_t* data, size_t len) {
    if (data == nullptr || len == 0) {
        return 0;
    }

    size_t total_pushed = 0;
    size_t offset = 0;

    // Pair any trailing odd byte from the previous fragment with the first new byte
    if (g_has_odd_byte) {
        uint8_t pair[2] = {g_odd_byte, data[0]};
        g_has_odd_byte = false;
        total_pushed += g_downlink_ring.push(pair, sizeof(pair));
        offset = 1;
    }

    const size_t rem = len - offset;
    const size_t even_len = rem & ~static_cast<size_t>(1U);
    if (even_len > 0) {
        total_pushed += g_downlink_ring.push(data + offset, even_len);
    }

    if ((rem & 1U) != 0) {
        g_odd_byte = data[len - 1];
        g_has_odd_byte = true;
    }

    return total_pushed;
}

}  // namespace

bool audioOutInit() {
    if (g_spk_tx_chan != nullptr) {
        return true;
    }

    if (!g_downlink_ring.allocate(DOWNLINK_RING_BUFFER_BYTES, true)) {
        DOLL_LOG("audio_out", "ERROR: Failed to allocate %u-byte downlink ring buffer",
                 DOWNLINK_RING_BUFFER_BYTES);
        return false;
    }
    DOLL_LOG("audio_out", "Downlink ring buffer: %u bytes (%s)",
             static_cast<unsigned int>(g_downlink_ring.capacity()),
             g_downlink_ring.usingPsram() ? "OPI PSRAM" : "Internal SRAM");

#if SPEAKER_OUTPUT_MODE == MODE_EXTERNAL_I2S_DAC
    if (PIN_DAC_XSMT >= 0) {
        pinMode(PIN_DAC_XSMT, OUTPUT);
        setAmpMute(true);
    }
#endif

    i2s_chan_config_t tx_chan_cfg = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
    tx_chan_cfg.dma_desc_num = I2S_SPK_DMA_BUF_COUNT;
    tx_chan_cfg.dma_frame_num = I2S_SPK_DMA_BUF_LEN;
    tx_chan_cfg.auto_clear = true;  // Neutral silence whenever idle

    if (i2s_new_channel(&tx_chan_cfg, &g_spk_tx_chan, nullptr) != ESP_OK) {
        DOLL_LOG("audio_out", "ERROR: Failed to allocate I2S_NUM_0 TX channel");
        return false;
    }

#if SPEAKER_OUTPUT_MODE == MODE_PDM_ANALOG_LM386
    i2s_pdm_tx_config_t pdm_cfg = {};
    pdm_cfg.clk_cfg = I2S_PDM_TX_CLK_DAC_DEFAULT_CONFIG(AUDIO_SAMPLE_RATE_HZ);
    pdm_cfg.slot_cfg = I2S_PDM_TX_SLOT_DAC_DEFAULT_CONFIG(
        I2S_DATA_BIT_WIDTH_16BIT,
        I2S_SLOT_MODE_MONO);
    pdm_cfg.gpio_cfg.clk = I2S_GPIO_UNUSED;
    pdm_cfg.gpio_cfg.dout = static_cast<gpio_num_t>(PIN_SPEAKER_PDM_OUT);
#if SOC_I2S_PDM_MAX_TX_LINES > 1
    pdm_cfg.gpio_cfg.dout2 = I2S_GPIO_UNUSED;
#endif
    pdm_cfg.gpio_cfg.invert_flags.clk_inv = false;

    if (i2s_channel_init_pdm_tx_mode(g_spk_tx_chan, &pdm_cfg) != ESP_OK) {
        DOLL_LOG("audio_out", "ERROR: Failed to init I2S_NUM_0 One-Line DAC PDM TX (GPIO %d)",
                 PIN_SPEAKER_PDM_OUT);
        return false;
    }
#else
    i2s_std_config_t std_cfg = {};
    std_cfg.clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(AUDIO_SAMPLE_RATE_HZ);
    std_cfg.slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(
        I2S_DATA_BIT_WIDTH_16BIT,
        I2S_SLOT_MODE_MONO);
    std_cfg.gpio_cfg.mclk = I2S_GPIO_UNUSED;
    std_cfg.gpio_cfg.bclk = static_cast<gpio_num_t>(PIN_DAC_BCK);
    std_cfg.gpio_cfg.ws = static_cast<gpio_num_t>(PIN_DAC_WS);
    std_cfg.gpio_cfg.dout = static_cast<gpio_num_t>(PIN_DAC_DOUT);
    std_cfg.gpio_cfg.din = I2S_GPIO_UNUSED;

    if (i2s_channel_init_std_mode(g_spk_tx_chan, &std_cfg) != ESP_OK) {
        DOLL_LOG("audio_out", "ERROR: Failed to init I2S_NUM_0 external I2S DAC TX");
        return false;
    }
#endif

    if (i2s_channel_enable(g_spk_tx_chan) != ESP_OK) {
        DOLL_LOG("audio_out", "ERROR: Failed to enable I2S_NUM_0 TX channel");
        return false;
    }

    g_current_sample_rate = AUDIO_SAMPLE_RATE_HZ;
    audioOutSilence();

#if SPEAKER_OUTPUT_MODE == MODE_PDM_ANALOG_LM386
    DOLL_LOG("audio_out", "Speaker ready: I2S_NUM_0 PDM One-Line DAC on GPIO %d @ %u Hz",
             PIN_SPEAKER_PDM_OUT, AUDIO_SAMPLE_RATE_HZ);
#else
    DOLL_LOG("audio_out", "Speaker ready: I2S_NUM_0 External DAC (BCK=%d WS=%d DOUT=%d) @ %u Hz",
             PIN_DAC_BCK, PIN_DAC_WS, PIN_DAC_DOUT, AUDIO_SAMPLE_RATE_HZ);
#endif
    return true;
}

void audioOutBeginReply(uint32_t sample_rate_hz) {
    g_downlink_ring.reset();
    g_probe_wav_header = true;
    g_header_probe_len = 0;
    g_has_odd_byte = false;

    if (sample_rate_hz >= 8000U && sample_rate_hz <= 48000U) {
        reconfigureSampleRate(sample_rate_hz);
    }
    setAmpMute(false);
}

size_t audioOutEnqueuePcm(const uint8_t* data, size_t len) {
    if (data == nullptr || len == 0) {
        return 0;
    }

    if (!g_probe_wav_header) {
        return enqueueAlignedPcm(data, len);
    }

    // Check whether the stream starts with a 44-byte RIFF/WAVE header (HTTP fallback or WAV stream)
    size_t consumed = 0;
    while (g_header_probe_len < 4 && consumed < len) {
        g_header_probe_buf[g_header_probe_len++] = data[consumed++];
    }

    if (g_header_probe_len < 4) {
        return 0;  // Wait for at least 4 bytes before deciding
    }

    const bool looks_like_riff =
        (g_header_probe_buf[0] == 'R' && g_header_probe_buf[1] == 'I' &&
         g_header_probe_buf[2] == 'F' && g_header_probe_buf[3] == 'F');

    if (!looks_like_riff) {
        // Standard raw PCM stream from WebSocket /ws
        g_probe_wav_header = false;
        size_t pushed = enqueueAlignedPcm(g_header_probe_buf, g_header_probe_len);
        g_header_probe_len = 0;
        if (consumed < len) {
            pushed += enqueueAlignedPcm(data + consumed, len - consumed);
        }
        return pushed;
    }

    // Accumulate full 44-byte RIFF/WAVE header to parse true sample rate and strip header cleanly
    while (g_header_probe_len < 44 && consumed < len) {
        g_header_probe_buf[g_header_probe_len++] = data[consumed++];
    }

    if (g_header_probe_len < 44) {
        return 0;
    }

    g_probe_wav_header = false;
    const bool is_wave =
        (g_header_probe_buf[8] == 'W' && g_header_probe_buf[9] == 'A' &&
         g_header_probe_buf[10] == 'V' && g_header_probe_buf[11] == 'E');

    if (is_wave) {
        const uint32_t wav_rate = readLe32(g_header_probe_buf + 24);
        reconfigureSampleRate(wav_rate);
        DOLL_LOG("audio_out", "Stripped 44-byte WAV header (sample_rate=%lu Hz)",
                 static_cast<unsigned long>(wav_rate));
        g_header_probe_len = 0;
        return (consumed < len) ? enqueueAlignedPcm(data + consumed, len - consumed) : 0;
    }

    // False positive ("RIFF" without "WAVE"): pass through untouched
    size_t pushed = enqueueAlignedPcm(g_header_probe_buf, g_header_probe_len);
    g_header_probe_len = 0;
    if (consumed < len) {
        pushed += enqueueAlignedPcm(data + consumed, len - consumed);
    }
    return pushed;
}

size_t audioOutServicePlayback() {
    if (g_spk_tx_chan == nullptr) {
        return 0;
    }

    const size_t avail = g_downlink_ring.size();
    const size_t even_avail = avail & ~static_cast<size_t>(1U);
    if (even_avail == 0) {
        return 0;
    }

    const size_t chunk_bytes = min(even_avail, static_cast<size_t>(AUDIO_FRAME_BYTES));
    const size_t popped = g_downlink_ring.pop(reinterpret_cast<uint8_t*>(g_spk_play_scratch), chunk_bytes);
    if (popped < 2) {
        return 0;
    }

    const size_t samples = popped / sizeof(int16_t);
    if (SPEAKER_DIGITAL_GAIN != 1.0f) {
        for (size_t i = 0; i < samples; ++i) {
            g_spk_play_scratch[i] = applyClampedGain(g_spk_play_scratch[i], SPEAKER_DIGITAL_GAIN);
        }
    }

    size_t bytes_written = 0;
    (void)i2s_channel_write(
        g_spk_tx_chan,
        g_spk_play_scratch,
        samples * sizeof(int16_t),
        &bytes_written,
        50);
    return bytes_written;
}

bool audioOutHasBufferedAudio() {
    return g_downlink_ring.size() >= sizeof(int16_t);
}

size_t audioOutBufferedBytes() {
    return g_downlink_ring.size();
}

size_t audioOutFreeSpace() {
    return g_downlink_ring.freeSpace();
}

void audioOutStopAndSilence() {
    g_downlink_ring.reset();
    g_probe_wav_header = false;
    g_header_probe_len = 0;
    g_has_odd_byte = false;
    audioOutSilence();
}

void audioOutSilence() {
    if (g_spk_tx_chan != nullptr) {
        size_t bytes_written = 0;
        (void)i2s_channel_write(
            g_spk_tx_chan,
            g_spk_silence_frame,
            sizeof(g_spk_silence_frame),
            &bytes_written,
            40);
    }
    setAmpMute(true);
}
