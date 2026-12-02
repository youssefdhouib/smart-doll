#pragma once

#include <cstddef>
#include <cstdint>

/**
 * JSON protocol encoder/decoder matching docs/protocol.md (Phase 2 WebSocket).
 * Zero external JSON library dependencies and zero heap allocations.
 */

enum class ServerEventType : uint8_t {
    UNKNOWN = 0,
    READY,
    THINKING,
    REPLY_START,
    REPLY_END,
    IDLE,
    ERROR,
    GAIN,
};

struct ServerEvent {
    ServerEventType type = ServerEventType::UNKNOWN;
    uint32_t sample_rate_hz = 16000U;
    uint32_t gain_percent = 35U;
};

constexpr uint16_t WS_CLOSE_WRONG_TOKEN = 1008U;
constexpr uint16_t WS_CLOSE_REPLACED_BY_NEWER = 4000U;

const char* protocolFormatHello();
const char* protocolFormatStart();
const char* protocolFormatEnd();
size_t protocolFormatStatus(int battery_percent, char* out_buf, size_t out_buf_len);
ServerEvent protocolParseServerEvent(const char* text, size_t len);
const char* protocolEventTypeName(ServerEventType type);
