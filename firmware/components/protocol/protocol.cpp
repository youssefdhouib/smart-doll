#include "protocol.h"
#include "config.h"

#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace {

bool jsonContainsType(const char* text, size_t len, const char* expected_type) {
    if (text == nullptr || expected_type == nullptr || len == 0) {
        return false;
    }

    // Locate "type" key inside the JSON text frame
    const char* key = strstr(text, "\"type\"");
    if (key == nullptr || static_cast<size_t>(key - text) >= len) {
        return false;
    }

    const char* p = key + 6;
    const char* end = text + len;
    while (p < end && (*p == ' ' || *p == '\t' || *p == ':' || *p == '\r' || *p == '\n')) {
        ++p;
    }
    if (p >= end || *p != '"') {
        return false;
    }
    ++p;

    const size_t expected_len = strlen(expected_type);
    if (static_cast<size_t>(end - p) <= expected_len) {
        return false;
    }
    return (strncmp(p, expected_type, expected_len) == 0) && (p[expected_len] == '"');
}

uint32_t jsonExtractUint(const char* text, size_t len, const char* key_quoted, uint32_t default_val) {
    if (text == nullptr || key_quoted == nullptr || len == 0) {
        return default_val;
    }

    const char* key = strstr(text, key_quoted);
    if (key == nullptr || static_cast<size_t>(key - text) >= len) {
        return default_val;
    }

    const char* p = key + strlen(key_quoted);
    const char* end = text + len;
    while (p < end && (*p == ' ' || *p == '\t' || *p == ':' || *p == '\r' || *p == '\n')) {
        ++p;
    }
    if (p >= end || !isdigit(static_cast<unsigned char>(*p))) {
        return default_val;
    }

    unsigned long parsed = 0;
    while (p < end && isdigit(static_cast<unsigned char>(*p))) {
        parsed = (parsed * 10UL) + static_cast<unsigned long>(*p - '0');
        ++p;
    }
    return static_cast<uint32_t>(parsed);
}

}  // namespace

const char* protocolFormatHello() {
    return "{\"type\":\"hello\"}";
}

const char* protocolFormatStart() {
    return "{\"type\":\"start\"}";
}

const char* protocolFormatEnd() {
    return "{\"type\":\"end\"}";
}

size_t protocolFormatStatus(int battery_percent, char* out_buf, size_t out_buf_len) {
    if (out_buf == nullptr || out_buf_len == 0) {
        return 0;
    }
    int clamped = battery_percent;
    if (clamped < 0) {
        clamped = 0;
    } else if (clamped > 100) {
        clamped = 100;
    }
    const int n = snprintf(out_buf, out_buf_len, "{\"type\":\"status\",\"battery\":%d}", clamped);
    return (n > 0) ? static_cast<size_t>(n) : 0;
}

ServerEvent protocolParseServerEvent(const char* text, size_t len) {
    ServerEvent ev;
    ev.type = ServerEventType::UNKNOWN;
    ev.sample_rate_hz = AUDIO_SAMPLE_RATE_HZ;

    if (text == nullptr || len == 0) {
        return ev;
    }

    // Copy into null-terminated stack buffer for safe strstr scanning
    char scratch[256];
    const size_t copy_len = (len < sizeof(scratch) - 1) ? len : (sizeof(scratch) - 1);
    memcpy(scratch, text, copy_len);
    scratch[copy_len] = '\0';

    if (jsonContainsType(scratch, copy_len, "ready")) {
        ev.type = ServerEventType::READY;
    } else if (jsonContainsType(scratch, copy_len, "thinking")) {
        ev.type = ServerEventType::THINKING;
    } else if (jsonContainsType(scratch, copy_len, "reply_start")) {
        ev.type = ServerEventType::REPLY_START;
        ev.sample_rate_hz = jsonExtractUint(scratch, copy_len, "\"sample_rate\"", AUDIO_SAMPLE_RATE_HZ);
    } else if (jsonContainsType(scratch, copy_len, "reply_end")) {
        ev.type = ServerEventType::REPLY_END;
    } else if (jsonContainsType(scratch, copy_len, "idle")) {
        ev.type = ServerEventType::IDLE;
    } else if (jsonContainsType(scratch, copy_len, "error")) {
        ev.type = ServerEventType::ERROR;
    } else if (jsonContainsType(scratch, copy_len, "gain")) {
        ev.type = ServerEventType::GAIN;
        ev.gain_percent = jsonExtractUint(scratch, copy_len, "\"percent\"", 35U);
    }

    return ev;
}

const char* protocolEventTypeName(ServerEventType type) {
    switch (type) {
        case ServerEventType::READY:       return "ready";
        case ServerEventType::THINKING:    return "thinking";
        case ServerEventType::REPLY_START: return "reply_start";
        case ServerEventType::REPLY_END:   return "reply_end";
        case ServerEventType::IDLE:        return "idle";
        case ServerEventType::ERROR:       return "error";
        case ServerEventType::GAIN:        return "gain";
        default:                           return "unknown";
    }
}
