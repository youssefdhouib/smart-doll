#pragma once

#include <cstdint>

/**
 * Smart Doll Top-Level Finite State Machine (Person A — ESP32-S3 N16R8).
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
