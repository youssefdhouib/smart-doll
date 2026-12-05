#include "wake.h"
#include "config.h"
#include "hey_jarvis_model_data.h"

#include <Arduino.h>
#include <algorithm>
#include <atomic>
#include <cstring>

#include "freertos/FreeRTOS.h"
#include "freertos/idf_additions.h"  // xQueueCreateWithCaps

extern "C" {
#include "frontend.h"
#include "frontend_util.h"
}

#include "tensorflow/lite/micro/micro_allocator.h"
#include "tensorflow/lite/micro/micro_interpreter.h"
#include "tensorflow/lite/micro/micro_mutable_op_resolver.h"
#include "tensorflow/lite/micro/micro_resource_variable.h"
#include "tensorflow/lite/schema/schema_generated.h"

namespace {

// ============================================================================
// Official microWakeWord v2 Frontend Settings (must match training exactly)
// ============================================================================
constexpr float kFilterbankLowerHz = 125.0f;
constexpr float kFilterbankUpperHz = 7500.0f;
constexpr uint8_t kNoiseReductionSmoothingBits = 10;
constexpr float kNoiseReductionEvenSmoothing = 0.025f;
constexpr float kNoiseReductionOddSmoothing = 0.06f;
constexpr float kNoiseReductionMinSignal = 0.05f;
constexpr bool kPcanEnable = true;
constexpr float kPcanStrength = 0.95f;
constexpr float kPcanOffset = 80.0f;
constexpr uint8_t kPcanGainBits = 21;
constexpr bool kLogScaleEnable = true;
constexpr uint8_t kLogScaleShift = 6;

struct PcmQueueFrame {
    int16_t samples[AUDIO_FRAME_SAMPLES];
    uint16_t count;
};

// ============================================================================
// Core-0 Neural Wake-Word Engine State (OPI PSRAM Backed)
// ============================================================================
uint8_t* g_tensor_arena = nullptr;
uint8_t* g_var_arena = nullptr;
tflite::MicroAllocator* g_var_allocator = nullptr;
tflite::MicroResourceVariables* g_resource_vars = nullptr;
tflite::MicroMutableOpResolver<20> g_op_resolver;
tflite::MicroInterpreter* g_interpreter = nullptr;
size_t g_arena_used_bytes = 0;

FrontendConfig g_frontend_cfg = {};
FrontendState g_frontend_state = {};
bool g_frontend_ready = false;

QueueHandle_t g_pcm_queue = nullptr;
TaskHandle_t g_worker_task = nullptr;

std::atomic<bool> g_neural_active{false};
std::atomic<bool> g_wake_detected_flag{false};
std::atomic<uint32_t> g_last_detected_prob_x1000{0};

uint8_t g_prob_window[WAKE_SLIDING_WINDOW_SIZE] = {0};
size_t g_prob_index = 0;
uint8_t g_stride_step = 0;
int32_t g_warmup_remaining = WAKE_SLIDING_WINDOW_SIZE * 3;
uint32_t g_cooldown_until_ms = 0;
uint32_t g_near_miss_log_ms = 0;
std::atomic<uint32_t> g_stat_runs{0};      // model runs since the last wakeTakeStats()
std::atomic<uint32_t> g_stat_max_prob{0};  // highest single score (0-255) since then

// ============================================================================
// Stage-1 Sniff & Post-Wake VAD State (Core 1)
// ============================================================================
float g_noise_floor_rms = 140.0f;
uint8_t g_sniff_hits = 0;

bool g_vad_speech_started = false;
uint32_t g_vad_elapsed_ms = 0;
uint32_t g_vad_silence_ms = 0;
uint32_t g_vad_hangover_ms = 0;
uint32_t g_vad_onset_ms = 0;   // voiced time collected while waiting (decays on quiet frames)
uint32_t g_vad_speech_ms = 0;  // time since speech really started

// Optional onboard PCB BOOT button state
bool g_stable_pressed = false;
bool g_last_raw_pressed = false;
uint32_t g_last_btn_change_ms = 0;

void* allocPsramAligned16(size_t size_bytes) {
    // Request 16-byte aligned memory in 8 MB OPI PSRAM first, then internal SRAM
    void* ptr = nullptr;
    if (psramFound()) {
        ptr = heap_caps_aligned_alloc(16, size_bytes, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    }
    if (ptr == nullptr) {
        ptr = heap_caps_aligned_alloc(16, size_bytes, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    }
    return ptr;
}

bool registerStreamingOps(tflite::MicroMutableOpResolver<20>& resolver) {
    if (resolver.AddCallOnce() != kTfLiteOk) return false;
    if (resolver.AddVarHandle() != kTfLiteOk) return false;
    if (resolver.AddReshape() != kTfLiteOk) return false;
    if (resolver.AddReadVariable() != kTfLiteOk) return false;
    if (resolver.AddStridedSlice() != kTfLiteOk) return false;
    if (resolver.AddConcatenation() != kTfLiteOk) return false;
    if (resolver.AddAssignVariable() != kTfLiteOk) return false;
    if (resolver.AddConv2D() != kTfLiteOk) return false;
    if (resolver.AddMul() != kTfLiteOk) return false;
    if (resolver.AddAdd() != kTfLiteOk) return false;
    if (resolver.AddMean() != kTfLiteOk) return false;
    if (resolver.AddFullyConnected() != kTfLiteOk) return false;
    if (resolver.AddLogistic() != kTfLiteOk) return false;
    if (resolver.AddQuantize() != kTfLiteOk) return false;
    if (resolver.AddDepthwiseConv2D() != kTfLiteOk) return false;
    if (resolver.AddAveragePool2D() != kTfLiteOk) return false;
    if (resolver.AddMaxPool2D() != kTfLiteOk) return false;
    if (resolver.AddPad() != kTfLiteOk) return false;
    if (resolver.AddPack() != kTfLiteOk) return false;
    if (resolver.AddSplitV() != kTfLiteOk) return false;
    return true;
}

void resetNeuralInternalOnWorker() {
    memset(g_prob_window, 0, sizeof(g_prob_window));
    g_prob_index = 0;
    g_stride_step = 0;
    g_warmup_remaining = static_cast<int32_t>(WAKE_SLIDING_WINDOW_SIZE * 3U);
    if (g_frontend_ready) {
        FrontendReset(&g_frontend_state);
    }
    if (g_resource_vars != nullptr) {
        g_resource_vars->ResetAll();
    }
}

void runSingleFeatureSlice(const int8_t features[WAKE_FEATURE_SIZE]) {
    if (g_interpreter == nullptr) {
        return;
    }

    TfLiteTensor* input = g_interpreter->input(0);
    const uint8_t stride = static_cast<uint8_t>(input->dims->data[1]);
    g_stride_step = static_cast<uint8_t>(g_stride_step % stride);

    int8_t* dst = tflite::GetTensorData<int8_t>(input) + (WAKE_FEATURE_SIZE * g_stride_step);
    memcpy(dst, features, WAKE_FEATURE_SIZE);
    ++g_stride_step;

    if (g_stride_step < stride) {
        return;
    }

    if (g_interpreter->Invoke() != kTfLiteOk) {
        DOLL_LOG("wake", "WARN: TFLite Micro Invoke() failed");
        return;
    }

    const TfLiteTensor* output = g_interpreter->output(0);
    const uint8_t prob_u8 = output->data.uint8[0];
    g_stat_runs.fetch_add(1);
    if (prob_u8 > g_stat_max_prob.load()) {
        g_stat_max_prob.store(prob_u8);
    }

    g_prob_window[g_prob_index] = prob_u8;
    g_prob_index = (g_prob_index + 1U) % WAKE_SLIDING_WINDOW_SIZE;

    const uint8_t cutoff_u8 = static_cast<uint8_t>(WAKE_PROB_THRESHOLD * 255.0f);
    if (g_warmup_remaining > 0) {
        if (prob_u8 < cutoff_u8) {
            --g_warmup_remaining;
        }
        return;
    }

    uint32_t sum = 0;
    for (size_t i = 0; i < WAKE_SLIDING_WINDOW_SIZE; ++i) {
        sum += g_prob_window[i];
    }

    const uint32_t now_ms = millis();
    if (sum > (static_cast<uint32_t>(cutoff_u8) * WAKE_SLIDING_WINDOW_SIZE)) {
        if (static_cast<int32_t>(now_ms - g_cooldown_until_ms) >= 0) {
            const float avg_prob = static_cast<float>(sum) / (255.0f * static_cast<float>(WAKE_SLIDING_WINDOW_SIZE));
            g_last_detected_prob_x1000.store(static_cast<uint32_t>(avg_prob * 1000.0f));
            g_wake_detected_flag.store(true);
            g_cooldown_until_ms = now_ms + WAKE_COOLDOWN_MS;
            memset(g_prob_window, 0, sizeof(g_prob_window));
            g_warmup_remaining = static_cast<int32_t>(WAKE_SLIDING_WINDOW_SIZE * 2U);
            DOLL_LOG("wake", "NEURAL WAKE '%s' detected! (prob=%.3f)", WAKE_WORD_PHRASE, avg_prob);
        }
    } else if (sum > (static_cast<uint32_t>(255U / 2U) * WAKE_SLIDING_WINDOW_SIZE) &&
               static_cast<int32_t>(now_ms - g_near_miss_log_ms) >= 0) {
        // Close but not enough: logged (at most twice a second) so a wake-word test can be tuned from the serial log.
        g_near_miss_log_ms = now_ms + 500U;
        DOLL_LOG("wake", "near miss (avg prob=%.3f, needs %.2f)",
                 static_cast<float>(sum) / (255.0f * static_cast<float>(WAKE_SLIDING_WINDOW_SIZE)), WAKE_PROB_THRESHOLD);
    }
}

void wakeWorkerTask(void* /*arg*/) {
    PcmQueueFrame frame;
    int8_t quantized_features[WAKE_FEATURE_SIZE];

    while (true) {
        if (!g_neural_active.load()) {
            vTaskDelay(pdMS_TO_TICKS(20));
            continue;
        }

        if (xQueueReceive(g_pcm_queue, &frame, pdMS_TO_TICKS(40)) != pdTRUE) {
            continue;
        }

        // count == 0 is a FIFO-ordered reset sentinel enqueued by wakeResetNeural()
        if (frame.count == 0) {
            resetNeuralInternalOnWorker();
            continue;
        }

        if (!g_neural_active.load()) {
            continue;
        }

        size_t offset = 0;
        while (offset < frame.count) {
            size_t num_samples_read = 0;
            const FrontendOutput out = FrontendProcessSamples(
                &g_frontend_state,
                frame.samples + offset,
                frame.count - offset,
                &num_samples_read);

            if (num_samples_read == 0) {
                break;
            }
            offset += num_samples_read;

            if (out.size == WAKE_FEATURE_SIZE) {
                // Exact microWakeWord v2 INT8 feature scaling: (feat * 256) / 666 - 128
                constexpr int32_t kValueScale = 256;
                constexpr int32_t kValueDiv = 666;
                for (size_t i = 0; i < WAKE_FEATURE_SIZE; ++i) {
                    int32_t v = ((static_cast<int32_t>(out.values[i]) * kValueScale) + (kValueDiv / 2)) / kValueDiv;
                    v += INT8_MIN;
                    if (v < INT8_MIN) v = INT8_MIN;
                    if (v > INT8_MAX) v = INT8_MAX;
                    quantized_features[i] = static_cast<int8_t>(v);
                }
                runSingleFeatureSlice(quantized_features);
            }
        }
    }
}

}  // namespace

bool wakeInit() {
#if ENABLE_BOOT_BUTTON_SHORTCUT
    pinMode(PIN_WAKE_BUTTON, INPUT_PULLUP);
    const bool initial = (digitalRead(PIN_WAKE_BUTTON) == LOW);
    g_stable_pressed = initial;
    g_last_raw_pressed = initial;
    g_last_btn_change_ms = millis();
#endif

    // 1. Initialize official microWakeWord v2 40-channel Mel frontend
    FrontendFillConfigWithDefaults(&g_frontend_cfg);
    g_frontend_cfg.window.size_ms = WAKE_FEATURE_DURATION_MS;
    g_frontend_cfg.window.step_size_ms = WAKE_FEATURE_STEP_MS;
    g_frontend_cfg.filterbank.num_channels = WAKE_FEATURE_SIZE;
    g_frontend_cfg.filterbank.lower_band_limit = kFilterbankLowerHz;
    g_frontend_cfg.filterbank.upper_band_limit = kFilterbankUpperHz;
    g_frontend_cfg.noise_reduction.smoothing_bits = kNoiseReductionSmoothingBits;
    g_frontend_cfg.noise_reduction.even_smoothing = kNoiseReductionEvenSmoothing;
    g_frontend_cfg.noise_reduction.odd_smoothing = kNoiseReductionOddSmoothing;
    g_frontend_cfg.noise_reduction.min_signal_remaining = kNoiseReductionMinSignal;
    g_frontend_cfg.pcan_gain_control.enable_pcan = kPcanEnable;
    g_frontend_cfg.pcan_gain_control.strength = kPcanStrength;
    g_frontend_cfg.pcan_gain_control.offset = kPcanOffset;
    g_frontend_cfg.pcan_gain_control.gain_bits = kPcanGainBits;
    g_frontend_cfg.log_scale.enable_log = kLogScaleEnable;
    g_frontend_cfg.log_scale.scale_shift = kLogScaleShift;

    if (!FrontendPopulateState(&g_frontend_cfg, &g_frontend_state, AUDIO_SAMPLE_RATE_HZ)) {
        DOLL_LOG("wake", "FATAL: Failed to initialize microfrontend");
        return false;
    }
    g_frontend_ready = true;

    // 2. Load embedded INT8 microWakeWord v2 model ("Hey Jarvis") into TFLite Micro
    const tflite::Model* model = tflite::GetModel(g_hey_jarvis_model_data);
    if (model == nullptr || model->version() != TFLITE_SCHEMA_VERSION) {
        DOLL_LOG("wake", "FATAL: Unsupported TFLite schema version");
        return false;
    }

    if (!registerStreamingOps(g_op_resolver)) {
        DOLL_LOG("wake", "FATAL: Failed to register TFLite Micro streaming ops");
        return false;
    }

    g_var_arena = static_cast<uint8_t*>(allocPsramAligned16(WAKE_VAR_ARENA_BYTES));
    g_tensor_arena = static_cast<uint8_t*>(allocPsramAligned16(WAKE_TENSOR_ARENA_BYTES));
    if (g_var_arena == nullptr || g_tensor_arena == nullptr) {
        DOLL_LOG("wake", "FATAL: Failed to allocate PSRAM arenas (%u + %u B)",
                 WAKE_TENSOR_ARENA_BYTES, WAKE_VAR_ARENA_BYTES);
        return false;
    }

    g_var_allocator = tflite::MicroAllocator::Create(g_var_arena, WAKE_VAR_ARENA_BYTES);
    g_resource_vars = tflite::MicroResourceVariables::Create(g_var_allocator, 20);
    if (g_var_allocator == nullptr || g_resource_vars == nullptr) {
        DOLL_LOG("wake", "FATAL: Failed to create MicroResourceVariables");
        return false;
    }

    static tflite::MicroInterpreter static_interpreter(
        model,
        g_op_resolver,
        g_tensor_arena,
        WAKE_TENSOR_ARENA_BYTES,
        g_resource_vars);
    g_interpreter = &static_interpreter;

    if (g_interpreter->AllocateTensors() != kTfLiteOk) {
        DOLL_LOG("wake", "FATAL: TFLite Micro AllocateTensors() failed");
        return false;
    }
    g_arena_used_bytes = g_interpreter->arena_used_bytes();

    // 3. Create lock-free PCM frame queue & dedicated Core-0 FreeRTOS worker task
    // In PSRAM: 96 frames (~62 KB) is too much for internal RAM next to Wi-Fi.
    g_pcm_queue = xQueueCreateWithCaps(WAKE_PCM_QUEUE_FRAMES, sizeof(PcmQueueFrame), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (g_pcm_queue == nullptr) {
        g_pcm_queue = xQueueCreate(WAKE_PCM_QUEUE_FRAMES / 3U, sizeof(PcmQueueFrame));
    }
    if (g_pcm_queue == nullptr) {
        DOLL_LOG("wake", "FATAL: Failed to create Core-0 wake PCM queue");
        return false;
    }

    const BaseType_t created = xTaskCreatePinnedToCore(
        wakeWorkerTask,
        "wake_kws",
        WAKE_TASK_STACK_BYTES,
        nullptr,
        WAKE_TASK_PRIORITY,
        &g_worker_task,
        WAKE_TASK_CORE);
    if (created != pdPASS) {
        DOLL_LOG("wake", "FATAL: Failed to create Core-0 neural wake task");
        return false;
    }

    wakeResetSniff();
    wakeVadReset();

    DOLL_LOG("wake", "Neural wake word '%s' ready on Core %d (model=%u B, arena_used=%u/%u B, cutoff=%.2f)",
             WAKE_WORD_PHRASE,
             WAKE_TASK_CORE,
             static_cast<unsigned int>(kHeyJarvisModelDataLen),
             static_cast<unsigned int>(g_arena_used_bytes),
             WAKE_TENSOR_ARENA_BYTES,
             WAKE_PROB_THRESHOLD);
    return true;
}

void wakeSetNeuralActive(bool active) {
    g_neural_active.store(active);
}

void wakeResetNeural() {
    g_wake_detected_flag.store(false);
    if (g_pcm_queue != nullptr) {
        xQueueReset(g_pcm_queue);
        PcmQueueFrame reset_sentinel = {};
        reset_sentinel.count = 0;
        xQueueSend(g_pcm_queue, &reset_sentinel, 0);
    }
}

bool wakeFeedPcmFrame(const int16_t* pcm16, size_t sample_count) {
    if (g_pcm_queue == nullptr || pcm16 == nullptr || sample_count == 0 || !g_neural_active.load()) {
        return false;
    }
    PcmQueueFrame frame;
    frame.count = static_cast<uint16_t>(min<size_t>(sample_count, AUDIO_FRAME_SAMPLES));
    memcpy(frame.samples, pcm16, frame.count * sizeof(int16_t));
    return xQueueSend(g_pcm_queue, &frame, 0) == pdTRUE;
}

bool wakePollNeuralDetection(float* out_confidence) {
    if (!g_wake_detected_flag.exchange(false)) {
        return false;
    }
    if (out_confidence != nullptr) {
        *out_confidence = static_cast<float>(g_last_detected_prob_x1000.load()) / 1000.0f;
    }
    return true;
}

void wakeTakeStats(uint32_t* runs, float* max_prob) {
    if (runs != nullptr) *runs = g_stat_runs.exchange(0);
    const uint32_t best = g_stat_max_prob.exchange(0);
    if (max_prob != nullptr) *max_prob = static_cast<float>(best) / 255.0f;
}

void wakeResetSniff() {
    g_sniff_hits = 0;
}

bool wakeFeedSniffFrame(float frame_rms) {
    const float thresh = max(SNIFF_WAKE_MIN_RMS, g_noise_floor_rms * SNIFF_WAKE_SNR_RATIO);
    if (frame_rms >= thresh) {
        ++g_sniff_hits;
        if (g_sniff_hits >= SNIFF_CONSECUTIVE_FRAMES) {
            g_sniff_hits = 0;
            return true;
        }
    } else {
        g_sniff_hits = 0;
        g_noise_floor_rms = (0.96f * g_noise_floor_rms) + (0.04f * frame_rms);
        if (g_noise_floor_rms < 40.0f) g_noise_floor_rms = 40.0f;
        if (g_noise_floor_rms > 500.0f) g_noise_floor_rms = 500.0f;
    }
    return false;
}

void wakeVadReset() {
    g_vad_speech_started = false;
    g_vad_elapsed_ms = 0;
    g_vad_silence_ms = 0;
    g_vad_hangover_ms = 0;
    g_vad_onset_ms = 0;
    g_vad_speech_ms = 0;
}

VadStatus wakeVadUpdate(float frame_rms, uint32_t frame_ms) {
    g_vad_elapsed_ms += frame_ms;

    const float speech_thresh = max(VAD_MIN_SPEECH_RMS, g_noise_floor_rms * VAD_SPEECH_SNR_RATIO);
    const bool voiced = (frame_rms >= speech_thresh);

    if (!g_vad_speech_started) {
        // A click or a tap is one loud frame; a word is several. Count voiced time, let quiet frames
        // take it back, and only call it speech once enough has built up.
        if (voiced) {
            g_vad_onset_ms += frame_ms;
        } else {
            g_vad_onset_ms = (g_vad_onset_ms > frame_ms) ? (g_vad_onset_ms - frame_ms) : 0;
        }
        if (g_vad_onset_ms >= VAD_MIN_SPEECH_ONSET_MS) {
            g_vad_speech_started = true;
            g_vad_speech_ms = g_vad_onset_ms;
            g_vad_silence_ms = 0;
            g_vad_hangover_ms = VAD_HANGOVER_MS;
            return VadStatus::SPEAKING;
        }
        if (voiced) {
            return VadStatus::WAITING_FOR_SPEECH;  // maybe the start of a word: do not adapt the floor to it
        }
        // Adapt ambient floor gently while waiting for child to start talking
        g_noise_floor_rms = (0.95f * g_noise_floor_rms) + (0.05f * frame_rms);
        if (g_noise_floor_rms < 40.0f) g_noise_floor_rms = 40.0f;
        if (g_noise_floor_rms > 500.0f) g_noise_floor_rms = 500.0f;

        if (g_vad_elapsed_ms >= POST_WAKE_SPEECH_START_MS) {
            return VadStatus::NO_SPEECH_TIMEOUT;
        }
        return VadStatus::WAITING_FOR_SPEECH;
    }

    // Speech has already begun
    g_vad_speech_ms += frame_ms;
    if (g_vad_speech_ms >= VAD_MAX_UTTERANCE_MS) {
        return VadStatus::END_OF_SPEECH;
    }

    if (voiced) {
        g_vad_silence_ms = 0;
        g_vad_hangover_ms = VAD_HANGOVER_MS;
        return VadStatus::SPEAKING;
    }

    if (g_vad_hangover_ms > 0) {
        g_vad_hangover_ms = (g_vad_hangover_ms > frame_ms) ? (g_vad_hangover_ms - frame_ms) : 0;
        return VadStatus::SPEAKING;
    }

    g_vad_silence_ms += frame_ms;
    if (g_vad_silence_ms >= VAD_END_SILENCE_MS) {
        return VadStatus::END_OF_SPEECH;
    }
    return VadStatus::SPEAKING;
}

WakeEvent wakePollButton() {
#if !ENABLE_BOOT_BUTTON_SHORTCUT
    return WakeEvent::NONE;
#else
    const bool raw_pressed = (digitalRead(PIN_WAKE_BUTTON) == LOW);
    const uint32_t now = millis();

    if (raw_pressed != g_last_raw_pressed) {
        g_last_raw_pressed = raw_pressed;
        g_last_btn_change_ms = now;
    }

    if ((now - g_last_btn_change_ms) >= WAKE_BUTTON_DEBOUNCE_MS && raw_pressed != g_stable_pressed) {
        g_stable_pressed = raw_pressed;
        return g_stable_pressed ? WakeEvent::BUTTON_PRESSED : WakeEvent::BUTTON_RELEASED;
    }
    return WakeEvent::NONE;
#endif
}

bool wakeIsButtonHeld() {
#if !ENABLE_BOOT_BUTTON_SHORTCUT
    return false;
#else
    return g_stable_pressed;
#endif
}

size_t wakeGetArenaUsedBytes() {
    return g_arena_used_bytes;
}

float wakeGetNoiseFloorRms() {
    return g_noise_floor_rms;
}
