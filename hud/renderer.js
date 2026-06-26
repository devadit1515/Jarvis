// JARVIS renderer: voice-orb (WebGL), reactivity, voice state, command wiring.

const body       = document.body;
const statusText = document.getElementById('statusText');
const subtitle   = document.getElementById('subtitle');

let state = 'idle';        // idle | listening | speaking | thinking
let amp   = 0;             // current orb amplitude 0..1
let ampTarget = 0;         // driven by the recognizer's mic level

const LABELS = { idle: 'Listening', listening: 'Listening', speaking: 'Speaking', thinking: 'Working' };
function setState(s, label) { state = s; body.dataset.state = s; statusText.textContent = label || LABELS[s]; }
function escapeHtml(s) { return s.replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }

function say(text) {
  subtitle.innerHTML = '<span class="jv">' + escapeHtml(text) + '</span>';
  setState('speaking');
  window.jarvis.speak(text);
  clearTimeout(say._t);            // safety: revert if audio playback never signals 'ended'
  say._t = setTimeout(() => { if (state === 'speaking') setState('listening'); }, Math.min(10000, 2000 + text.length * 90));
}
function showHeard(text) { subtitle.innerHTML = '<span class="me">&ldquo;' + escapeHtml(text) + '&rdquo;</span>'; }

// ---- command wiring ----
window.jarvis.onHeard((text) => {
  showHeard(text);
  Jarvis.handle(text, {
    say, setState,
    openApp: (n) => window.jarvis.openApp(n),
    media:   (a) => window.jarvis.media(a),
    build:   (r) => window.jarvis.build(r),
    chat:    (q) => window.jarvis.chat(q),
    setMode: (m) => window.jarvis.setMode(m),
    quit:    ()  => window.jarvis.quit(),
  });
});
window.jarvis.onMode((m) => { body.className = m; });
window.jarvis.onReply((r) => say(r));   // LLM brain reply -> show + speak

// window controls (close / minimize buttons)
const _closeBtn = document.getElementById('closeBtn');
const _minBtn = document.getElementById('minBtn');
if (_closeBtn) _closeBtn.addEventListener('click', () => window.jarvis.quit());
if (_minBtn) _minBtn.addEventListener('click', () => window.jarvis.setMode('mini'));

// mic level from the speech recognizer (single mic owner) -> orb reactivity
window.jarvis.onLevel((lvl) => { ampTarget = Math.min(1, lvl / 45); });

// neural TTS audio (mp3 as base64 data URI) -> play, drive 'speaking' state
let ttsAudio = null;
window.jarvis.onSpeakAudio((b64) => {
  try { if (ttsAudio) ttsAudio.pause(); } catch (e) {}
  ttsAudio = new Audio('data:audio/mpeg;base64,' + b64);
  const done = () => { if (state === 'speaking') setState('listening'); };
  ttsAudio.onended = done;
  ttsAudio.onerror = done;
  ttsAudio.play().catch(done);
});

// safety / quick controls: Esc -> shrink to corner, Alt+F4 always closes the window
window.addEventListener('keydown', (e) => { if (e.key === 'Escape') window.jarvis.setMode('mini'); });

// click the orb (mini mode) to expand
document.getElementById('orb').addEventListener('click', () => {
  if (body.classList.contains('mini')) window.jarvis.setMode('full');
});

// ---- WebGL orb ----
const canvas = document.getElementById('orb');
const gl = canvas.getContext('webgl', { premultipliedAlpha: false, alpha: true, antialias: true });

function resize() {
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = Math.floor(innerWidth * dpr);
  canvas.height = Math.floor(innerHeight * dpr);
  canvas.style.width = innerWidth + 'px';
  canvas.style.height = innerHeight + 'px';
  if (gl) gl.viewport(0, 0, canvas.width, canvas.height);
}
window.addEventListener('resize', resize);
resize();

const VSRC = 'attribute vec2 p; void main(){ gl_Position = vec4(p, 0.0, 1.0); }';

// small, DEFINED orb: crisp shaded sphere + bright rim + specular + tilted orbital ring.
const FSRC = `
precision highp float;
uniform vec2 uRes; uniform float uTime; uniform float uAmp; uniform float uState;

float hash(vec3 p){ p = fract(p*0.3183099 + 0.1); p *= 17.0; return fract(p.x*p.y*p.z*(p.x+p.y+p.z)); }
float noise(vec3 x){
  vec3 i = floor(x); vec3 f = fract(x); f = f*f*(3.0-2.0*f);
  return mix(mix(mix(hash(i+vec3(0,0,0)),hash(i+vec3(1,0,0)),f.x),
                 mix(hash(i+vec3(0,1,0)),hash(i+vec3(1,1,0)),f.x),f.y),
             mix(mix(hash(i+vec3(0,0,1)),hash(i+vec3(1,0,1)),f.x),
                 mix(hash(i+vec3(0,1,1)),hash(i+vec3(1,1,1)),f.x),f.y), f.z);
}
float fbm(vec3 p){ float v=0.0, a=0.5; for(int i=0;i<4;i++){ v+=a*noise(p); p*=2.03; a*=0.5; } return v; }

void main(){
  vec2 uv = (gl_FragCoord.xy - 0.5*uRes.xy) / uRes.y;
  float t = uTime * 0.5;
  float amp = clamp(uAmp, 0.0, 1.0);
  float r = length(uv);

  float R = 0.085 + 0.005*sin(uTime*1.7) + 0.028*amp;
  vec3 dir = normalize(vec3(uv, 0.0001));
  float n = fbm(dir*5.5 + vec3(0.0, 0.0, t*1.3));
  float surf = R + (0.005 + 0.016*amp) * (n - 0.5);
  float edge = smoothstep(surf + 0.0035, surf - 0.0035, r);
  float z = sqrt(max(0.0, surf*surf - r*r));
  vec3 N = normalize(vec3(uv, z + 0.0001));
  vec3 L = normalize(vec3(0.35, 0.5, 0.8));
  float diff = clamp(dot(N, L), 0.0, 1.0);
  float fres = pow(1.0 - clamp(N.z, 0.0, 1.0), 2.0);

  vec3 cyan = vec3(0.35, 0.90, 1.0);
  vec3 gold = vec3(1.0, 0.80, 0.36);
  vec3 violet = vec3(0.66, 0.46, 1.0);
  vec3 c = cyan;
  if (uState > 1.5 && uState < 2.5) c = gold;
  if (uState > 2.5)                 c = violet;

  vec3 sphere = c * (diff*0.45 + 0.5) * edge;
  sphere += c * fres * 1.5 * edge;
  sphere += vec3(1.0) * pow(diff, 10.0) * edge * 0.7;
  sphere += c * fbm(N*5.0 + vec3(t*1.5)) * edge * 0.25 * (0.4 + amp);

  vec2 rv = uv; rv.y *= 2.7;
  float rr = length(rv);
  float ringR = R * 1.95;
  float ring = smoothstep(0.009, 0.0, abs(rr - ringR));
  ring *= 1.0 - edge;
  vec3 ringCol = mix(c, gold, 0.4) * ring * (0.85 + 0.5*amp);

  float glow = exp(-max(0.0, r - surf) * 20.0) * (0.45 + 0.55*amp);
  vec3 halo = c * glow * (1.0 - edge);

  vec3 col = sphere + ringCol + halo;
  float alpha = clamp(max(max(edge, ring), glow*0.6), 0.0, 1.0);
  gl_FragColor = vec4(col, alpha);
}`;

function compile(type, src) {
  const s = gl.createShader(type);
  gl.shaderSource(s, src); gl.compileShader(s);
  if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) console.error('shader:', gl.getShaderInfoLog(s));
  return s;
}
const prog = gl.createProgram();
gl.attachShader(prog, compile(gl.VERTEX_SHADER, VSRC));
gl.attachShader(prog, compile(gl.FRAGMENT_SHADER, FSRC));
gl.linkProgram(prog); gl.useProgram(prog);

const buf = gl.createBuffer();
gl.bindBuffer(gl.ARRAY_BUFFER, buf);
gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
const pl = gl.getAttribLocation(prog, 'p');
gl.enableVertexAttribArray(pl);
gl.vertexAttribPointer(pl, 2, gl.FLOAT, false, 0, 0);

const uRes = gl.getUniformLocation(prog, 'uRes');
const uTime = gl.getUniformLocation(prog, 'uTime');
const uAmp = gl.getUniformLocation(prog, 'uAmp');
const uState = gl.getUniformLocation(prog, 'uState');

gl.enable(gl.BLEND);
gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);

const t0 = performance.now();
function frame() {
  const t = (performance.now() - t0) / 1000;
  amp += (ampTarget - amp) * 0.25;   // follow mic level
  ampTarget *= 0.90;                  // relax between level events
  let a = amp;
  if (state === 'speaking') a = Math.max(a, 0.45 + 0.4 * Math.sin(t * 9.0));
  if (state === 'thinking') a = Math.max(a, 0.32 + 0.22 * Math.sin(t * 4.0));
  gl.clearColor(0, 0, 0, 0);
  gl.clear(gl.COLOR_BUFFER_BIT);
  gl.uniform2f(uRes, canvas.width, canvas.height);
  gl.uniform1f(uTime, t);
  gl.uniform1f(uAmp, a);
  gl.uniform1f(uState, state === 'listening' ? 1.0 : state === 'speaking' ? 2.0 : state === 'thinking' ? 3.0 : 0.0);
  gl.drawArrays(gl.TRIANGLES, 0, 3);
  requestAnimationFrame(frame);
}
frame();

// ---- boot ----
setState('listening');
setTimeout(() => say('Online, Master.'), 1200);
