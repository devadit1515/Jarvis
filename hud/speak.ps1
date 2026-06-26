# JARVIS text-to-speech: Windows System.Speech (offline, free).
# Picks a US English voice and uses SSML for a brighter, younger, more human tone.
param([Parameter(Mandatory)] [string] $Text)
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.Volume = 100

# prefer a US English voice; younger-sounding first
$prefer = @('Microsoft Mark', 'Microsoft David Desktop', 'Microsoft Zira Desktop', 'Microsoft David', 'Microsoft Zira')
$names = $s.GetInstalledVoices() | Where-Object { $_.Enabled } | ForEach-Object { $_.VoiceInfo.Name }
$chosen = $null
foreach ($p in $prefer) { if ($names -contains $p) { $chosen = $p; break } }
if (-not $chosen) {
    $us = $s.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -like 'en-US*' } | Select-Object -First 1
    if ($us) { $chosen = $us.VoiceInfo.Name }
}
if ($chosen) { try { $s.SelectVoice($chosen) } catch {} }

# SSML prosody: a touch higher pitch + natural pace => younger / more human
$esc = [System.Security.SecurityElement]::Escape($Text)
$ssml = "<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='en-US'><prosody pitch='+10%' rate='3%'>$esc</prosody></speak>"
try { $s.SpeakSsml($ssml) } catch { $s.Speak($Text) }
$s.Dispose()
