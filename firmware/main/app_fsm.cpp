#include "app_fsm.h"

#include <Arduino.h>
#include <cstdio>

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

bool g_send_start_on_connect = true;  // True on boot/wake; false on mid-lesson reconnect (Rule #5)
bool g_reply_end_received = false;
bool g_server_idle_pending = false;
bool g_ptt_started_turn = false;

uint32_t g_state_entered_ms = 0;
uint32_t g_last_activity_ms = 0;
uint32_t g_last_battery_report_ms = 0;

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

void beginNewLessonTurn(bool via_ptt_button) {
    g_uplink_ring.reset();
    audioOutStopAndSilence();
    audioInFlushDma();
    g_reply_end_received = false;
    g_server_idle_pending = false;
    g_ptt_started_turn = via_ptt_button;
    g_last_activity_ms = millis();

    if (netSendText(protocolFormatStart())) {
        DOLL_LOG("fsm", "Sent {\"type\":\"start\"}");
        transitionTo(DollState::WAIT_GREETING);
    }
}

void beginStreamingMic(bool via_ptt_button) {
    g_uplink_ring.reset();
    audioInFlushDma();
    g_ptt_started_turn = via_ptt_button;
    g_last_activity_ms = millis();
    transitionTo(DollState::STREAMING);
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
        // Fresh boot or wakeup from sleep: wait for user wake OR start immediately?
        // Enter KWS_LISTEN so child can press button or speak to start a lesson;
        // if woken directly from sleep via GPIO 0 press, start the lesson immediately!
        g_send_start_on_connect = false;
        beginNewLessonTurn(false);
    } else {
        // Reconnect after Wi-Fi blip: continue in-progress lesson without sending "start" (Rule #5)
        beginStreamingMic(false);
    }
}

void onWsDisconnected(uint16_t close_code) {
    audioOutStopAndSilence();
    g_uplink_ring.reset();
    g_reply_end_received = false;

    if (g_state == DollState::SLEEPING) {
        return;
    }

    if (close_code == WS_CLOSE_REPLACED_BY_NEWER || close_code == WS_CLOSE_WRONG_TOKEN) {
        transitionTo(DollState::PARKED_REPLACED);
    } else {
        // Mid-lesson network drop: do NOT send "start" on reconnect (Rule #5)
        g_send_start_on_connect = false;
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
            transitionTo(DollState::THINKING);
            break;

        case ServerEventType::REPLY_START:
            // Rule #1: stop streaming mic and open playback pipeline
            g_uplink_ring.reset();
            g_ptt_started_turn = false;
            g_reply_end_received = false;
            audioOutBeginReply(ev.sample_rate_hz);
            transitionTo(DollState::SPEAKING);
            break;

        case ServerEventType::REPLY_END:
            g_reply_end_received = true;
            break;

        case ServerEventType::IDLE:
            g_server_idle_pending = true;
            if (g_state != DollState::SPEAKING) {
                transitionTo(DollState::SLEEPING);
            }
            break;

        case ServerEventType::ERROR:
            // Rule #8: never rely on error text; show generic failure, finish reply, keep connection
            audioOutStopAndSilence();
            g_reply_end_received = true;
            g_error_blink_active = true;
            g_error_blink_until_ms = millis() + kErrorBlinkDurationMs;
            powerSetLed(LedStatus::ERROR_BLINK);
            transitionTo(DollState::KWS_LISTEN);
            break;

        default:
            break;
    }
}

void onWsBinary(const uint8_t* data, size_t len) {
    g_last_activity_ms = millis();
    if (g_state != DollState::SPEAKING) {
        // Defensive fallback if binary audio ever arrives before reply_start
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
    wakeInit();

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

    NetCallbacks cbs;
    cbs.on_ws_connected = onWsConnected;
    cbs.on_ws_disconnected = onWsDisconnected;
    cbs.on_ws_text = onWsText;
    cbs.on_ws_binary = onWsBinary;
    netInit(cbs);

    g_send_start_on_connect = true;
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

        case DollState::PARKED_REPLACED:
            // Rule #6: Stay parked after code 4000 until user explicitly presses button
            if (btn_ev == WakeEvent::BUTTON_PRESSED) {
                DOLL_LOG("fsm", "Manual button wake from PARKED_REPLACED -> reconnecting");
                g_send_start_on_connect = true;
                netRequestReconnectNow();
                transitionTo(DollState::CONNECTING);
            } else {
                delay(10);
            }
            break;

        case DollState::KWS_LISTEN: {
            if (btn_ev == WakeEvent::BUTTON_PRESSED) {
                DOLL_LOG("fsm", "Hardware button wake in KWS_LISTEN");
                beginNewLessonTurn(true);
                break;
            }

            // Read 20 ms mic frame locally for offline acoustic wake (not sent to server yet)
            const size_t got = audioInReadSamples(g_mic_frame, AUDIO_FRAME_SAMPLES, 25);
            if (got > 0) {
                const float rms = audioInComputeRms(g_mic_frame, got);
                const float zcr = audioInComputeZcr(g_mic_frame, got);
                if (wakeFeedAudioFeatures(rms, zcr) == WakeEvent::ACOUSTIC_WAKE) {
                    beginNewLessonTurn(false);
                    break;
                }
            }

            if ((millis() - g_last_activity_ms) >= IDLE_SLEEP_TIMEOUT_MS) {
                DOLL_LOG("fsm", "Idle timeout (%lu ms) reached -> sleeping", IDLE_SLEEP_TIMEOUT_MS);
                transitionTo(DollState::SLEEPING);
            }
            break;
        }

        case DollState::WAIT_GREETING:
            // Tutor mode answers `start` immediately with `reply_start` -> SPEAKING.
            // Free-chat mode sends nothing -> fall through to STREAMING after brief window.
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

            // Capture 20 ms (640 B) chunk from INMP441 and push into 256 KB OPI PSRAM ring buffer
            const size_t got = audioInReadSamples(g_mic_frame, AUDIO_FRAME_SAMPLES, 25);
            if (got > 0) {
                g_uplink_ring.push(
                    reinterpret_cast<const uint8_t*>(g_mic_frame),
                    got * sizeof(int16_t));
            }

            // Stream buffered 640-byte chunks over WebSocket binary frames
            while (g_uplink_ring.size() >= AUDIO_FRAME_BYTES) {
                const size_t popped = g_uplink_ring.pop(g_ws_tx_chunk, AUDIO_FRAME_BYTES);
                if (popped > 0) {
                    if (!netSendBinary(g_ws_tx_chunk, popped)) {
                        break;
                    }
                    g_last_activity_ms = millis();
                }
            }

            // If user triggered with PTT button and released, send {"type":"end"} immediately
            if (g_ptt_started_turn && btn_ev == WakeEvent::BUTTON_RELEASED) {
                // Flush any remaining partial aligned frame before "end"
                const size_t rem = g_uplink_ring.size() & ~static_cast<size_t>(1U);
                if (rem > 0) {
                    const size_t popped = g_uplink_ring.pop(g_ws_tx_chunk, min(rem, sizeof(g_ws_tx_chunk)));
                    if (popped > 0) {
                        netSendBinary(g_ws_tx_chunk, popped);
                    }
                }
                g_ptt_started_turn = false;
                netSendText(protocolFormatEnd());
                DOLL_LOG("fsm", "PTT released -> sent {\"type\":\"end\"}");
            }
            break;
        }

        case DollState::THINKING:
            // Rule #1: never stream microphone while server is preparing reply
            if (btn_ev == WakeEvent::BUTTON_PRESSED) {
                beginNewLessonTurn(true);
            } else {
                delay(5);
            }
            break;

        case DollState::SPEAKING:
            // Barge-in override: pressing button cancels playback and starts fresh
            if (btn_ev == WakeEvent::BUTTON_PRESSED) {
                DOLL_LOG("fsm", "Button barge-in during SPEAKING");
                audioOutStopAndSilence();
                beginNewLessonTurn(true);
                break;
            }

            // Drain 512 KB OPI PSRAM ring buffer smoothly into I2S_NUM_0 (GPIO 6 PDM / DAC)
            if (audioOutHasBufferedAudio()) {
                audioOutServicePlayback();
            } else if (g_reply_end_received) {
                audioOutSilence();
                audioInFlushDma();
                g_reply_end_received = false;

                if (g_server_idle_pending) {
                    g_server_idle_pending = false;
                    transitionTo(DollState::SLEEPING);
                } else {
                    // Resume listening automatically for the child's next answer (Rule #1)
                    beginStreamingMic(false);
                }
            } else {
                delay(2);
            }
            break;

        case DollState::SLEEPING:
            audioOutStopAndSilence();
            g_uplink_ring.reset();
            netDisconnectForSleep();

            // Blocks in ESP32-S3 Light Sleep until GPIO 0 active-LOW wakeup
            powerEnterLightSleep();

            // On wakeup: reconnect Wi-Fi + server and send {"type":"start"} for a new lesson (Rule #5)
            wakeResetAcoustic();
            g_send_start_on_connect = true;
            g_last_activity_ms = millis();
            netRequestReconnectNow();
            transitionTo(DollState::CONNECTING);
            break;
    }
}

DollState appFsmGetState() {
    return g_state;
}
