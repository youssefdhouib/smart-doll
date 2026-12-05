# Smart Doll

An offline educational voice companion for children aged 6 to 9. The doll asks questions,
listens to the child's spoken answers, checks them and adapts the difficulty.
No internet: speech never leaves the house.

## The three parts

| Part | Folder | Owner | Runs on |
| --- | --- | --- | --- |
| The doll | `firmware/` | Person A | ESP32-S3 + microphone + speaker |
| The brain | `server/`, `ai/` | Person B | The PC (Fog node) |
| The parent app | `app/` | Person C | Android phone |

```
Doll (ESP32-S3)  <-- Wi-Fi WebSocket -->  PC server  <-- BLE -->  Parent app
```

The parts only talk to each other through the formats in [`docs/protocol.md`](docs/protocol.md).
The architecture rules are in [`docs/architecture.md`](docs/architecture.md).

**New here? Start with [`docs/quick-start.md`](docs/quick-start.md), then your list in [`docs/team-tasks.md`](docs/team-tasks.md).**

**Before a child uses the doll:** read [`docs/privacy-and-consent.md`](docs/privacy-and-consent.md) (what is kept, for how long) and get the parent's signed consent note from it. Alerts keep the child's words and a short recording of that sentence for up to 30 days.

## Try the parent app

Start the server (see `server/README.md`), then open `http://<pc-ip>:8000/app/` on a phone on the same Wi-Fi. The 6-digit pairing code is printed in the server window at start-up.

## Other folders

- `benchmarks/`: measurement method, scripts and results tables
- `docs/`: architecture, protocol, specification and plan

## Working together

- Never commit to `main` directly: work on a branch (`server/phase1`, `firmware/mic`, ...) and open a pull request.
- Never commit models, `.env` files or large recordings (see `.gitignore`).
- A change to `docs/protocol.md` needs the agreement of everyone it affects.
