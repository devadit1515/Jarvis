# JARVIS media/volume control via virtual key taps (works with Spotify, browsers, etc.)
param([Parameter(Mandatory)] [string] $Action)
Add-Type @"
using System; using System.Runtime.InteropServices;
public class JK { [DllImport("user32.dll")] public static extern void keybd_event(byte k, byte s, uint f, UIntPtr e); }
"@
function Tap([byte]$code) {
    [JK]::keybd_event($code, 0, 0, [UIntPtr]::Zero)   # down
    [JK]::keybd_event($code, 0, 2, [UIntPtr]::Zero)   # up
}
switch ($Action) {
    'playpause' { Tap 0xB3 }  # VK_MEDIA_PLAY_PAUSE
    'next'      { Tap 0xB0 }  # VK_MEDIA_NEXT_TRACK
    'prev'      { Tap 0xB1 }  # VK_MEDIA_PREV_TRACK
    'volup'     { Tap 0xAF }  # VK_VOLUME_UP
    'voldown'   { Tap 0xAE }  # VK_VOLUME_DOWN
    'mute'      { Tap 0xAD }  # VK_VOLUME_MUTE
}
