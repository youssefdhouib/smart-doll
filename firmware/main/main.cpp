/**
 * Smart Doll — ESP32-S3 N16R8 Firmware Entry Point (Person A).
 * Initializes USB debug serial, boots PSRAM/audio/network components via app_fsm,
 * and services the deterministic conversation loop.
 */

#include <Arduino.h>

#include "app_fsm.h"
#include "config.h"

void setup() {
    Serial.begin(115200);
    delay(200);

    DOLL_LOG("main", "Smart Doll ESP32-S3 N16R8 Firmware Booting...");
    DOLL_LOG("main", "Flash: %lu bytes | PSRAM: %s (%lu bytes, free %lu bytes)",
             static_cast<unsigned long>(ESP.getFlashChipSize()),
             psramFound() ? "OK" : "MISSING",
             static_cast<unsigned long>(ESP.getPsramSize()),
             static_cast<unsigned long>(ESP.getFreePsram()));

    if (!appFsmInit()) {
        DOLL_LOG("main", "FATAL: Initialization halted. Check hardware wiring & PSRAM config.");
        while (true) {
            delay(500);
        }
    }
}

void loop() {
    appFsmTick();
}
