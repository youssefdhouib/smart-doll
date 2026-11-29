# Firmware (Person A — ESP32-S3 N16R8)

ESP32-S3-DevKitC-1 N16R8 (`16 MB` Quad Flash, `8 MB` Octal/OPI PSRAM) firmware built with PlatformIO + Arduino-ESP32 / ESP-IDF 5 drivers, implementing the full WebSocket protocol in [`docs/protocol.md`](../docs/protocol.md).

## Layout

| Folder | Job |
| --- | --- |
| `main/` | Entry point (`main.cpp`) and deterministic state machine (`app_fsm.cpp`) |
| `include/` | `config.h`, `psram_ring_buffer.h`, `wifi_secrets.example.h` (copy to gitignored `wifi_secrets.h`) |
| `components/audio_in` | `INMP441` MEMS microphone on `I2S_NUM_1` (`GPIO 42/40/41`, `16 kHz` `16-bit` mono PCM) |
| `components/audio_out` | `I2S_NUM_0` One-Line DAC PDM TX on `GPIO 6` (default for RC filter + `LM386` / `FIT0449`), optional external `PCM5102` I2S DAC mode, `512 KB` OPI PSRAM ring buffer, and dynamic WAV header stripper |
| `components/net` | Wi-Fi STA, `GET /health` readiness gate, WebSocket `/ws` client, RFC6455 Ping/Pong heartbeat, exponential backoff reconnect (`1 s → 2 s → 5 s`), and close code `4000` handling |
| `components/protocol` | Zero-allocation JSON encoder/decoder matching `docs/protocol.md` (`hello`, `start`, `end`, `status`, `ready`, `thinking`, `reply_start`, `reply_end`, `idle`, `error`) |
| `components/wake` | On-device INT8 neural wake word (**`"Hey Jarvis"`**, `microWakeWord v2` on Core 0 via bundled `esp-tflite-micro` + `esp-nn` + `esp-micro-speech-features`), hands-free post-wake VAD, Stage-1 acoustic sniff, and optional onboard `GPIO 0` bench shortcut |
| `components/esp-micro-speech-features` | Vendored Apache-2.0 40-channel Mel spectrogram frontend (`30 ms` window, `10 ms` step) matching `microWakeWord v2` training |
| `components/power` | `ADC1` (`GPIO 1`) battery voltage telemetry with bench USB auto-detection, `GPIO 48` RGB status LED, and `80 MHz / 240 MHz` CPU scaling for buttonless Two-Stage Acoustic Sniff Sleep |
| `tools/` | `simulate_wifi_doll.py` (protocol verifier) & `test_wake_word_offline.py` (offline `"Hey Jarvis"` vs. decoy speech & loud clap discrimination gate) |

Rule: `main/` decides, `components/` do the work. Components never call each other directly.

## Setup & Build (PlatformIO)

1. Copy credentials template and fill in your Wi-Fi SSID, password, PC IP, and `DOLL_TOKEN` (from `server/.env`):
   ```powershell
   copy firmware\include\wifi_secrets.example.h firmware\include\wifi_secrets.h
   ```
2. Compile the `ESP32-S3 N16R8` image (`qio_opi`):
   ```powershell
   pio run -d firmware
   ```
3. Flash and monitor (replace `COM3` with your port):
   ```powershell
   pio run -d firmware -t upload --upload-port COM3
   pio device monitor -p COM3 -b 115200
   ```

## Wiring

See [`docs/wiring-esp32s3.md`](../docs/wiring-esp32s3.md) for the complete pin-by-pin wiring diagram (`INMP441`, `GPIO 6` PDM + `1 kΩ`/`10 nF` RC filter + `LM386` / `FIT0449` speaker amp, `GPIO 0` switch, `GPIO 48` LED, and optional `2 × 100 kΩ` LiPo battery voltage divider).
