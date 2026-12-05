"""Estimated current and battery life of three firmware versions, from the ESP32-S3 datasheet (no measurement).

    python benchmarks/scripts/estimate_firmware_power.py

A  basic      commit 2c61a06: wakes by button (or any loud sound while awake); asleep = light sleep, wakes only by button
B  low power  today's firmware with SLEEP_KEEPS_WAKE_WORD_ON 0: asleep = Wi-Fi off, 80 MHz loudness "sniff",
              the wake-word model starts only after a loud sound
C  today      today's firmware (SLEEP_KEEPS_WAKE_WORD_ON 1): asleep = Wi-Fi off, wake-word model always on, 240 MHz

Counted: the ESP32-S3 chip (with its 8 MB octal PSRAM in sleep) at 3.3 V, plus the PAM8403 amplifier at rest, which
is wired straight to 5 V with nothing to switch it off, so it draws in every state. The microphone, LEDs, USB chip and
voltage regulator draw the same in all three versions and are left out: the differences come from the firmware.
Every input is either a datasheet figure (DS) or an assumption (ASSUME), named below.
"""

from __future__ import annotations

import json
from pathlib import Path

# ---- ESP32-S3 Series Datasheet v2.2, section 5.6, 3.3 V, 25 C --------------------------------------------------------
DS_WIFI_RX = 88.0  # Table 5-7: RX 802.11b/g/n HT20 (peripherals disabled, CPU idle)
DS_WIFI_TX_HT20 = 283.0  # Table 5-7: TX 802.11n HT20 MCS7 @18.5 dBm, peak at 100 % duty
# Table 5-9, Modem-sleep (Wi-Fi clock gated), "Typ2" = all peripheral clocks enabled (the doll uses I2S, RMT, ADC)
DS_80_WAITI, DS_80_ONE_CORE = 36.1, 42.6
DS_240_WAITI, DS_240_ONE_CORE, DS_240_TWO_CORES = 47.6, 65.9, 81.3
DS_LIGHT_SLEEP = 0.240  # Table 5-10: Light-sleep, VDD_SPI and Wi-Fi powered down
DS_PSRAM_LIGHT_SLEEP = 0.140  # Table 5-10 note 1: 8 MB 8-line PSRAM (3.3 V)

# ---- assumptions ---------------------------------------------------------------------------------------------------
ASSUME_TX_DUTY = (0.03, 0.06)  # share of time the radio transmits while talking (16 kHz 16-bit mic upload + acks)
ASSUME_TALK_MIN_PER_DAY = 30  # minutes of conversation a day
ASSUME_SESSIONS_PER_DAY = 3  # each ends with the idle wait before sleep
ASSUME_IDLE_BEFORE_SLEEP_S = {"A": 120, "B": 60, "C": 60}  # from config.h: IDLE_SLEEP_TIMEOUT_MS (a goodbye is faster in B/C)
ASSUME_BATTERY_MAH = 2000  # the 18650 cell planned in docs/materials.md (not bought yet)
ASSUME_BOOST_EFFICIENCY = 0.85  # MT3608 3.7 V -> 5 V, then a linear 3.3 V regulator
ASSUME_AMP_IDLE = 10.0  # PAM8403 board at rest (no sound), typical quiescent current at 5 V; always powered
BATTERY_V, RAIL_V = 3.7, 5.0

CPU_LOOP = DS_240_ONE_CORE - DS_240_WAITI  # main loop on one core (reads the mic, runs the state machine)
MODEL_CORE = DS_240_TWO_CORES - DS_240_ONE_CORE  # the wake-word model on the second core (part-time to full-time)


def ranges() -> dict[str, dict[str, tuple[float, float]]]:
    """(low, high) mA per version and state."""
    awake_basic = (DS_WIFI_RX, DS_WIFI_RX + CPU_LOOP)  # Wi-Fi kept on (WiFi.setSleep(false)) + the loop
    awake_model = (DS_WIFI_RX + CPU_LOOP, DS_WIFI_RX + CPU_LOOP + MODEL_CORE)  # + the wake-word model
    talk = tuple(DS_WIFI_RX + CPU_LOOP + d * DS_WIFI_TX_HT20 for d in ASSUME_TX_DUTY)  # model paused while talking
    chip = {
        "A": {"asleep": (DS_LIGHT_SLEEP + DS_PSRAM_LIGHT_SLEEP,) * 2, "awake": awake_basic, "talking": talk},
        "B": {"asleep": (DS_80_WAITI, DS_80_ONE_CORE), "awake": awake_model, "talking": talk},
        "C": {"asleep": (DS_240_ONE_CORE, DS_240_TWO_CORES), "awake": awake_model, "talking": talk},
    }
    # The 3.3 V regulator is linear, so the chip's current is also what it takes from the 5 V rail: the amp adds to it.
    return {v: {s: (r[0] + ASSUME_AMP_IDLE, r[1] + ASSUME_AMP_IDLE) for s, r in states.items()} for v, states in chip.items()}


def mid(r: tuple[float, float]) -> float:
    return (r[0] + r[1]) / 2


def main() -> None:
    table = ranges()
    usable_mah = ASSUME_BATTERY_MAH * BATTERY_V * ASSUME_BOOST_EFFICIENCY / RAIL_V  # in mA·h on the 5 V rail
    rows = {}
    for v, states in table.items():
        talk_h = ASSUME_TALK_MIN_PER_DAY / 60
        idle_h = ASSUME_SESSIONS_PER_DAY * ASSUME_IDLE_BEFORE_SLEEP_S[v] / 3600
        sleep_h = 24 - talk_h - idle_h
        day = {k: talk_h * states["talking"][k] + idle_h * states["awake"][k] + sleep_h * states["asleep"][k] for k in (0, 1)}
        rows[v] = {
            "mA": {s: [round(x, 2) for x in r] for s, r in states.items()},
            "mAh_per_day": [round(day[0], 1), round(day[1], 1)],
            "battery_days": [round(usable_mah / day[1], 2), round(usable_mah / day[0], 2)],
            "talk_hours_nonstop": round(usable_mah / mid(states["talking"]), 1),
        }
    out = {"usable_mAh_at_5V": round(usable_mah), "amp_idle_mA": ASSUME_AMP_IDLE, "versions": rows}
    print(json.dumps(out, indent=1))
    path = Path(__file__).resolve().parents[1] / "results" / "firmware_power_estimate.json"
    path.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print("wrote", path)


if __name__ == "__main__":
    main()
