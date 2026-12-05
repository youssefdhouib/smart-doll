#pragma once

#include <cstddef>
#include <cstdint>

/**
 * Wi-Fi STA + HTTP /health probe + WebSocket /ws client component.
 * Obeys docs/protocol.md Rules 4, 5, 6, and 7:
 *   - Checks GET /health before opening WebSocket
 *   - Exponential backoff reconnect (1 s -> 2 s -> 5 s) on unexpected drop
 *   - Halts auto-reconnect on close code 4000 (replaced by newer doll) or 1008 (bad token)
 *   - Answers server 20 s WebSocket pings automatically
 */

struct NetCallbacks {
    void (*on_ws_connected)() = nullptr;
    void (*on_ws_disconnected)(uint16_t close_code) = nullptr;
    void (*on_ws_text)(const char* text, size_t len) = nullptr;
    void (*on_ws_binary)(const uint8_t* data, size_t len) = nullptr;
};

void netInit(const NetCallbacks& callbacks);
void netLoop();

bool netIsWifiConnected();
bool netIsWsConnected();
bool netIsParkedByServer();

bool netSendText(const char* text);
bool netSendBinary(const uint8_t* data, size_t len);
// True when the link can take another frame now (never waits). A link that has taken nothing for
// WS_SEND_STALL_MS is closed here, so the doll reconnects instead of hanging.
bool netUplinkReady();

/** Cleanly disconnects WebSocket before entering sleep so Parent App shows doll Asleep. */
void netDisconnectForSleep();

/** Resumes Wi-Fi & WebSocket connection after wakeup or manual override from code 4000. */
void netRequestReconnectNow();
