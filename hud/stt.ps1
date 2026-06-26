# JARVIS speech-to-text: Windows System.Speech, continuous async (offline, free).
# Emits recognized phrases (one per line) + "@LVL <n>" mic levels on stdout.
# Writes a debug log to hud\stt-debug.log so failures are visible.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech

$log = Join-Path $PSScriptRoot 'stt-debug.log'
function Log($m) { try { Add-Content -LiteralPath $log -Value ((Get-Date -Format 'HH:mm:ss') + '  ' + $m) } catch {} }
Set-Content -LiteralPath $log -Value '--- stt start ---' -ErrorAction SilentlyContinue

try {
    $info = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers() | Select-Object -First 1
    if ($info) { $rec = New-Object System.Speech.Recognition.SpeechRecognitionEngine $info.Id }
    else       { $rec = New-Object System.Speech.Recognition.SpeechRecognitionEngine }
    $rec.SetInputToDefaultAudioDevice()
    $rec.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
    Register-ObjectEvent -InputObject $rec -EventName SpeechRecognized -SourceIdentifier SR | Out-Null
    Register-ObjectEvent -InputObject $rec -EventName AudioLevelUpdated -SourceIdentifier AL | Out-Null
    $rec.RecognizeAsync([System.Speech.Recognition.RecognizeMode]::Multiple)
    Log "listening on $($rec.RecognizerInfo.Culture.Name)  recognizer=$($info.Id)"
} catch {
    Log "INIT FAILED: $($_.Exception.Message)"
    [Console]::Error.WriteLine('stt-init-failed')
    exit 1
}

$lastLvl = -100
while ($true) {
    $e = Wait-Event
    try {
        if ($e.SourceIdentifier -eq 'SR') {
            $r = $e.SourceEventArgs.Result
            Log ("REC conf={0:N2} text='{1}'" -f [double]$r.Confidence, $r.Text)
            if ($r.Text -and $r.Confidence -ge 0.15) { [Console]::Out.WriteLine($r.Text); [Console]::Out.Flush() }
        }
        elseif ($e.SourceIdentifier -eq 'AL') {
            $lvl = [int]$e.SourceEventArgs.AudioLevel
            if ([math]::Abs($lvl - $lastLvl) -ge 5) {
                $lastLvl = $lvl
                [Console]::Out.WriteLine('@LVL ' + $lvl); [Console]::Out.Flush()
            }
        }
    } catch { Log "loop err: $($_.Exception.Message)" }
    finally { if ($e) { Remove-Event -EventIdentifier $e.EventIdentifier -ErrorAction SilentlyContinue } }
}
