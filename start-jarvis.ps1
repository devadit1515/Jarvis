# Launches the JARVIS HUD (Electron) as a real desktop app. Shortcut runs this hidden.
$hud = Join-Path $PSScriptRoot 'hud'
Set-Location $hud
# VSCode/Claude set ELECTRON_RUN_AS_NODE=1, which makes Electron boot as plain Node
# (the electron API comes back undefined). Scrub it so we launch a real desktop app.
Remove-Item Env:ELECTRON_RUN_AS_NODE -ErrorAction SilentlyContinue

# ensure the local LLM brain (Ollama) is running before the HUD needs it
$ollama = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'
$listening = Get-NetTCPConnection -LocalPort 11434 -State Listen -ErrorAction SilentlyContinue
if ((Test-Path $ollama) -and -not $listening) {
    Start-Process -FilePath $ollama -ArgumentList 'serve' -WindowStyle Hidden
    Start-Sleep -Seconds 2
}

# call the electron binary directly (more robust than `npm start` in some shells)
& (Join-Path $hud 'node_modules\.bin\electron.cmd') '.'
