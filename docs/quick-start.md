# Quick start (for the team)

How to run the PC server and open the parent app on a phone. About 10 minutes, once.

## 1. Install (once)

You need Windows, Python 3.11 or newer, and [Ollama](https://ollama.com) installed and running.

```powershell
cd server
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
copy .env.example .env
python scripts/download_models.py pc        # about 3 GB; use "small" for the lighter set
ollama pull qwen2.5:3b                      # the language model ("pc" profile)
```

Open `server\.env` and change `DOLL_TOKEN` and `PARENT_TOKEN` to your own secret words. They are never committed.

## 2. Start the server

Easiest: `powershell -ExecutionPolicy Bypass -File server\start-server.ps1`. It makes `.env` with random secret tokens the first time, checks Ollama and the firewall, prints the address to type on the phone, and starts the server. (`-Check` only checks.) The manual way:

```powershell
cd server
.venv\Scripts\python.exe -m uvicorn doll_server.main:create_app --factory --host 0.0.0.0 --port 8000
```

When it is ready the window shows **Parent app pairing code: 123456**. Keep the window open. Check it from the PC: `http://localhost:8000/health`.

## 3. Open the parent app on a phone

1. Phone and PC on the **same Wi-Fi** (a private network; a "guest" Wi-Fi that isolates devices will not work).
2. Find the PC's address: `ipconfig` and read the IPv4 address (for example `192.168.1.23`).
3. Allow the port once, in PowerShell **as administrator**:
   `New-NetFirewallRule -DisplayName "Smart Doll server" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow -Profile Private`
4. On the phone open `http://192.168.1.23:8000/app/`, type the 6-digit code, tap **Pair this phone**.
5. Optional: browser menu, **Add to Home screen**.

The code lasts 10 minutes and works once. Restart the server for a new one, or ask for one from a paired phone (More, Phones).

## 4. For the doll (Person A)

The doll connects to `ws://<pc-ip>:8000/ws?token=<DOLL_TOKEN>`. Messages and rules: [`protocol.md`](protocol.md). To test without hardware, act as the doll:
`python server/tests/test_client.py server/tests/samples/q01.wav --token <DOLL_TOKEN>`.

### Talking to the doll (`TUTOR_MODE=talk_first`, the default)

After "Hey Jarvis" the doll asks "Do you want to talk, or play a question game?". Just talk to it normally. Say **"let's play"**, **"quiz me"** or **"ask me a question"** to start the questions (the doll also offers every 3 turns: say "yes" or "no"). Say **"let's talk"** to go back to talking, **"stop"** or **"bye"** to end. `TUTOR_MODE=tutor` in `server/.env` starts the questions straight away like before.

## 5. For the app (Person C)

The calls are in [`parent-api.md`](parent-api.md); live documentation at `http://<pc-ip>:8000/docs`. The web app in `server/src/doll_server/web/` is the working example.

## Tests

```powershell
cd server
pytest                    # fast, no models needed
pytest -m integration     # real models, needs Ollama
```

## Problems

| Symptom | Likely cause |
| --- | --- |
| The phone cannot open the page | Firewall rule missing, or the Wi-Fi is marked "Public" (set it to Private), or a guest network |
| "Wrong or expired code" | Code older than 10 minutes or already used: restart the server |
| First answer is slow | The model is loading; the server warms up at start, wait for the code to appear |
| `No Python at ...` | The virtual environment was made by another program: recreate it with `py -3.11 -m venv .venv` |

## Install the parent app on the phone (Android Chrome)

The page carries an app icon and a manifest. Chrome only shows the real **Install app** button on a secure address (https or localhost). Your home address `http://192.168.1.79:8000` is plain http, so do this once on the phone:

1. In Chrome open `chrome://flags/#unsafely-treat-insecure-origin-as-secure`.
2. Type `http://192.168.1.79:8000` (your PC's address) in the box, set it to **Enabled**, tap **Relaunch**.
3. Open `http://192.168.1.79:8000/app/`, then the menu (three dots), **Install app**. It gets its own icon and opens full screen.

Without the flag, the menu still offers **Add to Home screen**: same icon, but it opens inside Chrome. If the PC's address changes (a new router lease), repeat step 2 with the new one. iPhone: Safari, Share, **Add to Home Screen** works without any flag.

## Debug screen: hear yourself, see what the AI heard, and where the delay goes

Start the server with the debug screen on (for testing with **your own voice only**, never a child's):

```powershell
powershell -ExecutionPolicy Bypass -File server\start-server.ps1 -DebugTrace
```

Then in the app: **More, Live Pipeline Debug**. For every turn you can replay what the microphone sent, read what Whisper heard and what the doll answered, and play the reply. The **Latency** panel adds up the delay from your last word to the first sound: the wait for silence (`VAD_END_SILENCE_MS`, 700 ms), Whisper, the AI's first words, and Piper's first audio, and says which part to tune. It is off by default because it keeps the last turns (words and audio) in memory; nothing is ever written to disk.
