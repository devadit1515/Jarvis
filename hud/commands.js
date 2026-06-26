// JARVIS intent engine. Only responds when addressed as "Jarvis" (wake word).
// Direct commands are keyword-matched (tolerant of mis-hears); anything else goes
// to the local LLM brain. Unaddressed speech is ignored completely.
// Jarvis.handle(rawText, api) where api = { say, setState, openApp, media, build, chat, setMode, quit }.
window.Jarvis = (function () {
  function norm(s) { return s.toLowerCase().replace(/[^\w\s']/g, ' ').replace(/\s+/g, ' ').trim(); }
  function pick(a) { return a[Math.floor(Math.random() * a.length)]; }
  function has(t, re) { return re.test(t); }

  // wake word + common Vosk mis-hears of "Jarvis"
  const WAKE = /\b(jarvis|jervis|jarvi|jarves|travis|charvis|jervi)\b/;

  // app keyword -> (launch key for main APP_MAP, spoken name, can-play?)
  const APPS = [
    { k: 'spotify', n: 'Spotify', play: true },
    { k: 'word', n: 'Word' }, { k: 'excel', n: 'Excel' }, { k: 'powerpoint', n: 'PowerPoint' },
    { k: 'chrome', n: 'Chrome' }, { k: 'edge', n: 'Edge' }, { k: 'firefox', n: 'Firefox' },
    { k: 'notepad', n: 'Notepad' }, { k: 'calculator', n: 'Calculator' }, { k: 'explorer', n: 'Explorer' },
    { k: 'youtube', n: 'YouTube' }, { k: 'settings', n: 'Settings' }, { k: 'discord', n: 'Discord' },
    { k: 'whatsapp', n: 'WhatsApp' }, { k: 'code', n: 'V S Code' }, { k: 'terminal', n: 'Terminal' },
  ];

  function handle(raw, api) {
    let t = norm(raw);
    if (!t || !WAKE.test(t)) return;                 // ignore anything not addressed to Jarvis
    t = t.replace(WAKE, ' ').replace(/\b(please|hey|ok|okay)\b/g, ' ').replace(/\s+/g, ' ').trim();

    if (!t) { api.say(pick(['Yes, Master?', 'Go ahead.', 'Master?'])); return; }   // just "Jarvis"

    // ---- window control ----
    if (has(t, /\b(minimize|minimise|shrink|corner|hide)\b/)) { api.setMode('mini'); api.say('Minimizing.'); return; }
    if (has(t, /\b(maximize|maximise|full screen|expand|come back|wake up)\b/)) { api.setMode('full'); api.say('Back, Master.'); return; }
    if (has(t, /\b(shut down|exit|quit|close yourself|goodbye|good night|power off)\b/)) { api.say('Goodbye, Master.'); setTimeout(api.quit, 1500); return; }

    // ---- media ----
    if (has(t, /\b(pause|stop)\b/)) { api.media('playpause'); api.say('Paused.'); return; }
    if (has(t, /\bnext\b|\bskip\b/)) { api.media('next'); api.say('Next.'); return; }
    if (has(t, /\b(previous|back)\b.*\b(song|track)\b/)) { api.media('prev'); api.say('Back.'); return; }
    if (has(t, /\bvolume up\b|\blouder\b/)) { api.media('volup'); return; }
    if (has(t, /\bvolume down\b|\bquieter\b/)) { api.media('voldown'); return; }
    if (has(t, /\bmute\b/)) { api.media('mute'); return; }

    // ---- open app (keyword scan; needs an action verb OR an explicit app like spotify) ----
    if (has(t, /\b(open|launch|start|fire up|go to|bring up|play)\b/) || has(t, /\bspotify\b/)) {
      for (const app of APPS) {
        if (new RegExp('\\b' + app.k + '\\b').test(t)) {
          const wantsPlay = app.play && has(t, /\b(play|song|music)\b/);
          api.openApp(app.k);
          if (wantsPlay) { setTimeout(() => api.media('playpause'), 3000); api.say('Opening ' + app.n + ' and playing.'); }
          else api.say('Opening ' + app.n + '.');
          return;
        }
      }
    }
    if (has(t, /\bplay\b.*\b(music|song|something)\b/)) {
      api.openApp('spotify'); setTimeout(() => api.media('playpause'), 3000); api.say('Playing music.'); return;
    }

    // ---- build a project ----
    if (has(t, /\b(build|make|create|develop|code|design|generate)\b/)) {
      const request = t.replace(/^.*?\b(build|make|create|develop|code|design|generate)\b/, '')
        .replace(/^\s*(me|a|an|some)\s+/, '').trim();
      if (request) { api.setState('thinking', 'Working'); api.build(request); api.say('On it, Master.'); return; }
    }

    // ---- quick canned (fast, no LLM needed) ----
    if (has(t, /\b(hello|hi|hey|yo)\b/)) { api.say(pick(['Hello, Master.', 'Yes, Master?', 'Hey.'])); return; }
    if (has(t, /\b(who are you|your name|what are you)\b/)) { api.say('I am Jarvis, your assistant.'); return; }
    if (has(t, /\btime\b/) && !has(t, /\btimer\b/)) { api.say('It is ' + new Date().toLocaleTimeString() + ', Master.'); return; }

    // ---- everything else -> local LLM brain ----
    api.setState('thinking', 'Thinking');
    api.chat(t);
  }

  return { handle };
})();
