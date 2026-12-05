"""Print a new parent-app pairing code (valid 10 minutes, works once) without restarting the server.

    server\\.venv\\Scripts\\python.exe server\\scripts\\new_pairing_code.py

Reads PARENT_TOKEN from server/.env (never printed) and asks the running server on this PC.
"""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path

ENV = Path(__file__).resolve().parents[1] / ".env"
token = next(
    (line.split("=", 1)[1].strip().strip('"').strip("'") for line in ENV.read_text(encoding="utf-8").splitlines() if line.startswith("PARENT_TOKEN=")),
    None,
)
if not token:
    raise SystemExit("PARENT_TOKEN is not set in server/.env")
request = urllib.request.Request(
    "http://localhost:8000/api/v1/pair/code", method="POST", headers={"Authorization": f"Bearer {token}"}
)
try:
    with urllib.request.urlopen(request, timeout=10) as response:
        code = json.load(response)["code"]
except OSError as error:
    raise SystemExit(f"Could not reach the server on this PC: {error}") from None
print(f"\n  Pairing code: {code}  (valid 10 minutes, works once)\n  On the phone: http://192.168.1.19:8000/app/\n")
