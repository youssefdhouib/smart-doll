# Firmware (Person A)

ESP32-S3 N16R8 code, built with ESP-IDF.

## Layout

| Folder | Job |
| --- | --- |
| `main/` | Starts everything, runs the state machine (sleep, listen, stream, speak) |
| `components/audio_in` | INMP441 microphone (I2S0) |
| `components/audio_out` | PCM5102 DAC + PAM8403 amplifier (I2S1) |
| `components/net` | Wi-Fi + WebSocket client |
| `components/wake` | WakeNet wake word + MPU6050 |
| `components/power` | Deep sleep, CPU clock, audio power switch |
| `components/protocol` | Message format, must match `docs/protocol.md` |

Rule: `main/` decides, components do the work. Components never call each other directly.

## Wiring

See the wiring table in the project plan (section 3). Pins to avoid on the N16R8: 26-37, 19, 20, 43, 44, 0, 3, 45, 46.

## Build

```
idf.py set-target esp32s3
idf.py build flash monitor
```
