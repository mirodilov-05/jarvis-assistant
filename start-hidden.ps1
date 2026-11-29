# Starts Jarvis in the background via its supervisor (auto-restart, low priority).
#   start-hidden.ps1        -> background only (Windows logon; Jarvis greets you)
#   start-hidden.ps1 -App   -> also open the Jarvis window
# The window is opened only once the server answers: a click during a restart waits for Jarvis instead of doing nothing.
param([switch]$App)
$ErrorActionPreference = 'SilentlyContinue'
$root = $PSScriptRoot
$py = Join-Path $root '.venv\Scripts\pythonw.exe'

function Test-Jarvis {
    try { return (Invoke-WebRequest -Uri 'http://127.0.0.1:50778/api/state?lite=1' -UseBasicParsing -TimeoutSec 2).StatusCode -eq 200 } catch { return $false }
}
function Open-Window {
    Start-Process $py -ArgumentList "`"$root\assistant.py`"", '--app' -WorkingDirectory $root
}

if (Test-Jarvis) {
    if ($App) { Open-Window }
    exit
}
# not answering: start the supervisor (if one is already running, e.g. during a restart, the new one just exits)
Start-Process -FilePath $py -ArgumentList @("`"$root\supervisor.py`"") -WorkingDirectory $root
if ($App) {
    for ($i = 0; $i -lt 120; $i++) {
        Start-Sleep -Milliseconds 500
        if (Test-Jarvis) { Open-Window; break }
    }
}
