# Parent app (Person C)

**The parent app is currently a web app, served by the server** from `server/src/doll_server/web/`.
Open `http://<pc-ip>:8000/app/` on a phone on the same Wi-Fi and pair it with the 6-digit code printed in the
server window. It has pairing, home, progress, alerts, settings, questions and phones screens, and can be installed
on a phone (see [`docs/quick-start.md`](../docs/quick-start.md)).

It replaces the first idea, a native Android app (Kotlin + Jetpack Compose) talking BLE to the doll, because everything the
parent needs already works over Wi-Fi through the server, and BLE cannot carry the child's voice anyway.

## What is left for this part

- Try the app on real phones and improve what feels wrong (wording, screens, anything a parent would not understand).
- Grow and check the question bank (`server/data/questions_seed.json`, or add questions in the app: they pass a quality check).
- Optional, only if the team wants it: a native Android app. It would call the same HTTP calls in
  [`docs/parent-api.md`](../docs/parent-api.md); the web app is a working example of every call.
- Optional: BLE for the doll's first Wi-Fi setup (a doll-side feature, see `docs/protocol.md`).
