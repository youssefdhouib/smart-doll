# Materials and tools

Everything used or planned by the whole team, for the "materials and methods" chapter of the report.
**Each person keeps their own section up to date** (Person A: the doll hardware, Person B: the PC and
software, Person C: the app and the phone). Update it whenever something is bought, changed or measured.

## Hardware: the doll (Person A)

| Part | Role | Status |
| --- | --- | --- |
| ESP32-S3 development board, module S3-N16R8 (16 MB flash, 8 MB octal PSRAM, Wi-Fi, BLE) | Main controller of the doll | Owned |
| INMP441 digital MEMS microphone (I2S) | Records the child's voice | Owned |
| GY-PCM5102 I2S DAC module (32-bit) | Turns digital audio into an analog signal | Owned |
| PAM8403 mini amplifier board | Drives the speaker (5 V, up to 3 W) | Owned |
| Speaker, 4 or 8 ohm, 2 to 3 W | The doll's voice | To buy |
| Push button and status LEDs | Talk button (Phase 1), listening/thinking/speaking lights | To buy |
| MPU6050 six-axis IMU | Wake on shake or hug (Phase 4) | To buy |
| 18650 Li-ion cell with TP4056 protected charger | Battery power (Phase 4) | To buy |
| MT3608 boost module (to 5 V) | Power for the amplifier (Phase 4) | To buy |
| P-channel MOSFET or load switch | Cuts power to the audio parts while sleeping (Phase 4) | To buy |
| INA219 current sensor | Measures current for the battery-life benchmark (Phase 4) | To buy |
| One or two SG90 micro servos | Gestures (bonus phase) | To buy |

Wiring and pin choices: see the project plan, section 3 (pins to avoid on the N16R8: 26 to 37, 19, 20, 43, 44, 0, 3, 45, 46).

## Hardware: the PC used as the Fog node (Person B)

The PC replaces the Raspberry Pi for the prototype (no budget for a Pi). All benchmark numbers must quote this machine.

| Item | Value |
| --- | --- |
| Processor | Intel Core i5-11400H (11th generation), 2.70 GHz |
| Memory | 15.7 GB RAM |
| Graphics | NVIDIA GeForce RTX 3050 Laptop, 4 GB |
| Operating system | Windows 11 Pro |

## Software and models (Person B)

| Item | Version | Role |
| --- | --- | --- |
| Python | 3.11.18 | Server language |
| FastAPI / uvicorn | 0.165 / 0.54 | HTTP and WebSocket server |
| faster-whisper (CTranslate2) | 1.2.1 (4.9.1) | Speech to text, CPU, int8 |
| Whisper models | tiny.en (small profile), base.en (PC profile) | Speech recognition |
| Ollama | local server | Runs the language model |
| Qwen 2.5 Instruct | 0.5B (small profile), 3B (PC profile), 4-bit | Phrases the doll's answers |
| piper-tts (onnxruntime) | 1.8.0 (1.32) | Natural voice |
| Piper voices | en_US-lessac-low (16 kHz), en_US-lessac-medium (22.05 kHz) | Text to speech |
| numpy | 2.4 | Audio maths |
| pydantic-settings | 2.16 | Configuration |
| rapidfuzz | 3.14 | Fuzzy answer matching (Phase 3) |
| pytest / ruff | 9.2 / 0.17 | Tests and code quality |
| Git | 2.55 | Version control (local; GitHub later) |

## Parent app (Person C), to fill in

| Item | Version | Role |
| --- | --- | --- |
| Android phone (model, Android version, Bluetooth version) | | Runs the parent app and the BLE link |
| Android Studio, Kotlin, Jetpack Compose | | App development |
| Text recognition library (optional, for scanning worksheets) | | Offline OCR |

## Planned (not yet used)

ESP-IDF and ESP-SR WakeNet (wake word, Person A); SQLite (question bank and progress); Google Colab with
PEFT/LoRA (optional fine-tuning of Qwen 0.5B); Kotlin, Jetpack Compose and Android BLE (parent app, Person C).

## Test data

20 repeatable questions generated with Piper (`server/scripts/make_samples.py`, files `server/tests/samples/q01.wav` to `q20.wav`).
Synthetic adult voice: results on real children's voices are measured in the final phase.
