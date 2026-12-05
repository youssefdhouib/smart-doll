# ESP32-S3 N16R8 Hardware Wiring Guide (Person A)

This guide documents the confirmed Sfax bench and prototype wiring for the **`ESP32-S3-DevKitC-1 N16R8`** (`16 MB` Quad Flash, `8 MB` Octal/OPI PSRAM) running [`firmware/`](../firmware/).

> **N16R8 Pin Safety Note:** Do not use `GPIO 26–37` (reserved for Octal PSRAM & QIO Flash), `GPIO 19–20` (native USB-OTG D-/D+), or `GPIO 43–44` (UART0).

---

## 1. Complete Pinout Summary

| Subsystem | Hardware Component | ESP32-S3 Peripheral | Pin Mapping |
| :--- | :--- | :--- | :--- |
| **MCU & Memory** | `ESP32-S3-DevKitC-1 N16R8` | `QIO` Flash + `OPI` PSRAM | `board_build.arduino.memory_type = qio_opi` |
| **Microphone (Ears)** | `INMP441` MEMS I2S Mic | `I2S_NUM_1` (Standard Philips RX) | `VDD → 3V3`, `GND → GND`, `L/R → GND` (Left), `SCK → GPIO 42`, `WS → GPIO 40`, `SD → GPIO 41` |
| **Speaker (Mouth — Default)** | `1 kΩ` + `10 nF` RC Filter → `PAM8403` board → speaker (from an old doll) | `I2S_NUM_0` (One-Line DAC PDM TX) | `DOUT → GPIO 6` → `1 kΩ` series → `PAM8403 L IN` (`10 nF` to `GND`, $f_c \approx 15.92\text{ kHz}$) |
| **Speaker (Optional I2S DAC)** | `GY-PCM5102` + the same `PAM8403` (`SPEAKER_OUTPUT_MODE = 0`) | `I2S_NUM_0` (Standard Philips TX) | `BCK → GPIO 15`, `WS → GPIO 16`, `DOUT → GPIO 7`, `XSMT → GPIO 17` |
| **Wake Word & VAD (100% Buttonless)** | Embedded INT8 `"Hey Jarvis"` TFLite Micro CNN (`Core 0`) | `I2S_NUM_1` + `8 MB` OPI PSRAM | **Zero external button wiring required**; onboard PCB `BOOT` (`GPIO 0`) is optional bench shortcut only |
| **Status RGB LED** | Onboard WS2812 Addressable LED | RMT / `rgbLedWrite` | `GPIO 48` |
| **Battery Monitor (Optional)** | `2 × 100 kΩ` resistor divider from Li-ion `VBAT` | `ADC1_CH0` | Divider midpoint → `GPIO 1` (bench USB mode auto-detected if `< 0.3 V`) |

---

## 2. Detailed Wiring Diagrams

### A. `INMP441` Microphone (`I2S_NUM_1`)
```text
INMP441           ESP32-S3 N16R8
───────           ──────────────
VDD   ──────────> 3V3      (Strictly 3.3 V — never 5 V)
GND   ──────────> GND
L/R   ──────────> GND      (Selects Left channel slot)
SCK   ──────────> GPIO 42  (BCLK)
WS    ──────────> GPIO 40  (LRCLK / Word Select)
SD    ──────────> GPIO 41  (Data Out -> MCU DIN)
```

### B. Analog PDM Speaker Path (`I2S_NUM_0` on `GPIO 6` — Default Active Mode)
```text
ESP32-S3 GPIO 6 (PDM DOUT) ──[ 1 kΩ ]──┬──> PAM8403 L IN  (input GND -> ESP32-S3 GND)
                                       │
                                    [ 10 nF ]   fc = 1 / (2 * pi * 1k * 10nF) ≈ 15.92 kHz
                                       │
                                      GND
```
```text
PAM8403 board
─────────────
VCC (+5V) ──> 5 V (USB VBUS, later the MT3608 boost rail)    GND ──> ESP32-S3 GND
L IN      <── the RC filter above                             R IN: not used
L+ / L-   ──> the speaker's two wires (speaker from an old doll)
```
* The amplifier in the doll is a `PAM8403` mini board (2 × 3 W, class D, fixed gain about 24 dB). An `LM386` or `DFRobot FIT0449` also works on the same RC filter, but is not the one fitted.
* **Never connect `L-` (or `R-`) to `GND`**: the PAM8403's outputs are bridged, so both speaker wires go to `L+` and `L-` only. Tying a minus output to ground can destroy the chip.
* If the board has a volume knob, start low and raise it during the first voice turn; the digital volume can also be tuned live in the parent app's Debug screen.
* The board has no power switch and the firmware cannot turn it off: it draws about 10 mA even in silence, also while the doll sleeps. A MOSFET on its `VCC` (planned in [`materials.md`](materials.md)) would remove that during sleep.
* `audio_out` automatically flushes zero frames on boot and after every reply (`auto_clear = true`) to prevent idle buzz or amplifier pops.

### C. Battery Voltage Divider (`ADC1_CH0` on `GPIO 1`)
```text
Li-ion Cell + (3.0 V .. 4.2 V) ──[ 100 kΩ ]──┬──> ESP32-S3 GPIO 1 (ADC1_CH0)
                                             │
                                         [ 100 kΩ ]
                                             │
                                            GND
```
* Maps `3.0 V → 0%` through `4.2 V → 100%` using `16-sample` averaging via `analogReadMilliVolts()`.
* **Bench USB Auto-Detection:** While powering the board from `5 V` USB without the divider wired (`GPIO 1` floating/tied low `< 0.3 V`), the firmware automatically reports `100%` (`usb_powered = true`) to the server rather than triggering false `0%` low-battery warnings in the Parent App.

---

## 3. RGB Status LED Legend (`GPIO 48`)

| LED Color | Firmware State | Meaning |
| :--- | :--- | :--- |
| **Blinking Cyan** | `CONNECTING` | Connecting to Wi-Fi, probing `GET /health`, or opening `/ws` |
| **Dim Blue** | `KWS_LISTEN` | Connected and awake; waiting for voice wake or `GPIO 0` button |
| **Solid Red** | `STREAMING` | Streaming `16 kHz` `16-bit` mono PCM from `INMP441` to PC server |
| **Solid Purple** | `THINKING` / `WAIT_GREETING` | Server is running STT → Tutor/LLM → TTS (microphone paused) |
| **Solid Green** | `SPEAKING` | Playing streamed TTS audio from `512 KB` OPI PSRAM ring buffer |
| **Blinking Red** | `ERROR` | Server reported a speech engine error (connection kept alive) |
| **Dim Amber** | `PARKED_REPLACED` | Disconnected with close code `4000` (newer connection took over); say **`"Hey Jarvis"`** (or tap onboard `BOOT`) to reconnect |
| **Off** | `SLEEPING` | Wi-Fi OFF (`80 MHz` Acoustic Sniff Sleep — Parent App shows **Asleep**); say **`"Hey Jarvis"`** to wake hands-free (`80 MHz → 240 MHz` neural check) |

---

## 4. Hands-Free Wake Word & Sensitivity Tuning (`firmware/include/config.h`)

* **Spoken Wake Phrase:** **`"Hey Jarvis"`** (embedded `52 KB` INT8 `microWakeWord v2` streaming CNN running on Core 0 with `36 KB` tensor arena + `8 KB` resource-variable arena in OPI PSRAM).
* **Zero External Button Required:** The doll wakes from `KWS_LISTEN`, `SLEEPING`, and `PARKED_REPLACED` **purely by voice**. The onboard PCB `BOOT` button (`GPIO 0`, `ENABLE_BOOT_BUTTON_SHORTCUT = 1`) is only an optional bench convenience.
* **Key Tuning Macros in [`firmware/include/config.h`](../firmware/include/config.h):**
  * `WAKE_PROB_THRESHOLD` (default `0.90f`, manifest `0.97`): lower slightly (e.g. `0.84f`) if children speak softly, raise toward `0.95f` in very noisy rooms.
  * `WAKE_COOLDOWN_MS` (default `1500UL`): post-trigger refractory window preventing duplicate wakes.
  * `VAD_END_SILENCE_MS` (`900UL`) & `VAD_HANGOVER_MS` (`300UL`): automatically sends `{"type":"end"}` after the child finishes speaking (`POST_WAKE_SPEECH_START_MS = 4000UL` if silent after wake).
  * `SNIFF_WAKE_SNR_RATIO` (`3.0f`) & `SNIFF_VERIFY_WINDOW_MS` (`3000UL`): controls Stage-1 (`80 MHz`) acoustic sniff sensitivity and Stage-2 (`240 MHz`) neural wake verification window while Wi-Fi is OFF.
