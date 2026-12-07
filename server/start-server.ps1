<#
  Starts the Smart Doll server and tells you what to type on the phone.
  Run it from anywhere:   powershell -ExecutionPolicy Bypass -File server\start-server.ps1
  Only check, do not start: add  -Check
#>
param([switch]$Check, [switch]$DebugTrace, [switch]$PcSpeaker, [double]$Effect = -1, [int]$Port = 8000)
# -DebugTrace : turns on the app's Debug screen (live transcript, replay of your voice, timings) for this run only.
# -PcSpeaker  : the doll's replies also play on this PC's speakers (demo fallback when the doll's speaker fails).
# -Effect 0.5 : with -PcSpeaker, how much it sounds like a small toy speaker (0 = clean PC voice, 1 = strong; default 0.5).

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$problems = @()

# 1. Python environment
if (-not (Test-Path $python)) { $problems += "No virtual environment. Run: py -3.11 -m venv .venv ; .venv\Scripts\Activate.ps1 ; pip install -e `".[dev]`"" }

# 2. Settings file with your own secrets
if (-not (Test-Path ".env")) {
    function New-Secret { -join ((48..57) + (97..122) | Get-Random -Count 24 | ForEach-Object { [char]$_ }) }
    $text = (Get-Content ".env.example" -Raw) -replace "(?m)^DOLL_TOKEN=.*$", "DOLL_TOKEN=$(New-Secret)" -replace "(?m)^PARENT_TOKEN=.*$", "PARENT_TOKEN=$(New-Secret)"
    Set-Content ".env" $text -Encoding utf8
    Write-Host "Made server\.env with new random secret tokens. DOLL_TOKEN is what Person A's doll must use; it is in that file (never committed)." -ForegroundColor Green
}
$env_text = Get-Content ".env" -Raw
if ($env_text -match "(?m)^\s*DOLL_TOKEN\s*=\s*change-me\s*$" -or $env_text -match "(?m)^\s*PARENT_TOKEN\s*=\s*change-me-parent\s*$") {
    Write-Host "Warning: DOLL_TOKEN or PARENT_TOKEN in .env still has the default value. Change them before the doll or a phone connects." -ForegroundColor Yellow
}

# 3. Ollama (the language model)
try { Invoke-WebRequest -UseBasicParsing "http://127.0.0.1:11434/api/tags" -TimeoutSec 3 | Out-Null }
catch { $problems += "Ollama is not running. Start the Ollama app, then run this again." }

# 4. The address to type on the phone
$ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -match '^(192\.168\.|10\.|172\.(1[6-9]|2\d|3[01])\.)' -and $_.InterfaceAlias -notmatch 'vEthernet|VirtualBox|VMware|Loopback|WSL' }
$address = ($ips | Select-Object -First 1).IPAddress

# 5. Firewall: other devices (the phone, the doll) must be allowed in
$rule = Get-NetFirewallRule -DisplayName "Smart Doll server" -ErrorAction SilentlyContinue
if (-not $rule) {
    $fix = "New-NetFirewallRule -DisplayName `"Smart Doll server`" -Direction Inbound -Protocol TCP -LocalPort $Port -Action Allow -Profile Private"
    Write-Host "`nThe phone cannot connect yet: Windows blocks it. Once, in PowerShell as administrator, run:" -ForegroundColor Yellow
    Write-Host "  $fix`n"
}
$profiles = Get-NetConnectionProfile -ErrorAction SilentlyContinue | Where-Object { $_.NetworkCategory -eq "Public" }
if ($profiles) { Write-Host "Your network '$($profiles[0].Name)' is marked Public: set it to Private in Windows Wi-Fi settings, or the firewall rule will not apply.`n" -ForegroundColor Yellow }

if ($problems.Count) { $problems | ForEach-Object { Write-Host "Problem: $_" -ForegroundColor Red }; exit 1 }

Write-Host "On the phone (same Wi-Fi), open:  http://${address}:$Port/app/" -ForegroundColor Green
Write-Host "Then type the pairing code that appears below once the server is ready.`n"
if ($Check) { Write-Host "Check finished, server not started."; exit 0 }

if ($DebugTrace) { $env:DEBUG_TRACE = "true"; Write-Host "Debug screen is ON for this run. Use your own voice only, never a child's.`n" -ForegroundColor Yellow }
if ($PcSpeaker -and $Effect -ge 0) { $env:PC_SPEAKER_EFFECT = "$Effect" }
if ($PcSpeaker) { $env:PC_SPEAKER = "true"; Write-Host "PC speaker is ON: the doll's replies also play on this PC.`n" -ForegroundColor Yellow }
& $python -m uvicorn doll_server.main:create_app --factory --host 0.0.0.0 --port $Port
