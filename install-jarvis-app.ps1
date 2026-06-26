<#
  Installs JARVIS as a desktop app: generates a branded icon, creates Desktop +
  Start Menu shortcuts to the launcher, and attempts to pin to the taskbar.
  Re-runnable (overwrites). Run once.
#>
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing

$root     = $PSScriptRoot
$launcher = Join-Path $root 'start-jarvis.ps1'   # launches the Electron HUD
$assets   = Join-Path $root 'assets'
$ico      = Join-Path $assets 'jarvis.ico'
New-Item -ItemType Directory -Path $assets -Force | Out-Null

# ---- 1. generate arc-reactor icon (256px PNG wrapped in a valid .ico) ----
$sz  = 256
$bmp = New-Object System.Drawing.Bitmap($sz, $sz)
$g   = [System.Drawing.Graphics]::FromImage($bmp)
$g.SmoothingMode = 'AntiAlias'
$g.Clear([System.Drawing.Color]::Transparent)
$g.FillEllipse((New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::FromArgb(255,10,14,20))), 6,6,244,244)
$g.DrawEllipse((New-Object System.Drawing.Pen ([System.Drawing.Color]::FromArgb(255,64,224,255)), 11), 18,18,220,220)
$g.DrawEllipse((New-Object System.Drawing.Pen ([System.Drawing.Color]::FromArgb(150,64,224,255)), 4),  58,58,140,140)
$fnt = New-Object System.Drawing.Font('Segoe UI', 120, [System.Drawing.FontStyle]::Bold)
$fmt = New-Object System.Drawing.StringFormat; $fmt.Alignment = 'Center'; $fmt.LineAlignment = 'Center'
$g.DrawString('J', $fnt, (New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::FromArgb(255,64,224,255))), (New-Object System.Drawing.RectangleF(0,4,256,256)), $fmt)
$g.Dispose()

$ms = New-Object System.IO.MemoryStream
$bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Png)
$png = $ms.ToArray(); $ms.Dispose(); $bmp.Dispose()

$fs = [System.IO.File]::Create($ico)
$bw = New-Object System.IO.BinaryWriter($fs)
$bw.Write([uint16]0); $bw.Write([uint16]1); $bw.Write([uint16]1)          # ICONDIR: reserved, type=icon, count=1
$bw.Write([byte]0); $bw.Write([byte]0); $bw.Write([byte]0); $bw.Write([byte]0)  # w=256(0), h=256(0), colors, reserved
$bw.Write([uint16]1); $bw.Write([uint16]32)                                # planes, bpp
$bw.Write([uint32]$png.Length); $bw.Write([uint32]22)                      # size, offset
$bw.Write($png); $bw.Flush(); $fs.Close()
Write-Host "icon  -> $ico" -ForegroundColor Green

# ---- 2. shortcuts (Desktop + Start Menu) ----
$shell = New-Object -ComObject WScript.Shell
$targets = @(
    (Join-Path ([Environment]::GetFolderPath('Desktop')) 'JARVIS.lnk'),
    (Join-Path ([Environment]::GetFolderPath('Programs')) 'JARVIS.lnk')
)
foreach ($lnkPath in $targets) {
    $lnk = $shell.CreateShortcut($lnkPath)
    $lnk.TargetPath       = (Join-Path $env:WINDIR 'System32\WindowsPowerShell\v1.0\powershell.exe')
    $lnk.Arguments        = "-WindowStyle Hidden -ExecutionPolicy Bypass -File `"$launcher`""
    $lnk.WorkingDirectory = $root
    $lnk.IconLocation     = "$ico,0"
    $lnk.Description       = 'JARVIS - your local AI assistant'
    $lnk.WindowStyle      = 7   # minimized (hides the powershell host)
    $lnk.Save()
    Write-Host "link  -> $lnkPath" -ForegroundColor Green
}

# ---- 3. attempt taskbar pin (best-effort; Win11 usually blocks this) ----
$desktopLnk = $targets[0]
$pinResult = 'manual'
try {
    $sh   = New-Object -ComObject Shell.Application
    $dir  = $sh.Namespace((Split-Path $desktopLnk))
    $item = $dir.ParseName((Split-Path $desktopLnk -Leaf))
    $verb = $item.Verbs() | Where-Object { ($_.Name -replace '&','') -match 'taskbar' -and $_.Name -match 'Pin|pin' } | Select-Object -First 1
    if ($verb) { $verb.DoIt(); $pinResult = 'pinned' }
} catch { $pinResult = 'manual' }

Write-Host ''
if ($pinResult -eq 'pinned') {
    Write-Host 'TASKBAR: pinned automatically.' -ForegroundColor Cyan
} else {
    Write-Host 'TASKBAR: auto-pin blocked by Windows (expected on Win11).' -ForegroundColor Yellow
    Write-Host '         -> Right-click the JARVIS icon on your Desktop and choose "Pin to taskbar".' -ForegroundColor Yellow
}
Write-Host ''
Write-Host 'Done. JARVIS is on your Desktop and Start Menu. Double-click it to open the launcher.' -ForegroundColor Green
