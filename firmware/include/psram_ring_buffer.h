#pragma once

#include <Arduino.h>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <cstring>

/**
 * Byte-accurate circular ring buffer backed by ESP32-S3 OPI PSRAM (ps_malloc)
 * with internal SRAM fallback. Preserves 16-bit PCM sample alignment by dropping
 * whole incoming frames if remaining capacity is insufficient.
 */
class PsramRingBuffer {
public:
    PsramRingBuffer() = default;

    ~PsramRingBuffer() {
        deallocate();
    }

    PsramRingBuffer(const PsramRingBuffer&) = delete;
    PsramRingBuffer& operator=(const PsramRingBuffer&) = delete;

    bool allocate(size_t capacity_bytes, bool prefer_psram = true) {
        deallocate();
        if (capacity_bytes == 0) {
            return false;
        }

        if (prefer_psram && psramFound()) {
            buffer_ = static_cast<uint8_t*>(ps_malloc(capacity_bytes));
            using_psram_ = (buffer_ != nullptr);
        }

        if (buffer_ == nullptr) {
            buffer_ = static_cast<uint8_t*>(malloc(capacity_bytes));
            using_psram_ = false;
        }

        if (buffer_ == nullptr) {
            return false;
        }

        capacity_ = capacity_bytes;
        reset();
        return true;
    }

    void deallocate() {
        if (buffer_ != nullptr) {
            free(buffer_);
            buffer_ = nullptr;
        }
        capacity_ = 0;
        head_ = 0;
        tail_ = 0;
        count_ = 0;
        using_psram_ = false;
        resetStats();
    }

    void reset() {
        head_ = 0;
        tail_ = 0;
        count_ = 0;
        resetStats();
    }

    void resetStats() {
        bytes_pushed_ = 0;
        bytes_popped_ = 0;
        overflow_drops_ = 0;
    }

    size_t push(const uint8_t* data, size_t len) {
        if (buffer_ == nullptr || data == nullptr || len == 0) {
            return 0;
        }

        if (freeSpace() < len) {
            overflow_drops_ += len;
            return 0;
        }

        const size_t first_part = min(len, capacity_ - head_);
        memcpy(buffer_ + head_, data, first_part);

        const size_t second_part = len - first_part;
        if (second_part > 0) {
            memcpy(buffer_, data + first_part, second_part);
        }

        head_ = (head_ + len) % capacity_;
        count_ += len;
        bytes_pushed_ += len;
        return len;
    }

    size_t pop(uint8_t* dst, size_t max_len) {
        if (buffer_ == nullptr || dst == nullptr || max_len == 0 || count_ == 0) {
            return 0;
        }

        const size_t to_read = min(max_len, count_);
        const size_t first_part = min(to_read, capacity_ - tail_);
        memcpy(dst, buffer_ + tail_, first_part);

        const size_t second_part = to_read - first_part;
        if (second_part > 0) {
            memcpy(dst + first_part, buffer_, second_part);
        }

        tail_ = (tail_ + to_read) % capacity_;
        count_ -= to_read;
        bytes_popped_ += to_read;
        return to_read;
    }

    bool isAllocated() const { return buffer_ != nullptr; }
    bool usingPsram() const { return using_psram_; }
    bool isEmpty() const { return count_ == 0; }
    size_t size() const { return count_; }
    size_t capacity() const { return capacity_; }
    size_t freeSpace() const { return capacity_ - count_; }

    uint32_t bytesPushed() const { return bytes_pushed_; }
    uint32_t bytesPopped() const { return bytes_popped_; }
    uint32_t overflowDrops() const { return overflow_drops_; }

private:
    uint8_t* buffer_ = nullptr;
    size_t capacity_ = 0;
    size_t head_ = 0;
    size_t tail_ = 0;
    size_t count_ = 0;
    bool using_psram_ = false;

    uint32_t bytes_pushed_ = 0;
    uint32_t bytes_popped_ = 0;
    uint32_t overflow_drops_ = 0;
};
