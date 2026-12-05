#include "net.h"
#include "config.h"

#include <Arduino.h>
#include <HTTPClient.h>
#include <WiFi.h>
#include <WiFiClient.h>
#include <cstdio>
#include <cstring>
#include <cerrno>
#include <esp_random.h>
#include <lwip/sockets.h>
#include <mbedtls/base64.h>

namespace {

constexpr uint16_t kCloseNormal = 1000U;
constexpr uint16_t kCloseWrongToken = 1008U;
constexpr uint16_t kCloseReplaced = 4000U;

constexpr uint8_t kWsOpCont = 0x00;
constexpr uint8_t kWsOpText = 0x01;
constexpr uint8_t kWsOpBin = 0x02;
constexpr uint8_t kWsOpClose = 0x08;
constexpr uint8_t kWsOpPing = 0x09;
constexpr uint8_t kWsOpPong = 0x0A;

constexpr size_t kWsRxBufSize = 4096U;
constexpr size_t kWsTxBufSize = AUDIO_FRAME_BYTES + 16U;
constexpr uint32_t kWsReadTimeoutMs = 2000UL;
constexpr uint32_t kWsServerSilentDropMs = 45000UL;  // Server pings every 20 s

NetCallbacks g_cb;
WiFiClient g_tcp;

uint8_t g_ws_rx_buf[kWsRxBufSize];
uint8_t g_ws_tx_buf[kWsTxBufSize];

bool g_ws_connected = false;
bool g_parked = false;          // True after code 4000 or 1008: halt auto-reconnect
bool g_sleeping = false;        // True while intentionally disconnected for sleep
uint8_t g_last_data_opcode = kWsOpBin;

uint32_t g_wifi_start_ms = 0;
uint32_t g_next_retry_ms = 0;
uint32_t g_last_rx_ms = 0;
uint8_t g_backoff_step = 0;     // 0 -> 1 s, 1 -> 2 s, >=2 -> 5 s
uint32_t g_unwritable_since_ms = 0;  // 0 = the socket took data at the last check
char g_active_host[64] = SERVER_HOST;

uint32_t currentBackoffMs() {
    if (g_backoff_step == 0) {
        return RECONNECT_BACKOFF_MIN_MS;
    }
    if (g_backoff_step == 1) {
        return RECONNECT_BACKOFF_MID_MS;
    }
    return RECONNECT_BACKOFF_MAX_MS;
}

void scheduleReconnect() {
    const uint32_t delay_ms = currentBackoffMs();
    if (g_backoff_step < 2) {
        ++g_backoff_step;
    }
    g_next_retry_ms = millis() + delay_ms;
    DOLL_LOG("net", "Scheduling reconnect in %lu ms", static_cast<unsigned long>(delay_ms));
}

bool readExact(uint8_t* dst, size_t len, uint32_t timeout_ms) {
    size_t got = 0;
    const uint32_t deadline = millis() + timeout_ms;
    while (got < len) {
        const int avail = g_tcp.available();
        if (avail > 0) {
            const int n = g_tcp.read(dst + got, min(static_cast<size_t>(avail), len - got));
            if (n > 0) {
                got += static_cast<size_t>(n);
                continue;
            }
        }
        if (!g_tcp.connected() || static_cast<int32_t>(millis() - deadline) >= 0) {
            return false;
        }
        delay(1);
    }
    return true;
}

// A frame that could not be sent whole leaves the WebSocket stream broken: close the socket, and netLoop
// sees it next pass and reconnects (the same path as any dropped link).
bool finishSend(bool ok, uint32_t started_ms, size_t bytes) {
    const uint32_t took_ms = millis() - started_ms;
    if (!ok) {
        DOLL_LOG("net", "Send stuck for %lu ms (%u B frame) -> closing link to reconnect",
                 static_cast<unsigned long>(took_ms), static_cast<unsigned int>(bytes));
        g_tcp.stop();
    } else if (took_ms >= WS_SLOW_SEND_LOG_MS) {
        DOLL_LOG("net", "Slow Wi-Fi: a %u B frame took %lu ms", static_cast<unsigned int>(bytes),
                 static_cast<unsigned long>(took_ms));
    }
    return ok;
}

bool socketWritable(uint32_t wait_ms) {
    const int fd = g_tcp.fd();
    if (fd < 0) {
        return false;
    }
    fd_set set;
    FD_ZERO(&set);
    FD_SET(fd, &set);
    timeval tv;
    tv.tv_sec = static_cast<time_t>(wait_ms / 1000U);
    tv.tv_usec = static_cast<suseconds_t>((wait_ms % 1000U) * 1000U);
    return select(fd + 1, nullptr, &set, nullptr, &tv) > 0 && FD_ISSET(fd, &set);
}

// Sends all of buf before deadline_ms. The core's write() retries 10 x 1 s and resets on any progress, so a
// slow link froze the whole doll; here the wait is bounded. False = not all sent: the frame is cut, so the
// caller must close the link.
bool writeAllBefore(const uint8_t* buf, size_t len, uint32_t deadline_ms) {
    const int fd = g_tcp.fd();
    size_t sent = 0;
    while (sent < len && fd >= 0) {
        const int32_t left = static_cast<int32_t>(deadline_ms - millis());
        if (left <= 0) {
            break;
        }
        if (!socketWritable(min<uint32_t>(static_cast<uint32_t>(left), 50U))) {
            continue;
        }
        const int n = send(fd, buf + sent, len - sent, MSG_DONTWAIT);
        if (n > 0) {
            sent += static_cast<size_t>(n);
        } else if (n < 0 && errno != EAGAIN && errno != EWOULDBLOCK) {
            break;
        }
    }
    return sent == len;
}

bool sendWsFrame(uint8_t opcode, const uint8_t* payload, size_t len) {
    if (!g_ws_connected || !g_tcp.connected()) {
        return false;
    }
    const uint32_t started_ms = millis();
    const uint32_t deadline_ms = started_ms + WS_SEND_DEADLINE_MS;

    uint8_t header[14];
    size_t hdr_len = 0;
    header[hdr_len++] = static_cast<uint8_t>(0x80U | (opcode & 0x0FU));

    if (len < 126U) {
        header[hdr_len++] = static_cast<uint8_t>(0x80U | len);
    } else if (len <= 65535U) {
        header[hdr_len++] = static_cast<uint8_t>(0x80U | 126U);
        header[hdr_len++] = static_cast<uint8_t>((len >> 8) & 0xFFU);
        header[hdr_len++] = static_cast<uint8_t>(len & 0xFFU);
    } else {
        return false;
    }

    uint8_t mask[4];
    esp_fill_random(mask, sizeof(mask));
    memcpy(header + hdr_len, mask, sizeof(mask));
    hdr_len += sizeof(mask);

    // Fast path: combine header + masked payload into a single TCP write
    if ((hdr_len + len) <= sizeof(g_ws_tx_buf)) {
        memcpy(g_ws_tx_buf, header, hdr_len);
        for (size_t i = 0; i < len; ++i) {
            g_ws_tx_buf[hdr_len + i] = static_cast<uint8_t>(payload[i] ^ mask[i & 3U]);
        }
        return finishSend(writeAllBefore(g_ws_tx_buf, hdr_len + len, deadline_ms), started_ms, hdr_len + len);
    }

    // Fallback for larger frames: send header then masked chunks
    if (!writeAllBefore(header, hdr_len, deadline_ms)) {
        return finishSend(false, started_ms, hdr_len + len);
    }
    size_t offset = 0;
    while (offset < len) {
        const size_t chunk = min(len - offset, sizeof(g_ws_tx_buf));
        for (size_t i = 0; i < chunk; ++i) {
            g_ws_tx_buf[i] = static_cast<uint8_t>(payload[offset + i] ^ mask[(offset + i) & 3U]);
        }
        if (!writeAllBefore(g_ws_tx_buf, chunk, deadline_ms)) {
            return finishSend(false, started_ms, hdr_len + len);
        }
        offset += chunk;
    }
    return finishSend(true, started_ms, hdr_len + len);
}

void sendWsCloseFrame(uint16_t code) {
    uint8_t body[2] = {
        static_cast<uint8_t>((code >> 8) & 0xFFU),
        static_cast<uint8_t>(code & 0xFFU),
    };
    (void)sendWsFrame(kWsOpClose, body, sizeof(body));
}

void handleDisconnect(uint16_t close_code) {
    const bool was_connected = g_ws_connected;
    g_ws_connected = false;
    g_tcp.stop();

    DOLL_LOG("net", "WebSocket disconnected (was_connected=%d, close_code=%u)",
             was_connected ? 1 : 0, static_cast<unsigned int>(close_code));

    if (close_code == kCloseReplaced) {
        // Protocol Rule #6: replaced by newer doll connection -> NEVER auto-reconnect
        g_parked = true;
        DOLL_LOG("net", "Close code 4000 (replaced by newer connection) -> auto-reconnect halted");
    } else if (close_code == kCloseWrongToken) {
        g_parked = true;
        DOLL_LOG("net", "Close code 1008 (invalid DOLL_TOKEN) -> check wifi_secrets.h");
    } else if (!g_sleeping && !g_parked) {
        scheduleReconnect();
    }

    if (g_cb.on_ws_disconnected != nullptr) {
        g_cb.on_ws_disconnected(close_code);
    }
}

bool probeHealthHost(const char* host) {
    HTTPClient http;
    char url[128];
    snprintf(url, sizeof(url), "http://%s:%u/health", host, static_cast<unsigned int>(SERVER_PORT));

    http.setConnectTimeout(HEALTH_CHECK_TIMEOUT_MS);
    http.setTimeout(HEALTH_CHECK_TIMEOUT_MS);
    if (!http.begin(url)) {
        return false;
    }

    const int status = http.GET();
    http.end();

    if (status == 200) {
        DOLL_LOG("net", "GET http://%s:%u/health -> 200 OK", host, static_cast<unsigned int>(SERVER_PORT));
        return true;
    }
    DOLL_LOG("net", "GET http://%s:%u/health -> %d", host, static_cast<unsigned int>(SERVER_PORT), status);
    return false;
}

bool checkServerHealth() {
    if (probeHealthHost(SERVER_HOST)) {
        strncpy(g_active_host, SERVER_HOST, sizeof(g_active_host) - 1);
        g_active_host[sizeof(g_active_host) - 1] = '\0';
        return true;
    }

    // Fallback for Windows Mobile Hotspot (e.g., PC gateway 192.168.137.1)
    const String gw = WiFi.gatewayIP().toString();
    if (gw.length() > 0 && gw != SERVER_HOST && gw != "0.0.0.0") {
        if (probeHealthHost(gw.c_str())) {
            strncpy(g_active_host, gw.c_str(), sizeof(g_active_host) - 1);
            g_active_host[sizeof(g_active_host) - 1] = '\0';
            DOLL_LOG("net", "Using Wi-Fi gateway host %s (Mobile Hotspot fallback)", g_active_host);
            return true;
        }
    }
    return false;
}

bool connectWebSocket() {
    g_tcp.stop();
    if (!g_tcp.connect(g_active_host, SERVER_PORT, HEALTH_CHECK_TIMEOUT_MS)) {
        DOLL_LOG("net", "TCP connect to %s:%u failed", g_active_host, static_cast<unsigned int>(SERVER_PORT));
        return false;
    }
    g_tcp.setNoDelay(true);

    // Generate RFC 6455 Sec-WebSocket-Key (16 random bytes, Base64 encoded)
    uint8_t nonce[16];
    esp_fill_random(nonce, sizeof(nonce));
    unsigned char ws_key[32] = {0};
    size_t key_len = 0;
    mbedtls_base64_encode(ws_key, sizeof(ws_key) - 1, &key_len, nonce, sizeof(nonce));

    char req[384];
    const int req_len = snprintf(
        req,
        sizeof(req),
        "GET /ws?token=%s HTTP/1.1\r\n"
        "Host: %s:%u\r\n"
        "Authorization: Bearer %s\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        "Sec-WebSocket-Key: %s\r\n"
        "Sec-WebSocket-Version: 13\r\n"
        "\r\n",
        DOLL_TOKEN,
        g_active_host,
        static_cast<unsigned int>(SERVER_PORT),
        DOLL_TOKEN,
        reinterpret_cast<const char*>(ws_key));

    if (req_len <= 0 || g_tcp.write(reinterpret_cast<const uint8_t*>(req), static_cast<size_t>(req_len)) != static_cast<size_t>(req_len)) {
        g_tcp.stop();
        return false;
    }

    // Read HTTP/1.1 101 Switching Protocols response
    g_tcp.setTimeout(HEALTH_CHECK_TIMEOUT_MS);
    const String status_line = g_tcp.readStringUntil('\n');
    const bool upgraded = (status_line.indexOf(" 101 ") >= 0);

    // Drain remaining HTTP response headers up to blank line
    const uint32_t hdr_deadline = millis() + HEALTH_CHECK_TIMEOUT_MS;
    while (g_tcp.connected() && static_cast<int32_t>(millis() - hdr_deadline) < 0) {
        const String line = g_tcp.readStringUntil('\n');
        if (line.length() == 0 || line == "\r") {
            break;
        }
    }

    if (!upgraded) {
        DOLL_LOG("net", "WebSocket handshake rejected: %s", status_line.c_str());
        g_tcp.stop();
        return false;
    }

    g_ws_connected = true;
    g_unwritable_since_ms = 0;
    g_backoff_step = 0;
    g_next_retry_ms = 0;
    g_last_rx_ms = millis();
    DOLL_LOG("net", "WebSocket connected to ws://%s:%u/ws", SERVER_HOST, static_cast<unsigned int>(SERVER_PORT));

    if (g_cb.on_ws_connected != nullptr) {
        g_cb.on_ws_connected();
    }
    return true;
}

void processIncomingWsFrames() {
    while (g_ws_connected && g_tcp.available() >= 2) {
        uint8_t hdr[2];
        if (!readExact(hdr, 2, kWsReadTimeoutMs)) {
            handleDisconnect(0);
            return;
        }

        const uint8_t opcode = static_cast<uint8_t>(hdr[0] & 0x0FU);
        const bool masked = (hdr[1] & 0x80U) != 0;
        uint64_t payload_len = static_cast<uint64_t>(hdr[1] & 0x7FU);

        if (payload_len == 126U) {
            uint8_t ext[2];
            if (!readExact(ext, 2, kWsReadTimeoutMs)) {
                handleDisconnect(0);
                return;
            }
            payload_len = (static_cast<uint64_t>(ext[0]) << 8) | ext[1];
        } else if (payload_len == 127U) {
            uint8_t ext[8];
            if (!readExact(ext, 8, kWsReadTimeoutMs)) {
                handleDisconnect(0);
                return;
            }
            payload_len = 0;
            for (int i = 0; i < 8; ++i) {
                payload_len = (payload_len << 8) | ext[i];
            }
        }

        uint8_t mask[4] = {0, 0, 0, 0};
        if (masked && !readExact(mask, 4, kWsReadTimeoutMs)) {
            handleDisconnect(0);
            return;
        }

        g_last_rx_ms = millis();

        // Stream oversized binary frames in chunks; buffer normal frames directly
        if (payload_len > (kWsRxBufSize - 1)) {
            uint64_t remaining = payload_len;
            size_t total_idx = 0;
            while (remaining > 0) {
                const size_t chunk = static_cast<size_t>(min<uint64_t>(remaining, kWsRxBufSize));
                if (!readExact(g_ws_rx_buf, chunk, kWsReadTimeoutMs)) {
                    handleDisconnect(0);
                    return;
                }
                if (masked) {
                    for (size_t i = 0; i < chunk; ++i) {
                        g_ws_rx_buf[i] ^= mask[(total_idx + i) & 3U];
                    }
                }
                if ((opcode == kWsOpBin || (opcode == kWsOpCont && g_last_data_opcode == kWsOpBin)) &&
                    g_cb.on_ws_binary != nullptr) {
                    g_cb.on_ws_binary(g_ws_rx_buf, chunk);
                }
                total_idx += chunk;
                remaining -= chunk;
            }
            continue;
        }

        const size_t plen = static_cast<size_t>(payload_len);
        if (plen > 0 && !readExact(g_ws_rx_buf, plen, kWsReadTimeoutMs)) {
            handleDisconnect(0);
            return;
        }
        if (masked) {
            for (size_t i = 0; i < plen; ++i) {
                g_ws_rx_buf[i] ^= mask[i & 3U];
            }
        }
        g_ws_rx_buf[plen] = '\0';

        switch (opcode) {
            case kWsOpText:
                g_last_data_opcode = kWsOpText;
                if (g_cb.on_ws_text != nullptr && plen > 0) {
                    g_cb.on_ws_text(reinterpret_cast<const char*>(g_ws_rx_buf), plen);
                }
                break;

            case kWsOpBin:
                g_last_data_opcode = kWsOpBin;
                if (g_cb.on_ws_binary != nullptr && plen > 0) {
                    g_cb.on_ws_binary(g_ws_rx_buf, plen);
                }
                break;

            case kWsOpCont:
                if (g_last_data_opcode == kWsOpBin && g_cb.on_ws_binary != nullptr && plen > 0) {
                    g_cb.on_ws_binary(g_ws_rx_buf, plen);
                } else if (g_last_data_opcode == kWsOpText && g_cb.on_ws_text != nullptr && plen > 0) {
                    g_cb.on_ws_text(reinterpret_cast<const char*>(g_ws_rx_buf), plen);
                }
                break;

            case kWsOpPing:
                // Protocol Rule #7: immediately answer server 20 s WebSocket Ping with masked Pong
                (void)sendWsFrame(kWsOpPong, g_ws_rx_buf, plen);
                break;

            case kWsOpPong:
                break;

            case kWsOpClose: {
                uint16_t close_code = kCloseNormal;
                if (plen >= 2) {
                    close_code = static_cast<uint16_t>(
                        (static_cast<uint16_t>(g_ws_rx_buf[0]) << 8) | g_ws_rx_buf[1]);
                }
                sendWsCloseFrame(close_code);
                handleDisconnect(close_code);
                return;
            }

            default:
                break;
        }
    }
}

void beginWifiConnection() {
    WiFi.mode(WIFI_STA);
    WiFi.setSleep(false);  // Keep low-latency Wi-Fi radio active while awake
    WiFi.setAutoReconnect(true);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    g_wifi_start_ms = millis();
    DOLL_LOG("net", "Connecting to Wi-Fi SSID '%s'...", WIFI_SSID);
}

}  // namespace

void netInit(const NetCallbacks& callbacks) {
    g_cb = callbacks;
    g_ws_connected = false;
    g_parked = false;
    g_sleeping = false;
    g_backoff_step = 0;
    g_next_retry_ms = 0;
    beginWifiConnection();
}

void netLoop() {
    if (g_sleeping || g_parked) {
        return;
    }

    // 1. Ensure Wi-Fi STA link is up
    if (WiFi.status() != WL_CONNECTED) {
        if (g_ws_connected) {
            handleDisconnect(0);
        }
        if ((millis() - g_wifi_start_ms) >= WIFI_CONNECT_TIMEOUT_MS) {
            DOLL_LOG("net", "Wi-Fi connect timeout; retrying SSID '%s'", WIFI_SSID);
            WiFi.disconnect(false);
            beginWifiConnection();
        }
        return;
    }

    // 2. Service active WebSocket connection (frames, pings, dead-link detection)
    if (g_ws_connected) {
        if (!g_tcp.connected()) {
            handleDisconnect(0);
            return;
        }
        processIncomingWsFrames();
        if (g_ws_connected && (millis() - g_last_rx_ms) >= kWsServerSilentDropMs) {
            DOLL_LOG("net", "No server frames/pings for %lu ms -> reconnecting", kWsServerSilentDropMs);
            handleDisconnect(0);
        }
        return;
    }

    // 3. Respect exponential backoff timer before probing GET /health and opening /ws
    const uint32_t now = millis();
    if (g_next_retry_ms != 0 && static_cast<int32_t>(now - g_next_retry_ms) < 0) {
        return;
    }

    if (checkServerHealth() && connectWebSocket()) {
        return;
    }
    scheduleReconnect();
}

bool netIsWifiConnected() {
    return WiFi.status() == WL_CONNECTED;
}

bool netIsWsConnected() {
    return g_ws_connected && (WiFi.status() == WL_CONNECTED) && g_tcp.connected();
}

bool netIsParkedByServer() {
    return g_parked;
}

bool netSendText(const char* text) {
    if (text == nullptr) {
        return false;
    }
    return sendWsFrame(kWsOpText, reinterpret_cast<const uint8_t*>(text), strlen(text));
}

bool netUplinkReady() {
    if (!g_ws_connected || !g_tcp.connected()) {
        return false;
    }
    if (socketWritable(0)) {
        g_unwritable_since_ms = 0;
        return true;
    }
    const uint32_t now = millis();
    if (g_unwritable_since_ms == 0) {
        g_unwritable_since_ms = (now == 0U) ? 1U : now;
    } else if ((now - g_unwritable_since_ms) >= WS_SEND_STALL_MS) {
        DOLL_LOG("net", "Wi-Fi took no data for %lu ms -> closing link to reconnect",
                 static_cast<unsigned long>(now - g_unwritable_since_ms));
        g_unwritable_since_ms = 0;
        g_tcp.stop();
    }
    return false;
}

bool netSendBinary(const uint8_t* data, size_t len) {
    if (data == nullptr || len == 0) {
        return false;
    }
    return sendWsFrame(kWsOpBin, data, len);
}

void netDisconnectForSleep() {
    g_sleeping = true;
    if (g_ws_connected) {
        sendWsCloseFrame(kCloseNormal);
    }
    g_ws_connected = false;
    g_tcp.stop();
    WiFi.disconnect(true);
    WiFi.mode(WIFI_OFF);
    DOLL_LOG("net", "Disconnected WebSocket and Wi-Fi cleanly for sleep");
}

void netRequestReconnectNow() {
    g_sleeping = false;
    g_parked = false;
    g_backoff_step = 0;
    g_next_retry_ms = 0;
    if (WiFi.status() != WL_CONNECTED) {
        beginWifiConnection();
    }
}
