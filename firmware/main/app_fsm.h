#pragma once

#include <cstdint>

/**
 * Smart Doll Top-Level Finite State Machine (Person A — ESP32-S3 N16R8).
 *
 * 100% Buttonless Lifecycle:
 *   CONNECTING -> KWS_LISTEN -> WAIT_GREETING -> SPEAKING <-> STREAMING -> THINKING
 *   Idle -> SLEEPING (80 MHz Wi-Fi-Off Sniff -> 240 MHz Neural "Hey Jarvis" Verify -> CONNECTING)
 *   Close code 4000 -> PARKED_REPLACED (Wi-Fi OFF, neural "Hey Jarvis" wakes & reconnects)
 *
 * Architecture rule (docs/architecture.md):
 *   main/ holds the state machine and decides what happens;
 *   components/ do the work and never call each other directly.
 */

enum class DollState : uint8_t {
    CONNECTING = 0,
    KWS_LISTEN,
    WAIT_GREETING,
    STREAMING,
    THINKING,
    SPEAKING,
    PARKED_REPLACED,
    SLEEPING,
};

bool appFsmInit();
void appFsmTick();
DollState appFsmGetState();
