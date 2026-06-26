// JARVIS HUD - Electron main process.
// Owns the window (fullscreen HUD <-> corner orb), local voice I/O, and computer control.
const { app, BrowserWindow, ipcMain, screen, globalShortcut, session } = require('electron');
const path = require('path');
const os = require('os');
const fs = require('fs');
const http = require('http');
const { spawn, execFile, exec } = require('child_process');

const HUD_DIR      = __dirname;
const JARVIS_ROOT  = path.resolve(__dirname, '..');                 // ...\Desktop\Jarvis
const ENGINE       = path.join(JARVIS_ROOT, 'jarvis-build.ps1');    // the build engine
const PS           = path.join(process.env.WINDIR, 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe');

let win = null;
let mode = 'full';     // 'full' | 'mini'
let stt = null;

// ---------------------------------------------------------------- window
function createWindow() {
  const d = screen.getPrimaryDisplay().bounds;
  win = new BrowserWindow({
    x: 0, y: 0, width: d.width, height: d.height,
    frame: false,
    transparent: true,
    resizable: false,
    hasShadow: false,
    backgroundColor: '#00000000',
    skipTaskbar: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      backgroundThrottling: false,
    },
  });
  win.setMenuBarVisibility(false);
  win.loadFile(path.join(__dirname, 'index.html'));
  win.once('ready-to-show', () => { win.show(); win.focus(); });
}

// auto-allow microphone (local, no prompt)
function allowMic() {
  session.defaultSession.setPermissionRequestHandler((wc, perm, cb) => cb(true));
}

// ---------------------------------------------------------------- voice out (neural TTS, free)
const TTS_VOICE = 'en-US-BrianNeural';   // casual, younger-sounding American male
const TTS_RATE  = '+8%';                 // a touch quicker = more energetic/young
const TTS_PITCH = '+12Hz';               // slightly higher = younger
function sapiSpeak(text) {                 // offline fallback if edge-tts/network fails
  execFile(PS, ['-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
    path.join(HUD_DIR, 'speak.ps1'), '-Text', String(text)]);
}
function speak(text) {
  if (!text) return;
  const mp3 = path.join(os.tmpdir(), 'jarvis_tts_' + Date.now() + '.mp3');
  let py;
  try {
    py = spawn('python', ['-m', 'edge_tts', '--voice', TTS_VOICE, '--rate', TTS_RATE,
      '--pitch', TTS_PITCH, '--text', String(text), '--write-media', mp3]);
  } catch (e) { return sapiSpeak(text); }
  py.on('error', () => sapiSpeak(text));
  py.on('close', code => {
    try {
      if (code === 0 && fs.existsSync(mp3)) {
        const b64 = fs.readFileSync(mp3).toString('base64');
        if (win) win.webContents.send('speak-audio', b64);
        fs.unlink(mp3, () => {});
      } else { sapiSpeak(text); }
    } catch (e) { sapiSpeak(text); }
  });
}

// ---------------------------------------------------------------- voice in (STT, local SAPI)
function startSTT() {
  // Vosk (offline, accent-aware) -> far better than Windows System.Speech
  stt = spawn('python', ['-u', path.join(HUD_DIR, 'stt_vosk.py')]);
  let buf = '';
  stt.stdout.on('data', chunk => {
    buf += chunk.toString();
    let i;
    while ((i = buf.indexOf('\n')) >= 0) {
      const line = buf.slice(0, i).trim();
      buf = buf.slice(i + 1);
      if (!line || !win) continue;
      if (line.indexOf('@LVL') === 0) {
        const lvl = parseInt(line.slice(4), 10);
        if (!isNaN(lvl)) win.webContents.send('level', lvl);
      } else {
        console.log('[heard]', line);
        win.webContents.send('heard', line);
      }
    }
  });
  stt.stderr.on('data', d => console.error('[stt] ' + d.toString().trim())); // status/errors -> launch log
  stt.on('close', () => { if (!app.isQuitting) setTimeout(startSTT, 1000); }); // auto-restart
}

// ---------------------------------------------------------------- computer control
const APP_MAP = {
  spotify: 'spotify:', chrome: 'chrome', 'google chrome': 'chrome',
  edge: 'msedge', 'microsoft edge': 'msedge', firefox: 'firefox',
  notepad: 'notepad', calculator: 'calc', calc: 'calc',
  explorer: 'explorer', 'file explorer': 'explorer', files: 'explorer',
  word: 'winword', 'microsoft word': 'winword', 'ms word': 'winword',
  excel: 'excel', 'microsoft excel': 'excel', 'ms excel': 'excel',
  powerpoint: 'powerpnt', 'microsoft powerpoint': 'powerpnt', 'power point': 'powerpnt',
  terminal: 'wt', cmd: 'cmd', 'command prompt': 'cmd',
  code: 'code', vscode: 'code', 'vs code': 'code', 'visual studio code': 'code',
  settings: 'ms-settings:', paint: 'mspaint', 'task manager': 'taskmgr', 'control panel': 'control',
  youtube: 'https://youtube.com', gmail: 'https://mail.google.com',
  whatsapp: 'whatsapp:', discord: 'discord',
};
function openApp(name) {
  const raw = String(name).toLowerCase().trim();
  let target = APP_MAP[raw];                       // exact spoken phrase ("microsoft word")
  if (!target) target = APP_MAP[raw.split(' ')[0]]; // fall back to first word ("word")
  if (!target) target = raw;                        // last resort: launch the phrase as-is
  // voice text is user-controlled -> strip shell metacharacters before it touches `start`
  target = target.replace(/[^a-zA-Z0-9 :/._\-]/g, '').trim();
  if (!target) return;
  exec(`start "" "${target}"`, () => {});
}
function media(action) {
  execFile(PS, ['-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
    path.join(HUD_DIR, 'media.ps1'), '-Action', String(action)]);
}
function buildProject(request) {
  const slug = (String(request).toLowerCase().replace(/[^a-z0-9\s]/g, '').trim()
    .split(/\s+/).slice(0, 4).join('-')) || ('project-' + Date.now());
  spawn(PS, ['-NoExit', '-ExecutionPolicy', 'Bypass', '-File', ENGINE,
    '-Name', slug, '-Request', String(request)], { detached: true, stdio: 'ignore' }).unref();
  return slug;
}

// ---------------------------------------------------------------- brain (local LLM via Ollama, free)
const OLLAMA_MODEL = 'gemma3:4b';
const JARVIS_SYSTEM =
  'You are JARVIS, a loyal, witty AI butler for your master. Reply in ONE short spoken sentence - ' +
  'natural, warm, a little charming. Address him as "Master" sometimes. No emojis, no markdown, no lists.';
function chat(text) {
  const payload = JSON.stringify({
    model: OLLAMA_MODEL, stream: false,
    messages: [{ role: 'system', content: JARVIS_SYSTEM }, { role: 'user', content: String(text) }],
    options: { temperature: 0.6, num_predict: 90 },
  });
  const req = http.request({
    host: '127.0.0.1', port: 11434, path: '/api/chat', method: 'POST',
    headers: { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(payload) },
  }, res => {
    let d = '';
    res.on('data', c => d += c);
    res.on('end', () => {
      let reply = '';
      try { reply = (JSON.parse(d).message.content || '').trim(); } catch (e) {}
      if (win) win.webContents.send('reply', reply || "I'm not sure, Master.");
    });
  });
  req.on('error', () => { if (win) win.webContents.send('reply', 'My brain is still waking up, Master.'); });
  req.write(payload); req.end();
}

// ---------------------------------------------------------------- window modes
function setMode(next) {
  mode = next;
  const d = screen.getPrimaryDisplay().bounds;
  if (mode === 'mini') {
    const s = 190;
    win.setAlwaysOnTop(true, 'screen-saver');
    win.setBounds({ width: s, height: s, x: d.width - s - 22, y: 22 });
  } else {
    win.setAlwaysOnTop(false);
    win.setBounds({ x: 0, y: 0, width: d.width, height: d.height });
    win.focus();
  }
  if (win) win.webContents.send('mode', mode);
}

// ---------------------------------------------------------------- IPC
ipcMain.on('speak', (e, t) => speak(t));
ipcMain.on('open-app', (e, n) => openApp(n));
ipcMain.on('media', (e, a) => media(a));
ipcMain.on('build', (e, r) => { const s = buildProject(r); if (win) win.webContents.send('build-started', s); });
ipcMain.on('chat', (e, t) => chat(t));
ipcMain.on('set-mode', (e, m) => setMode(m));
ipcMain.on('quit', () => { app.isQuitting = true; app.quit(); });

// ---------------------------------------------------------------- lifecycle
app.whenReady().then(() => {
  allowMic();
  createWindow();
  startSTT();
  globalShortcut.register('Alt+J', () => setMode(mode === 'full' ? 'mini' : 'full'));
  globalShortcut.register('Alt+Q', () => { app.isQuitting = true; app.quit(); });
});
app.on('window-all-closed', () => { app.isQuitting = true; if (stt) stt.kill(); app.quit(); });
app.on('will-quit', () => { globalShortcut.unregisterAll(); if (stt) stt.kill(); });
