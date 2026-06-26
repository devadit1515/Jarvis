<#
  Jarvis project builder - ENGINE v1
  The core of Feature 2 (voice-driven "build & do"). Voice + HUD wrap this later;
  for now you call it directly. Same engine either way.

  Usage:
    .\jarvis-build.ps1 -Name "snake-game" -Request "a playable snake game in one html file"
    .\jarvis-build.ps1 weather-cli "a python CLI that prints the weather for a city"

  What it does: makes a folder on your OneDrive Desktop, points Claude Code
  (Opus 4.8 @ xhigh, on your Max plan) at it, builds the project hands-free,
  then shows you the result - no VS Code needed.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory, Position = 0)] [string]   $Name,
    [Parameter(Mandatory, Position = 1, ValueFromRemainingArguments)] [string[]] $Request
)

# ---- Config (set once, change here) -------------------------------
$Root   = 'C:\Users\devad\OneDrive\Desktop'   # where every project folder is made
$Model  = 'opus'                              # 'opus' = latest Opus (4.8)
$Effort = 'xhigh'                             # extra-high reasoning effort
# -------------------------------------------------------------------

$ErrorActionPreference = 'Stop'

$prompt = ($Request -join ' ').Trim()
if (-not $prompt) { throw 'No build request given.' }

# sanitize folder name, refuse to clobber a non-empty folder
$safe = ($Name -replace '[<>:"/\\|?*]', '-').Trim()
$proj = Join-Path $Root $safe
if (Test-Path $proj) {
    if (Get-ChildItem -Force $proj -ErrorAction SilentlyContinue) {
        throw "Folder already exists and is not empty: $proj"
    }
} else {
    New-Item -ItemType Directory -Path $proj | Out-Null
}

# bake model + effort into PROJECT-scoped settings, so `claude -p` picks them up
# automatically (avoids the PS 5.1 --settings inline-JSON quoting bug, and persists
# for any future claude run in this folder).
$dotClaude = Join-Path $proj '.claude'
New-Item -ItemType Directory -Path $dotClaude -Force | Out-Null
[ordered]@{ model = $Model; effortLevel = $Effort } | ConvertTo-Json |
    Set-Content -Path (Join-Path $dotClaude 'settings.json') -Encoding utf8

Write-Host ''
Write-Host '  JARVIS  --  build' -ForegroundColor Cyan
Write-Host "  folder : $proj"
Write-Host "  model  : $Model  (effort: $Effort, on Max plan - no API cost)"
Write-Host "  task   : $prompt"
Write-Host ''
Write-Host '  Working... Opus 4.8 @ xhigh. Live progress:' -ForegroundColor DarkGray
Write-Host ''

Push-Location $proj
try {
    # ponytail: --dangerously-skip-permissions = fully hands-free in a FRESH EMPTY
    #   folder (low blast radius) and lets builds run npm/pip without hanging on a
    #   prompt. Ceiling: it bypasses ALL checks; upgrade path is scoped --allowedTools
    #   plus a confirm gate for destructive ops once the HUD can ask.
    # stream-json (not text) so progress shows live instead of buffering to the end.
    claude -p --model $Model --dangerously-skip-permissions --verbose `
        --output-format stream-json `
        --append-system-prompt 'Build the requested project in the current working directory. Create real, runnable files (no placeholders). When finished, give a short summary of what you made and the exact command to run or open it.' `
        $prompt |
        ForEach-Object {
            try { $o = $_ | ConvertFrom-Json -ErrorAction Stop } catch { return }
            if ($o.type -eq 'assistant') {
                foreach ($b in $o.message.content) {
                    if ($b.type -eq 'text' -and $b.text.Trim()) { Write-Host $b.text }
                    elseif ($b.type -eq 'tool_use') {
                        $act = switch ($b.name) {
                            'Write' { 'write   ' + $b.input.file_path }
                            'Edit'  { 'edit    ' + $b.input.file_path }
                            'Read'  { 'read    ' + $b.input.file_path }
                            'Bash'  { 'run     ' + $b.input.command }
                            default { $b.name }
                        }
                        Write-Host ('   > ' + $act) -ForegroundColor DarkCyan
                    }
                }
            }
            elseif ($o.type -eq 'result' -and $o.result) {
                Write-Host ''
                Write-Host $o.result -ForegroundColor Green
            }
        }
}
finally {
    Pop-Location
}

Write-Host ''
Write-Host "  Done. Files in $proj :" -ForegroundColor Green
Get-ChildItem -Recurse -File $proj |
    Where-Object { $_.FullName -notmatch '\\\.claude\\' -and $_.FullName -notmatch '\\node_modules\\' } |
    ForEach-Object { Write-Host ('   ' + $_.FullName.Substring($proj.Length + 1)) }
Write-Host ''

# "show me the output without opening VS Code" - pop the folder open
Start-Process explorer.exe $proj
