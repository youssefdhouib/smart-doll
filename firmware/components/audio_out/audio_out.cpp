#include "audio_out.h"
#include "config.h"
#include "psram_ring_buffer.h"

#include <Arduino.h>
#include <cstring>
#include <driver/gpio.h>

#if SPEAKER_OUTPUT_MODE == MODE_PDM_ANALOG_LM386
#include <driver/i2s_pdm.h>
#else
#include <driver/i2s_std.h>
#endif

namespace {

i2s_chan_handle_t g_spk_tx_chan = nullptr;
bool g_spk_tx_enabled = false;
#if SPEAKER_OUTPUT_MODE == MODE_PDM_ANALOG_LM386
i2s_pdm_tx_gpio_config_t g_pdm_gpio_cfg = {};
#endif
PsramRingBuffer g_downlink_ring;
uint32_t g_current_sample_rate = AUDIO_SAMPLE_RATE_HZ;
float g_digital_gain = SPEAKER_DIGITAL_GAIN;
float g_preemph_prev = 0.0f;
uint32_t g_fade_in_samples = 0;

constexpr uint32_t kFadeInTotalSamples = 160U;  // 10 ms smooth start @ 16 kHz

int16_t g_spk_play_scratch[AUDIO_FRAME_SAMPLES];
int16_t g_spk_silence_frame[AUDIO_FRAME_SAMPLES] = {0};

// Optional 44-byte RIFF/WAV header detector on first chunk of a reply
bool g_probe_wav_header = false;
uint8_t g_header_probe_buf[44];
size_t g_header_probe_len = 0;

// Residual odd-byte carry across fragmented WebSocket binary frames
bool g_has_odd_byte = false;
uint8_t g_odd_byte = 0;
AudioOutReplyStats g_reply_stats;
size_t g_ring_drops_at_start = 0;

inline uint32_t readLe32(const uint8_t* p) {
    return static_cast<uint32_t>(p[0]) |
           (static_cast<uint32_t>(p[1]) << 8) |
           (static_cast<uint32_t>(p[2]) << 16) |
           (static_cast<uint32_t>(p[3]) << 24);
}

inline int16_t processOutputSample(int16_t raw_sample, float gain) {
    // Gentle voice-clarity pre-emphasis: cuts muddy bass boom and brightens consonants for small 8 ohm speakers
    const float x = static_cast<float>(raw_sample);
    float y = 1.15f * (x - 0.45f * g_preemph_prev);
    g_preemph_prev = x;

    // 10 ms smooth fade-in at reply start to avoid speaker pops when enabling PDM TX
    if (g_fade_in_samples < kFadeInTotalSamples) {
        y *= static_cast<float>(g_fade_in_samples) / static_cast<float>(kFadeInTotalSamples);
        ++g_fade_in_samples;
    }

    const float scaled = y * gain;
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

void clampPdmPinLow() {
#if SPEAKER_OUTPUT_MODE == MODE_PDM_ANALOG_LM386
    // Detach GPIO 6 from I2S matrix and hold solidly at 0 V so PAM8403 has zero idle/sleep buzz
    const gpio_num_t pin = static_cast<gpio_num_t>(PIN_SPEAKER_PDM_OUT);
    gpio_reset_pin(pin);
    gpio_set_direction(pin, GPIO_MODE_OUTPUT);
    gpio_set_level(pin, 0);
#endif
}

void enableSpeakerChannel() {
    if (g_spk_tx_chan == nullptr || g_spk_tx_enabled) {
        return;
    }
#if SPEAKER_OUTPUT_MODE == MODE_PDM_ANALOG_LM386
    (void)i2s_channel_reconfig_pdm_tx_gpio(g_spk_tx_chan, &g_pdm_gpio_cfg);
#endif
    if (i2s_channel_enable(g_spk_tx_chan) == ESP_OK) {
        g_spk_tx_enabled = true;
        size_t bytes_written = 0;
        (void)i2s_channel_write(
            g_spk_tx_chan,
            g_spk_silence_frame,
            sizeof(g_spk_silence_frame),
            &bytes_written,
            40);
    }
}

void disableSpeakerChannel() {
    if (g_spk_tx_chan != nullptr && g_spk_tx_enabled) {
        size_t bytes_written = 0;
        (void)i2s_channel_write(
            g_spk_tx_chan,
            g_spk_silence_frame,
            sizeof(g_spk_silence_frame),
            &bytes_written,
            40);
        delay(25);  // Let trailing zero frame drain cleanly before halting PDM carrier
        (void)i2s_channel_disable(g_spk_tx_chan);
        g_spk_tx_enabled = false;
    }
    clampPdmPinLow();
}

bool reconfigureSampleRate(uint32_t new_rate_hz) {
    if (g_spk_tx_chan == nullptr || new_rate_hz < 8000U || new_rate_hz > 48000U) {
        return false;
    }
    if (new_rate_hz == g_current_sample_rate) {
        return true;
    }

    const bool was_enabled = g_spk_tx_enabled;
    if (was_enabled) {
        if (i2s_channel_disable(g_spk_tx_chan) != ESP_OK) {
            return false;
        }
        g_spk_tx_enabled = false;
    }

#if SPEAKER_OUTPUT_MODE == MODE_PDM_ANALOG_LM386
    i2s_pdm_tx_clk_config_t clk_cfg = I2S_PDM_TX_CLK_DAC_DEFAULT_CONFIG(new_rate_hz);
    const esp_err_t err = i2s_channel_reconfig_pdm_tx_clock(g_spk_tx_chan, &clk_cfg);
#else
    i2s_std_clk_config_t clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(new_rate_hz);
    const esp_err_t err = i2s_channel_reconfig_std_clock(g_spk_tx_chan, &clk_cfg);
#endif

    esp_err_t en_err = ESP_OK;
    if (was_enabled) {
        en_err = i2s_channel_enable(g_spk_tx_chan);
        if (en_err == ESP_OK) {
            g_spk_tx_enabled = true;
        }
    }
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
    // Prevent ESP32-S3 sigma-delta overload (muffled/drowning sound) and cut sub-185 Hz bass boom
    pdm_cfg.slot_cfg.hp_scale = I2S_PDM_SIG_SCALING_DIV_2;
    pdm_cfg.slot_cfg.hp_en = true;
    pdm_cfg.slot_cfg.hp_cut_off_freq_hz = 185.0f;

    pdm_cfg.gpio_cfg.clk = I2S_GPIO_UNUSED;
    pdm_cfg.gpio_cfg.dout = static_cast<gpio_num_t>(PIN_SPEAKER_PDM_OUT);
#if SOC_I2S_PDM_MAX_TX_LINES > 1
    pdm_cfg.gpio_cfg.dout2 = I2S_GPIO_UNUSED;
#endif
    pdm_cfg.gpio_cfg.invert_flags.clk_inv = false;
    g_pdm_gpio_cfg = pdm_cfg.gpio_cfg;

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

    g_current_sample_rate = AUDIO_SAMPLE_RATE_HZ;
    g_spk_tx_enabled = false;
    // Keep PDM TX disabled and GPIO 6 clamped LOW on boot so speaker is dead-silent until speaking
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
    g_preemph_prev = 0.0f;
    g_fade_in_samples = 0;

    if (sample_rate_hz >= 8000U && sample_rate_hz <= 48000U) {
        reconfigureSampleRate(sample_rate_hz);
    }

    enableSpeakerChannel();
    g_reply_stats = AudioOutReplyStats{};
    g_reply_stats.start_ms = millis();
    g_reply_stats.sample_rate_hz = g_current_sample_rate;
    g_ring_drops_at_start = g_downlink_ring.overflowDrops();
    setAmpMute(false);
}

size_t audioOutEnqueuePcm(const uint8_t* data, size_t len) {
    if (data == nullptr || len == 0) {
        return 0;
    }

    ++g_reply_stats.rx_frames;
    g_reply_stats.rx_bytes += static_cast<uint32_t>(len);
    const size_t n_samples = len / sizeof(int16_t);
    const int16_t* pcm = reinterpret_cast<const int16_t*>(data);
    for (size_t i = 0; i < n_samples; ++i) {
        const int32_t a = abs(static_cast<int32_t>(pcm[i]));
        if (a > g_reply_stats.rx_peak) {
            g_reply_stats.rx_peak = a;
        }
    }

    if (!g_probe_wav_header) {
        const size_t pushed = enqueueAlignedPcm(data, len);
        g_reply_stats.ring_drops = static_cast<uint32_t>(g_downlink_ring.overflowDrops() - g_ring_drops_at_start);
        return pushed;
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
    for (size_t i = 0; i < samples; ++i) {
        g_spk_play_scratch[i] = processOutputSample(g_spk_play_scratch[i], g_digital_gain);
    }

    if (!g_spk_tx_enabled) {
        enableSpeakerChannel();
    }

    size_t bytes_written = 0;
    const esp_err_t err = i2s_channel_write(
        g_spk_tx_chan,
        g_spk_play_scratch,
        samples * sizeof(int16_t),
        &bytes_written,
        50);
    if (err != ESP_OK) {
        ++g_reply_stats.i2s_errors;
        g_reply_stats.last_i2s_err = static_cast<int32_t>(err);
    }
    g_reply_stats.played_bytes += static_cast<uint32_t>(bytes_written);
    g_reply_stats.play_ms = millis() - g_reply_stats.start_ms;
    g_reply_stats.ring_drops = static_cast<uint32_t>(g_downlink_ring.overflowDrops() - g_ring_drops_at_start);
    return bytes_written;
}

AudioOutReplyStats audioOutGetReplyStats() {
    AudioOutReplyStats snap = g_reply_stats;
    snap.ring_drops = static_cast<uint32_t>(g_downlink_ring.overflowDrops() - g_ring_drops_at_start);
    if (snap.start_ms != 0 && snap.play_ms == 0) {
        snap.play_ms = millis() - snap.start_ms;
    }
    return snap;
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
    disableSpeakerChannel();
    setAmpMute(true);
}

void audioOutSetGain(float gain) {
    if (gain < 0.05f) {
        gain = 0.05f;
    } else if (gain > 1.0f) {
        gain = 1.0f;
    }
    g_digital_gain = gain;
    DOLL_LOG("audio_out", "Updated speaker digital gain to %.2f", static_cast<double>(g_digital_gain));
}

float audioOutGetGain() {
    return g_digital_gain;
}
