#include "app_fsm.h"

#include <Arduino.h>
#include <cstdio>
#include <cstring>

#include "audio_in.h"
#include "audio_out.h"
#include "config.h"
#include "net.h"
#include "power.h"
#include "protocol.h"
#include "psram_ring_buffer.h"
#include "wake.h"

namespace {

DollState g_state = DollState::CONNECTING;
PsramRingBuffer g_uplink_ring;
int16_t g_mic_frame[AUDIO_FRAME_SAMPLES];
uint8_t g_ws_tx_chunk[AUDIO_FRAME_BYTES];

// 1 s pre-roll circular buffer for Two-Stage Acoustic Sniff Sleep (Stage 1 -> Stage 2), in PSRAM (32 KB)
using PrerollFrame = int16_t[AUDIO_FRAME_SAMPLES];
PrerollFrame* g_preroll_frames = nullptr;
size_t g_preroll_write_idx = 0;
size_t g_preroll_count = 0;
bool g_sniff_stage2_verifying = false;
uint32_t g_sniff_verify_until_ms = 0;

bool g_send_start_on_connect = false;  // True when woken by "Hey Jarvis" from sleep/parked
bool g_enter_kws_on_connect = true;    // True on initial cold boot -> listen for "Hey Jarvis"
bool g_reply_end_received = false;
bool g_server_idle_pending = false;
bool g_return_to_kws_after_reply = false;
bool g_ptt_started_turn = false;
bool g_vad_end_sent = false;

uint32_t g_state_entered_ms = 0;
uint32_t g_last_activity_ms = 0;
uint32_t g_last_battery_report_ms = 0;

// Step-by-step live trace counters for current uplink utterance
uint32_t g_uplink_frames_sent = 0;
uint32_t g_uplink_bytes_sent = 0;
float g_uplink_peak_rms = 0.0f;

constexpr uint32_t kGreetingWaitWindowMs = 600UL;
constexpr uint32_t kErrorBlinkDurationMs = 1500UL;
bool g_error_blink_active = false;
uint32_t g_error_blink_until_ms = 0;

const char* dollStateName(DollState s) {
    switch (s) {
        case DollState::CONNECTING:      return "CONNECTING";
        case DollState::KWS_LISTEN:      return "KWS_LISTEN";
        case DollState::WAIT_GREETING:   return "WAIT_GREETING";
        case DollState::STREAMING:       return "STREAMING";
        case DollState::THINKING:        return "THINKING";
        case DollState::SPEAKING:        return "SPEAKING";
        case DollState::PARKED_REPLACED: return "PARKED_REPLACED";
        case DollState::SLEEPING:        return "SLEEPING";
        default:                         return "UNKNOWN";
    }
}

void applyStateLed(DollState s) {
    switch (s) {
        case DollState::CONNECTING:      powerSetLed(LedStatus::CONNECTING); break;
        case DollState::KWS_LISTEN:      powerSetLed(LedStatus::KWS_LISTEN); break;
        case DollState::WAIT_GREETING:   powerSetLed(LedStatus::THINKING); break;
        case DollState::STREAMING:       powerSetLed(LedStatus::STREAMING); break;
        case DollState::THINKING:        powerSetLed(LedStatus::THINKING); break;
        case DollState::SPEAKING:        powerSetLed(LedStatus::SPEAKING); break;
        case DollState::PARKED_REPLACED: powerSetLed(LedStatus::PARKED_AMBER); break;
        case DollState::SLEEPING:        powerSetLed(LedStatus::OFF); break;
    }
}

void transitionTo(DollState next) {
    if (g_state != next) {
        DOLL_LOG("fsm", "%s -> %s", dollStateName(g_state), dollStateName(next));
        g_state = next;
        g_state_entered_ms = millis();
    }
    if (!g_error_blink_active) {
        applyStateLed(g_state);
    }
}

void pushPrerollFrame(const int16_t* frame) {
    if (g_preroll_frames == nullptr) {
        g_preroll_frames = static_cast<PrerollFrame*>(
            heap_caps_malloc(sizeof(PrerollFrame) * SNIFF_PREROLL_FRAMES, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
        if (g_preroll_frames == nullptr) {
            g_preroll_frames = static_cast<PrerollFrame*>(
                heap_caps_malloc(sizeof(PrerollFrame) * SNIFF_PREROLL_FRAMES, MALLOC_CAP_8BIT));
        }
        if (g_preroll_frames == nullptr) {
            return;  // no pre-roll: the wake word still works, just less well
        }
    }
    memcpy(g_preroll_frames[g_preroll_write_idx], frame, AUDIO_FRAME_BYTES);
    g_preroll_write_idx = (g_preroll_write_idx + 1U) % SNIFF_PREROLL_FRAMES;
    if (g_preroll_count < SNIFF_PREROLL_FRAMES) {
        ++g_preroll_count;
    }
}

void flushPrerollIntoNeuralWake() {
    if (g_preroll_count == 0 || g_preroll_frames == nullptr) {
        return;
    }
    DOLL_LOG("fsm", "Feeding %u ms of pre-roll to the wake-word model",
             static_cast<unsigned int>(g_preroll_count * AUDIO_FRAME_MS));
    const size_t start_idx =
        (g_preroll_write_idx + SNIFF_PREROLL_FRAMES - g_preroll_count) % SNIFF_PREROLL_FRAMES;
    for (size_t i = 0; i < g_preroll_count; ++i) {
        const size_t idx = (start_idx + i) % SNIFF_PREROLL_FRAMES;
        wakeFeedPcmFrame(g_preroll_frames[idx], AUDIO_FRAME_SAMPLES);
    }
    g_preroll_count = 0;
    g_preroll_write_idx = 0;
}

void sendBatteryStatusNow() {
    const BatteryTelemetry batt = powerReadBattery();
    char msg[64];
    if (protocolFormatStatus(batt.percent, msg, sizeof(msg)) > 0) {
        if (netSendText(msg)) {
            g_last_battery_report_ms = millis();
            DOLL_LOG("fsm", "Sent battery status: %d%% (vbat=%.0f mV, usb=%s)",
                     batt.percent, batt.battery_mv, batt.usb_powered ? "yes" : "no");
        }
    }
}

void sendPlaybackDebugReport() {
    const BatteryTelemetry batt = powerReadBattery();
    const AudioOutReplyStats st = audioOutGetReplyStats();
    DOLL_LOG("spk",
             "Playback done: rx=%lu B (%lu frames, peak=%ld) | played=%lu B in %lu ms | drops=%lu | i2s_err=%lu (last=%ld) | sr=%lu Hz | pin=GPIO%d | gain=%.2f",
             static_cast<unsigned long>(st.rx_bytes),
             static_cast<unsigned long>(st.rx_frames),
             static_cast<long>(st.rx_peak),
             static_cast<unsigned long>(st.played_bytes),
             static_cast<unsigned long>(st.play_ms),
             static_cast<unsigned long>(st.ring_drops),
             static_cast<unsigned long>(st.i2s_errors),
             static_cast<long>(st.last_i2s_err),
             static_cast<unsigned long>(st.sample_rate_hz),
             PIN_SPEAKER_PDM_OUT,
             static_cast<double>(audioOutGetGain()));

    char msg[320];
    const int n = snprintf(
        msg,
        sizeof(msg),
        "{\"type\":\"status\",\"battery\":%d,\"debug\":{"
        "\"rx_bytes\":%lu,\"rx_frames\":%lu,\"rx_peak\":%ld,"
        "\"ring_drops\":%lu,\"played_bytes\":%lu,\"i2s_errors\":%lu,"
        "\"last_i2s_err\":%ld,\"play_ms\":%lu,\"sample_rate\":%lu,"
        "\"gpio_dout\":%d,\"gain\":%.2f,\"state\":\"%s\"}}",
        batt.percent,
        static_cast<unsigned long>(st.rx_bytes),
        static_cast<unsigned long>(st.rx_frames),
        static_cast<long>(st.rx_peak),
        static_cast<unsigned long>(st.ring_drops),
        static_cast<unsigned long>(st.played_bytes),
        static_cast<unsigned long>(st.i2s_errors),
        static_cast<long>(st.last_i2s_err),
        static_cast<unsigned long>(st.play_ms),
        static_cast<unsigned long>(st.sample_rate_hz),
        PIN_SPEAKER_PDM_OUT,
        static_cast<double>(audioOutGetGain()),
        dollStateName(g_state));
    if (n > 0 && static_cast<size_t>(n) < sizeof(msg)) {
        (void)netSendText(msg);
    }
}

void enterKwsListen() {
    audioOutStopAndSilence();
    g_uplink_ring.reset();
    audioInFlushDma();
    g_ptt_started_turn = false;
    g_vad_end_sent = false;
    g_last_activity_ms = millis();

    powerExitSniffSleepMode();
    wakeResetNeural();
    wakeSetNeuralActive(true);
    transitionTo(DollState::KWS_LISTEN);
}

// Every 10 s asleep: proof the doll is alive and hearing (mic frames, model runs, best wake score).
uint32_t g_sleep_frames = 0;
uint32_t g_sleep_empty_reads = 0;
uint32_t g_sleep_frames_dropped = 0;
uint32_t g_sleep_peak_rms = 0;
uint32_t g_sleep_log_ms = 0;

void logSleepHeartbeat(size_t got) {
    if (got == 0) {
        ++g_sleep_empty_reads;
    } else {
        ++g_sleep_frames;
        const uint32_t rms = static_cast<uint32_t>(audioInComputeRms(g_mic_frame, got));
        if (rms > g_sleep_peak_rms) g_sleep_peak_rms = rms;
    }
    const uint32_t now = millis();
    if (static_cast<int32_t>(now - g_sleep_log_ms) < 0) {
        return;
    }
    g_sleep_log_ms = now + 10000U;
    uint32_t runs = 0;
    float best = 0.0f;
    wakeTakeStats(&runs, &best);
    DOLL_LOG("fsm", "asleep: mic frames=%lu empty=%lu dropped=%lu loudest=%lu, model runs=%lu best=%.2f",
             static_cast<unsigned long>(g_sleep_frames), static_cast<unsigned long>(g_sleep_empty_reads),
             static_cast<unsigned long>(g_sleep_frames_dropped), static_cast<unsigned long>(g_sleep_peak_rms),
             static_cast<unsigned long>(runs), best);
    g_sleep_frames = g_sleep_empty_reads = g_sleep_frames_dropped = g_sleep_peak_rms = 0;
}

void enterSniffSleep() {
    audioOutStopAndSilence();
    g_uplink_ring.reset();
    netDisconnectForSleep();

    wakeSetNeuralActive(false);
    wakeResetSniff();
    g_preroll_write_idx = 0;
    g_preroll_count = 0;
    g_sniff_stage2_verifying = false;

#if SLEEP_KEEPS_WAKE_WORD_ON
    // Wi-Fi off, but the wake-word model keeps listening at full speed: no sniff stage that can miss "Hey".
    audioInFlushDma();
    wakeResetNeural();
    wakeSetNeuralActive(true);
    DOLL_LOG("fsm", "Sleeping: Wi-Fi off, still listening for '%s'", WAKE_WORD_PHRASE);
    transitionTo(DollState::SLEEPING);
#else
    powerEnterSniffSleepMode();
    audioInFlushDma();
    transitionTo(DollState::SLEEPING);
#endif
}

// Server said "idle" (goodbye, or nobody spoke): sleep if sleep still hears the wake word, else stay awake listening.
void enterIdleRest() {
#if SLEEP_KEEPS_WAKE_WORD_ON
    enterSniffSleep();
#else
    enterKwsListen();
#endif
}

void enterParkedReplaced() {
    audioOutStopAndSilence();
    g_uplink_ring.reset();
    // Disconnect Wi-Fi so this parked doll never reconnects until user speaks "Hey Jarvis"
    netDisconnectForSleep();

    powerExitSniffSleepMode();
    wakeResetNeural();
    wakeSetNeuralActive(true);
    audioInFlushDma();
    transitionTo(DollState::PARKED_REPLACED);
}

void beginNewLessonTurn(bool via_boot_button) {
    wakeSetNeuralActive(false);  // Pause Core-0 CNN while streaming/speaking
    g_uplink_ring.reset();
    audioOutStopAndSilence();
    audioInFlushDma();
    wakeVadReset();
    g_reply_end_received = false;
    g_server_idle_pending = false;
    g_ptt_started_turn = via_boot_button;
    g_vad_end_sent = false;
    g_last_activity_ms = millis();

    if (netSendText(protocolFormatStart())) {
        DOLL_LOG("fsm", "Sent {\"type\":\"start\"}");
        transitionTo(DollState::WAIT_GREETING);
    }
}

void beginStreamingMic(bool via_boot_button) {
    wakeSetNeuralActive(false);
    g_uplink_ring.reset();
    audioInFlushDma();
    wakeVadReset();
    g_ptt_started_turn = via_boot_button;
    g_vad_end_sent = false;
    g_uplink_frames_sent = 0;
    g_uplink_bytes_sent = 0;
    g_uplink_peak_rms = 0.0f;
    g_last_activity_ms = millis();
    transitionTo(DollState::STREAMING);
}

void flushRemainingUplinkAndSendEnd(const char* reason) {
    if (g_vad_end_sent) {
        return;
    }
    while (g_uplink_ring.size() >= AUDIO_BYTES_PER_SAMPLE) {
        const size_t even_avail = g_uplink_ring.size() & ~static_cast<size_t>(1U);
        const size_t popped = g_uplink_ring.pop(g_ws_tx_chunk, min(even_avail, sizeof(g_ws_tx_chunk)));
        if (popped == 0 || !netSendBinary(g_ws_tx_chunk, popped)) {
            break;
        }
        ++g_uplink_frames_sent;
        g_uplink_bytes_sent += static_cast<uint32_t>(popped);
    }
    g_vad_end_sent = true;
    g_ptt_started_turn = false;
    netSendText(protocolFormatEnd());
    DOLL_LOG("fsm", "%s -> sent {\"type\":\"end\"} (uplink=%lu B in %lu frames, peak_rms=%.1f)",
             reason,
             static_cast<unsigned long>(g_uplink_bytes_sent),
             static_cast<unsigned long>(g_uplink_frames_sent),
             static_cast<double>(g_uplink_peak_rms));
}

// ============================================================================
// Network Event Handlers (invoked synchronously inside netLoop())
// ============================================================================
void onWsConnected() {
    g_last_activity_ms = millis();
    g_server_idle_pending = false;
    g_reply_end_received = false;

    netSendText(protocolFormatHello());
    sendBatteryStatusNow();

    if (g_send_start_on_connect) {
        // Woken by "Hey Jarvis" from Sniff Sleep or PARKED_REPLACED -> begin new lesson (Rule #5)
        g_send_start_on_connect = false;
        g_enter_kws_on_connect = false;
        beginNewLessonTurn(false);
    } else if (g_enter_kws_on_connect) {
        // Initial cold boot -> sit quietly in KWS_LISTEN waiting for "Hey Jarvis"
        g_enter_kws_on_connect = false;
        enterKwsListen();
    } else {
        // Mid-lesson Wi-Fi reconnect -> continue active lesson without sending "start" (Rule #5)
        beginStreamingMic(false);
    }
}

void onWsDisconnected(uint16_t close_code) {
    audioOutStopAndSilence();
    g_uplink_ring.reset();
    g_reply_end_received = false;

    if (g_state == DollState::SLEEPING || g_state == DollState::PARKED_REPLACED) {
        return;
    }

    if (close_code == WS_CLOSE_REPLACED_BY_NEWER || close_code == WS_CLOSE_WRONG_TOKEN) {
        enterParkedReplaced();
    } else {
        // Mid-lesson network drop: do NOT send "start" on reconnect (Rule #5)
        g_send_start_on_connect = false;
        g_enter_kws_on_connect = (g_state == DollState::KWS_LISTEN);
        wakeSetNeuralActive(false);
        transitionTo(DollState::CONNECTING);
    }
}

void onWsText(const char* text, size_t len) {
    const ServerEvent ev = protocolParseServerEvent(text, len);
    g_last_activity_ms = millis();
    DOLL_LOG("fsm", "Server event: %s", protocolEventTypeName(ev.type));

    switch (ev.type) {
        case ServerEventType::READY:
            break;

        case ServerEventType::THINKING:
            // Rule #1: stop streaming mic immediately once server starts preparing reply
            g_uplink_ring.reset();
            g_ptt_started_turn = false;
            g_vad_end_sent = true;
            transitionTo(DollState::THINKING);
            break;

        case ServerEventType::REPLY_START:
            // Rule #1: stop streaming mic and open playback pipeline
            g_return_to_kws_after_reply = (g_state == DollState::KWS_LISTEN);
            if (g_return_to_kws_after_reply) {
                wakeSetNeuralActive(false);
            }
            g_uplink_ring.reset();
            g_ptt_started_turn = false;
            g_vad_end_sent = true;
            g_reply_end_received = false;
            audioOutBeginReply(ev.sample_rate_hz);
            transitionTo(DollState::SPEAKING);
            break;

        case ServerEventType::REPLY_END:
            g_reply_end_received = true;
            break;

        case ServerEventType::IDLE:
            // The conversation is over (the child said goodbye, or nobody spoke). Sleep after the reply:
            // sleep keeps the wake word on, so "Hey Jarvis" still works.
            g_server_idle_pending = true;
            if (g_state != DollState::SPEAKING) {
                g_server_idle_pending = false;
                enterIdleRest();
            }
            break;

        case ServerEventType::ERROR:
            // Rule #8: never rely on error text; show generic failure, keep connection
            audioOutStopAndSilence();
            g_reply_end_received = true;
            g_error_blink_active = true;
            g_error_blink_until_ms = millis() + kErrorBlinkDurationMs;
            powerSetLed(LedStatus::ERROR_BLINK);
            enterKwsListen();
            break;

        case ServerEventType::GAIN:
            audioOutSetGain(static_cast<float>(ev.gain_percent) / 100.0f);
            break;

        default:
            break;
    }
}

void onWsBinary(const uint8_t* data, size_t len) {
    g_last_activity_ms = millis();
    if (g_state != DollState::SPEAKING) {
        g_uplink_ring.reset();
        audioOutBeginReply(AUDIO_SAMPLE_RATE_HZ);
        transitionTo(DollState::SPEAKING);
    }
    audioOutEnqueuePcm(data, len);
}

void servicePeriodicBattery() {
    if (!netIsWsConnected()) {
        return;
    }
    if ((millis() - g_last_battery_report_ms) >= BATTERY_REPORT_INTERVAL_MS) {
        sendBatteryStatusNow();
    }
}

void serviceErrorBlinkTimeout() {
    if (g_error_blink_active && static_cast<int32_t>(millis() - g_error_blink_until_ms) >= 0) {
        g_error_blink_active = false;
        applyStateLed(g_state);
    }
}

}  // namespace

bool appFsmInit() {
    powerInit();

    if (!g_uplink_ring.allocate(UPLINK_RING_BUFFER_BYTES, true)) {
        DOLL_LOG("fsm", "FATAL: Failed to allocate %u-byte uplink ring buffer", UPLINK_RING_BUFFER_BYTES);
        powerSetLed(LedStatus::ERROR_BLINK);
        return false;
    }
    DOLL_LOG("fsm", "Uplink ring buffer: %u bytes (%s)",
             static_cast<unsigned int>(g_uplink_ring.capacity()),
             g_uplink_ring.usingPsram() ? "OPI PSRAM" : "Internal SRAM");

    if (!audioOutInit() || !audioInInit()) {
        DOLL_LOG("fsm", "FATAL: Audio peripheral init failed");
        powerSetLed(LedStatus::ERROR_BLINK);
        return false;
    }

    if (!wakeInit()) {
        DOLL_LOG("fsm", "FATAL: Neural wake-word initialization failed");
        powerSetLed(LedStatus::ERROR_BLINK);
        return false;
    }

    NetCallbacks cbs;
    cbs.on_ws_connected = onWsConnected;
    cbs.on_ws_disconnected = onWsDisconnected;
    cbs.on_ws_text = onWsText;
    cbs.on_ws_binary = onWsBinary;
    netInit(cbs);

    g_send_start_on_connect = false;
    g_enter_kws_on_connect = true;
    g_last_activity_ms = millis();
    transitionTo(DollState::CONNECTING);
    return true;
}

void appFsmTick() {
    netLoop();
    powerUpdateLed();
    serviceErrorBlinkTimeout();
    servicePeriodicBattery();

    const WakeEvent btn_ev = wakePollButton();

    switch (g_state) {
        case DollState::CONNECTING:
            delay(5);
            break;

        case DollState::PARKED_REPLACED: {
            // Rule #6: Stay parked with Wi-Fi OFF after code 4000; wake hands-free via "Hey Jarvis"
            const size_t got = audioInReadSamples(g_mic_frame, AUDIO_FRAME_SAMPLES, 25);
            if (got > 0) {
                wakeFeedPcmFrame(g_mic_frame, got);
            }

            float conf = 0.0f;
            if (wakePollNeuralDetection(&conf) || btn_ev == WakeEvent::BUTTON_PRESSED) {
                DOLL_LOG("fsm", "Wake trigger in PARKED_REPLACED (conf=%.2f) -> reconnecting", conf);
                wakeSetNeuralActive(false);
                g_send_start_on_connect = true;
                g_enter_kws_on_connect = false;
                netRequestReconnectNow();
                transitionTo(DollState::CONNECTING);
            }
            break;
        }

        case DollState::KWS_LISTEN: {
            if (!netIsWsConnected()) {
                wakeSetNeuralActive(false);
                g_enter_kws_on_connect = true;
                transitionTo(DollState::CONNECTING);
                break;
            }

            if (btn_ev == WakeEvent::BUTTON_PRESSED) {
                DOLL_LOG("fsm", "Optional BOOT button shortcut in KWS_LISTEN");
                beginNewLessonTurn(true);
                break;
            }

            // Stream 20 ms mic frames exclusively to Core-0 neural "Hey Jarvis" engine (NOT to server)
            const size_t got = audioInReadSamples(g_mic_frame, AUDIO_FRAME_SAMPLES, 25);
            if (got > 0) {
                wakeFeedPcmFrame(g_mic_frame, got);
            }

            float conf = 0.0f;
            if (wakePollNeuralDetection(&conf)) {
                DOLL_LOG("fsm", "Hands-free '%s' wake in KWS_LISTEN (conf=%.2f)", WAKE_WORD_PHRASE, conf);
                beginNewLessonTurn(false);
                break;
            }

            if ((millis() - g_last_activity_ms) >= IDLE_SLEEP_TIMEOUT_MS) {
                DOLL_LOG("fsm", "Inactivity timeout (%lu ms) -> entering Acoustic Sniff Sleep",
                         IDLE_SLEEP_TIMEOUT_MS);
                enterSniffSleep();
            }
            break;
        }

        case DollState::WAIT_GREETING:
            // Tutor mode answers `start` immediately with `reply_start` -> SPEAKING.
            // Free-chat mode sends nothing -> transition to STREAMING after brief window.
            if ((millis() - g_state_entered_ms) >= kGreetingWaitWindowMs) {
                beginStreamingMic(g_ptt_started_turn);
            } else {
                delay(5);
            }
            break;

        case DollState::STREAMING: {
            if (!netIsWsConnected()) {
                transitionTo(DollState::CONNECTING);
                break;
            }

            // Capture 20 ms (640 B) frame from INMP441 and push through 256 KB OPI PSRAM ring buffer
            const size_t got = audioInReadSamples(g_mic_frame, AUDIO_FRAME_SAMPLES, 25);
            if (got > 0) {
                g_uplink_ring.push(
                    reinterpret_cast<const uint8_t*>(g_mic_frame),
                    got * sizeof(int16_t));

                // Stream 640-byte chunks over WebSocket binary frames. While the Wi-Fi is busy the audio
                // waits in the ring (8 s) instead of the doll blocking on a send.
                while (g_uplink_ring.size() >= AUDIO_FRAME_BYTES && netUplinkReady()) {
                    const size_t popped = g_uplink_ring.pop(g_ws_tx_chunk, AUDIO_FRAME_BYTES);
                    if (popped > 0) {
                        if (!netSendBinary(g_ws_tx_chunk, popped)) {
                            break;
                        }
                        ++g_uplink_frames_sent;
                        g_uplink_bytes_sent += static_cast<uint32_t>(popped);
                        g_last_activity_ms = millis();
                    }
                }

                // Hands-free post-wake Voice Activity Detector (cooperates with server endpointing)
                const float rms = audioInComputeRms(g_mic_frame, got);
                if (rms > g_uplink_peak_rms) {
                    g_uplink_peak_rms = rms;
                }
                if (!g_vad_end_sent) {
                    const VadStatus vad = wakeVadUpdate(rms, AUDIO_FRAME_MS);
                    if (vad == VadStatus::END_OF_SPEECH) {
                        flushRemainingUplinkAndSendEnd("Hands-free VAD end-of-speech");
                    } else if (vad == VadStatus::NO_SPEECH_TIMEOUT) {
                        flushRemainingUplinkAndSendEnd("Post-wake no-speech timeout (8.0 s)");
                    }
                }
            }

            // Optional bench BOOT button release forces immediate turn completion
            if (g_ptt_started_turn && btn_ev == WakeEvent::BUTTON_RELEASED) {
                flushRemainingUplinkAndSendEnd("Bench BOOT button release");
            }
            break;
        }

        case DollState::THINKING:
            // Rule #1: never stream mic while server is preparing reply
            if (btn_ev == WakeEvent::BUTTON_PRESSED) {
                beginNewLessonTurn(true);
            } else {
                delay(5);
            }
            break;

        case DollState::SPEAKING:
            if (btn_ev == WakeEvent::BUTTON_PRESSED) {
                DOLL_LOG("fsm", "Bench BOOT barge-in during SPEAKING");
                audioOutStopAndSilence();
                beginNewLessonTurn(true);
                break;
            }

            if (audioOutHasBufferedAudio()) {
                audioOutServicePlayback();
            } else if (g_reply_end_received) {
                audioOutSilence();
                audioInFlushDma();
                g_reply_end_received = false;
                sendPlaybackDebugReport();

                if (g_server_idle_pending) {
                    g_server_idle_pending = false;
                    g_return_to_kws_after_reply = false;
                    enterIdleRest();
                } else if (g_return_to_kws_after_reply) {
                    g_return_to_kws_after_reply = false;
                    enterKwsListen();
                } else {
                    // Automatically resume listening hands-free for the child's answer (Rule #1)
                    beginStreamingMic(false);
                }
            } else {
                delay(2);
            }
            break;

        case DollState::SLEEPING: {
            // Optional bench shortcut still wakes immediately
            if (btn_ev == WakeEvent::BUTTON_PRESSED) {
                DOLL_LOG("fsm", "Bench BOOT button wake from SLEEPING");
                wakeSetNeuralActive(false);
                powerExitSniffSleepMode();
                g_send_start_on_connect = true;
                g_enter_kws_on_connect = false;
                netRequestReconnectNow();
                transitionTo(DollState::CONNECTING);
                break;
            }

            // Blocking 20 ms DMA read lets FreeRTOS idle cleanly between frames
            const size_t got = audioInReadSamples(g_mic_frame, AUDIO_FRAME_SAMPLES, 25);
            logSleepHeartbeat(got);
            if (got == 0) {
                break;
            }

#if SLEEP_KEEPS_WAKE_WORD_ON
            {
                if (!wakeFeedPcmFrame(g_mic_frame, got)) {
                    ++g_sleep_frames_dropped;
                }
                float conf = 0.0f;
                if (wakePollNeuralDetection(&conf)) {
                    DOLL_LOG("fsm", "'%s' heard while sleeping (conf=%.2f) -> turning Wi-Fi ON & reconnecting",
                             WAKE_WORD_PHRASE, conf);
                    wakeSetNeuralActive(false);
                    g_send_start_on_connect = true;
                    g_enter_kws_on_connect = false;
                    netRequestReconnectNow();
                    transitionTo(DollState::CONNECTING);
                }
                break;
            }
#endif

            if (!g_sniff_stage2_verifying) {
                // Stage 1: 80 MHz, Wi-Fi OFF, Neural OFF -> ultra-light RMS acoustic sniff + pre-roll
                pushPrerollFrame(g_mic_frame);
                const float rms = audioInComputeRms(g_mic_frame, got);
                if (wakeFeedSniffFrame(rms)) {
                    DOLL_LOG("fsm", "Stage-1 acoustic sniff triggered (rms=%.1f) -> 240 MHz Stage-2 neural verify",
                             rms);
                    powerExitSniffSleepMode();
                    wakeResetNeural();
                    wakeSetNeuralActive(true);
                    flushPrerollIntoNeuralWake();
                    g_sniff_stage2_verifying = true;
                    g_sniff_verify_until_ms = millis() + SNIFF_VERIFY_WINDOW_MS;
                }
            } else {
                // Stage 2: 240 MHz, Wi-Fi still OFF -> verify "Hey Jarvis" over 3,000 ms window
                wakeFeedPcmFrame(g_mic_frame, got);

                float conf = 0.0f;
                if (wakePollNeuralDetection(&conf)) {
                    DOLL_LOG("fsm", "Stage-2 '%s' CONFIRMED (conf=%.2f) -> turning Wi-Fi ON & reconnecting",
                             WAKE_WORD_PHRASE, conf);
                    wakeSetNeuralActive(false);
                    g_sniff_stage2_verifying = false;
                    g_send_start_on_connect = true;
                    g_enter_kws_on_connect = false;
                    netRequestReconnectNow();
                    transitionTo(DollState::CONNECTING);
                } else if (static_cast<int32_t>(millis() - g_sniff_verify_until_ms) >= 0) {
                    // False sound (door slam / cough / chatter) -> drop straight back to 80 MHz Sniff Sleep!
                    DOLL_LOG("fsm", "Stage-2 verify window expired (no wake word) -> back to 80 MHz Sniff Sleep");
                    wakeSetNeuralActive(false);
                    wakeResetSniff();
                    g_sniff_stage2_verifying = false;
                    g_preroll_count = 0;
                    g_preroll_write_idx = 0;
                    powerEnterSniffSleepMode();
                }
            }
            break;
        }
    }
}

DollState appFsmGetState() {
    return g_state;
}
