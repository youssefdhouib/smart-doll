# Parent app API (for Person C)

> **The parent app now exists as a web app.** Open `http://<pc-ip>:8000/app/` on the phone (same Wi-Fi), pair with the 6-digit code from the server window, and use it like an app (browser menu, "Add to Home screen"). It uses exactly the calls below, so a native app can replace it later without changing the server. Source: `server/src/doll_server/web/`.

Everything the parent app needs from the server, over plain HTTP on the local Wi-Fi. Tested end to end against the
real server. The server also documents itself: open `http://<pc-ip>:8000/docs` in a browser to try every call.

## Setup

1. Put the PC and the phone on the same Wi-Fi. Find the PC's IP address (`ipconfig`, the IPv4 address).
2. Allow port **8000** through the Windows Firewall, or the phone cannot connect.
3. Choose a secret in `server/.env`: `PARENT_TOKEN=...` (different from `DOLL_TOKEN`). Start the server.
4. Every call sends the header `Authorization: Bearer <PARENT_TOKEN>`. Without it: `401`.

The doll's token does **not** open these pages, so a stolen doll cannot read the child's progress or change the settings.
Use `http://` on the home Wi-Fi only; there is no encryption yet (see "Limits").

Base address: `http://<pc-ip>:8000/api/v1`

## Calls

| Call | What it returns or does |
| --- | --- |
| `GET /overview` | First screen: today's time and limit, each subject's level, the number and latest worrying alert |
| `GET /progress?days=14` | Level and score per subject, results per day, time per day (`days` 1 to 90) |
| `GET /sessions?days=7` | Minutes and questions per day, oldest first, days without play = 0 |
| `GET /alerts?limit=50` | Things a parent should know about (last 30 days), newest first, with a readable message, the child's sentence and the doll's answer |
| `DELETE /alerts/{id}`, `DELETE /alerts` | Delete one alert, or all of them |
| `GET /settings` | What the doll uses now |
| `PUT /settings` | Change settings. Only the fields you send change. |
| `GET /questions?subject=math` | The question bank (all, or one subject) |
| `POST /questions` | Add a question (checked first, see below) |

### `GET /overview`

```json
{
  "child": "child",
  "doll": {"online": true, "last_seen": "2026-11-27T19:02:11+00:00", "battery_percent": 64},
  "today": {"minutes": 12.5, "questions": 9, "limit_minutes": 30},
  "subjects": [
    {"subject": "math", "level": 3, "rating": 1120, "answered": 14, "average_score": 0.82},
    {"subject": "reading", "level": 2, "rating": 1000, "answered": 0, "average_score": null},
    {"subject": "science", "level": 2, "rating": 1040, "answered": 6, "average_score": 0.58}
  ],
  "alerts": {"count": 1, "latest": {"at": "2026-11-27T18:59:34+00:00", "kind": "stranger", "message": "Mentioned a stranger, or someone asking them to go with them."}}
}
```

- `level` is 1 (easy) to 5 (hard): what the child is being asked now. `rating` is the finer number behind it.
- `average_score`: 1 = right first time, 0.5 = right after a hint, 0 = wrong. `null` = not played yet.
- `limit_minutes`: `null` = no limit.
- `doll`: `online` is true while the doll is connected (a doll that lost its Wi-Fi shows offline within about 40 seconds); `last_seen` is
  UTC or `null` if it never connected; `battery_percent` is the last level the doll reported (kept after it goes offline) or `null`.

### `PUT /settings`

```json
{"subjects": ["math", "science"], "weights": {"math": 60, "science": 40}, "daily_limit_minutes": 30}
```

- `subjects`: which subjects the doll asks (`math`, `reading`, `science`), at least one.
- `weights`: how often each comes (any numbers from 0 to 1000; 60 and 40 means 60 % and 40 %).
- `daily_limit_minutes`: 5 to 480, or `null` to remove the limit. When the limit is reached the doll finishes the question
  it is asking, says goodbye, and does not start again that day.
- A change applies to the **very next question**. Returns the settings now in force.

### `POST /questions`

```json
{"subject": "science", "level": 2, "kind": "word", "text": "What do cows drink?",
 "answers": ["water"], "hint": "It is clear and wet.", "explanation": "Cows drink water."}
```

- `kind`: `"number"` (the child says a number, answers are digits like `"12"`) or `"word"`.
- `answers`: every answer you accept (lower case is applied for you).
- `hint`: said after a first mistake, it must NOT contain the answer.
- `explanation`: said when the answer is revealed, it MUST contain the answer.
- Returns `201` and the saved question. A question that fails the checks returns `422` and every problem at once, for example
  `{"detail": {"problems": ["the hint gives the answer away (water)"]}}`. Show these messages to the parent as they are.
- Other checks: level 1 to 5, text up to 200 characters, no duplicate question, no unsuitable word, and a child who only
  repeats the question must not be marked right.

### `GET /alerts`

```json
[{"id": 7, "at": "2026-11-27T18:59:34+00:00", "kind": "stranger", "message": "Mentioned a stranger, or someone asking them to go with them.",
  "said": "a man in a van said he has puppies", "reply": "Never go with a stranger and never take things from them. Tell a grown-up you trust right now."}]
```

`kind` is `serious`, `stranger`, `bullying`, `feeling`, `isolation` or `secret`. The doll has already told the child to talk to a
grown-up; this is how the grown-up finds out. `said` is what speech recognition heard (it can be wrong) and `reply` what the doll
answered. **Only sentences that raised an alert are stored, never ordinary talk, and each alert is deleted after 30 days.** Older
alerts may have empty `said`/`reply`. Times are UTC (ISO 8601): show them in the phone's time zone.

Each alert also has `has_audio`: `GET /alerts/{id}/audio` returns the child's voice for that alert as a WAV (`404` if there is
none). It is sent with `Cache-Control: no-store`; the app plays it from memory. A recording is deleted with its alert.

`DELETE /alerts/{id}` deletes one alert and its recording (`204`, or `404` if there is no such alert); `DELETE /alerts` deletes all of them and returns
`{"deleted": n}`.

## Errors

| Code | Meaning |
| --- | --- |
| `401` | Missing or wrong parent token |
| `422` | Something sent is not acceptable. For settings and questions the body is `{"detail": {"problems": ["..."]}}`; for a bad query value it is FastAPI's standard list |
| `404` | The server runs without a database (not the normal case) |

## Pairing

Instead of typing the long token, a phone can pair with a short code.

1. The server prints a 6-digit code in its log at start-up (valid 10 minutes, works once). A phone that is already paired can ask for another with `POST /api/v1/pair/code`.
2. The new phone sends `POST /api/v1/pair` with `{"code": "123456", "name": "Mum's phone"}` (no token needed) and receives `{"device_id": 1, "token": "..."}`.
3. The app keeps that token and uses it as `Authorization: Bearer <token>` on every other call, exactly like the server's own `PARENT_TOKEN` (which still works).

A wrong or expired code gives `401`. Five wrong tries cancel the code. `GET /api/v1/devices` lists paired phones (name and dates, never a token); `DELETE /api/v1/devices/{id}` removes one, and its token stops working at once. The server keeps only a hash of each token.

## BLE later

The server's functions live in `server/src/doll_server/parent/service.py` and return plain data. A BLE adapter can expose exactly the
same functions; the data shapes above would be the BLE payloads.

## Limits to know

- One doll and one child (the name set by `TUTOR_CHILD` in `server/.env`).
- No encryption on the local network: use a private Wi-Fi with a password.
- Nothing stops many wrong tokens being tried: it is meant for a home network.
