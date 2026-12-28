"""Self-contained offline bilingual (EN/TR) HTML/CSS/JS dashboard for Zabit."""

from __future__ import annotations

HTML_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Zabıt — Control Panel</title>
  <style>
    :root {
      --bg: #0b1120;
      --surface: #111827;
      --surface-2: #1e293b;
      --border: #263248;
      --text: #e2e8f0;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --accent-hover: #0ea5e9;
      --ok: #22c55e;
      --warn: #f59e0b;
      --danger: #ef4444;
      --radius: 12px;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: Inter, ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }
    .wrap {
      max-width: 1100px;
      margin: 0 auto;
      padding: 24px 20px 48px;
    }
    header {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
      padding: 18px 22px;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      margin-bottom: 20px;
    }
    .brand h1 {
      margin: 0;
      font-size: 21px;
      font-weight: 700;
      letter-spacing: -0.01em;
    }
    .brand p {
      margin: 2px 0 0;
      color: var(--muted);
      font-size: 13px;
    }
    .controls {
      display: flex;
      align-items: center;
      gap: 10px;
      flex-wrap: wrap;
    }
    .lang-toggle {
      display: inline-flex;
      background: var(--surface-2);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 2px;
    }
    .lang-toggle button {
      border: none;
      background: transparent;
      color: var(--muted);
      padding: 4px 9px;
      border-radius: 6px;
      font-size: 11.5px;
      font-weight: 700;
      cursor: pointer;
    }
    .lang-toggle button.active {
      background: var(--accent);
      color: #082f49;
    }
    .badge {
      display: inline-flex;
      align-items: center;
      gap: 7px;
      padding: 6px 12px;
      border-radius: 999px;
      font-size: 12px;
      font-weight: 600;
      background: var(--surface-2);
      border: 1px solid var(--border);
    }
    .dot {
      width: 9px;
      height: 9px;
      border-radius: 50%;
      background: var(--muted);
    }
    .dot.idle { background: var(--muted); }
    .dot.recording { background: var(--danger); box-shadow: 0 0 8px var(--danger); }
    .dot.processing { background: var(--warn); box-shadow: 0 0 8px var(--warn); }
    .dot.ok { background: var(--ok); }
    .grid {
      display: grid;
      grid-template-columns: repeat(12, 1fr);
      gap: 18px;
    }
    .card {
      grid-column: span 12;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 20px 22px;
    }
    @media (min-width: 860px) {
      .span-7 { grid-column: span 7; }
      .span-5 { grid-column: span 5; }
    }
    .card h2 {
      margin: 0 0 4px;
      font-size: 16px;
      font-weight: 700;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
    }
    .sub {
      margin: 0 0 16px;
      color: var(--muted);
      font-size: 13px;
    }
    .hw-banner {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      padding: 12px 14px;
      background: rgba(56, 189, 248, 0.08);
      border: 1px solid rgba(56, 189, 248, 0.25);
      border-radius: 10px;
      font-size: 13px;
      margin-bottom: 16px;
    }
    .hw-banner strong { color: var(--accent); }
    .tabs {
      display: inline-flex;
      background: var(--surface-2);
      border: 1px solid var(--border);
      border-radius: 9px;
      padding: 3px;
      margin-bottom: 14px;
    }
    .tab {
      border: none;
      background: transparent;
      color: var(--muted);
      padding: 7px 14px;
      border-radius: 7px;
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
    }
    .tab.active {
      background: var(--accent);
      color: #082f49;
    }
    .profiles-grid {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(175px, 1fr));
      gap: 10px;
      margin-bottom: 14px;
    }
    .profile-card {
      text-align: left;
      background: var(--surface-2);
      border: 1.5px solid var(--border);
      border-radius: 10px;
      padding: 11px 12px;
      color: var(--text);
      cursor: pointer;
      transition: border-color 0.15s, background 0.15s;
    }
    .profile-card:hover { border-color: var(--accent); }
    .profile-card.selected {
      border-color: var(--accent);
      background: rgba(56, 189, 248, 0.12);
    }
    .profile-title {
      font-weight: 700;
      font-size: 13px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 4px;
    }
    .pill {
      font-size: 10px;
      padding: 2px 6px;
      border-radius: 999px;
      background: rgba(148, 163, 184, 0.18);
      color: var(--muted);
      font-weight: 600;
    }
    .profile-card.selected .pill {
      background: rgba(56, 189, 248, 0.25);
      color: var(--accent);
    }
    .profile-desc {
      font-size: 11.5px;
      color: var(--muted);
      line-height: 1.35;
    }
    .row {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
      gap: 12px;
      margin-bottom: 12px;
    }
    label.field {
      display: flex;
      flex-direction: column;
      gap: 5px;
      font-size: 12px;
      color: var(--muted);
      font-weight: 600;
    }
    input[type="text"], input[type="number"], input[type="password"], select {
      background: var(--surface-2);
      border: 1px solid var(--border);
      color: var(--text);
      border-radius: 8px;
      padding: 8px 10px;
      font-size: 13px;
      outline: none;
    }
    input:focus, select:focus { border-color: var(--accent); }
    .checks {
      display: flex;
      flex-wrap: wrap;
      gap: 16px;
      margin: 10px 0 4px;
      font-size: 13px;
    }
    .checks label {
      display: inline-flex;
      align-items: center;
      gap: 7px;
      cursor: pointer;
    }
    .btn {
      border: 1px solid var(--border);
      background: var(--surface-2);
      color: var(--text);
      padding: 9px 15px;
      border-radius: 9px;
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 8px;
    }
    .btn:hover:not(:disabled) { border-color: var(--accent); }
    .btn:disabled { opacity: 0.5; cursor: not-allowed; }
    .btn-sm { padding: 5px 10px; font-size: 12px; border-radius: 7px; }
    .btn-primary {
      background: var(--accent);
      border-color: var(--accent);
      color: #082f49;
    }
    .btn-primary:hover:not(:disabled) { background: var(--accent-hover); }
    .btn-danger {
      background: var(--danger);
      border-color: var(--danger);
      color: #fff;
    }
    .btn-google {
      background: #fff;
      color: #1f2937;
      border-color: #d1d5db;
      font-weight: 700;
    }
    .btn-google:hover:not(:disabled) { background: #f3f4f6; }
    .google-box {
      display: flex;
      flex-direction: column;
      gap: 12px;
      padding: 14px;
      background: var(--surface-2);
      border: 1px solid var(--border);
      border-radius: 10px;
      margin-bottom: 14px;
    }
    .google-actions {
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      align-items: center;
    }
    .hint { font-size: 12px; color: var(--muted); }
    .hidden { display: none !important; }
    .footer-bar {
      margin-top: 20px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
    }
    .toast {
      position: fixed;
      right: 20px;
      bottom: 20px;
      padding: 12px 16px;
      border-radius: 10px;
      background: #1e293b;
      border: 1px solid var(--accent);
      color: var(--text);
      font-size: 13px;
      font-weight: 600;
      box-shadow: 0 10px 25px rgba(0, 0, 0, 0.4);
      opacity: 0;
      transform: translateY(8px);
      transition: opacity 0.2s, transform 0.2s;
      pointer-events: none;
    }
    .toast.show { opacity: 1; transform: translateY(0); }
    .quick-presets {
      display: flex;
      gap: 8px;
      margin-bottom: 10px;
      flex-wrap: wrap;
    }
    .quick-presets button {
      font-size: 11.5px;
      padding: 4px 9px;
      border-radius: 6px;
      background: var(--surface-2);
      border: 1px solid var(--border);
      color: var(--text);
      cursor: pointer;
    }
    .quick-presets button:hover { border-color: var(--accent); }
    .rec-list {
      display: flex;
      flex-direction: column;
      gap: 8px;
    }
    .rec-item {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      padding: 10px 14px;
      background: var(--surface-2);
      border: 1px solid var(--border);
      border-radius: 9px;
      font-size: 13px;
    }
    .rec-meta {
      display: flex;
      align-items: center;
      gap: 10px;
      flex-wrap: wrap;
    }
    .tag-ok {
      font-size: 11px;
      padding: 2px 8px;
      border-radius: 999px;
      background: rgba(34, 197, 94, 0.16);
      color: #4ade80;
      font-weight: 600;
    }
    .stage-bar {
      display: flex;
      gap: 10px;
      align-items: center;
      padding: 12px 16px;
      margin-bottom: 18px;
      background: rgba(245, 158, 11, 0.10);
      border: 1px solid rgba(245, 158, 11, 0.35);
      border-radius: var(--radius);
      font-size: 13px;
      flex-wrap: wrap;
    }
    .stage-step {
      padding: 4px 10px;
      border-radius: 999px;
      background: var(--surface-2);
      color: var(--muted);
      font-weight: 600;
      font-size: 12px;
    }
    .stage-step.active {
      background: var(--warn);
      color: #1c1917;
    }
    .stage-step.done {
      background: rgba(34, 197, 94, 0.2);
      color: #4ade80;
    }
    textarea.live-notes {
      width: 100%;
      min-height: 92px;
      background: var(--surface-2);
      border: 1px solid var(--border);
      color: var(--text);
      border-radius: 9px;
      padding: 10px 12px;
      font-family: inherit;
      font-size: 13px;
      resize: vertical;
      outline: none;
    }
    textarea.live-notes:focus { border-color: var(--accent); }
    .meter-wrap {
      display: flex;
      align-items: center;
      gap: 10px;
      margin-top: 8px;
    }
    .meter-track {
      flex: 1;
      height: 8px;
      background: var(--surface-2);
      border: 1px solid var(--border);
      border-radius: 999px;
      overflow: hidden;
    }
    .meter-fill {
      height: 100%;
      width: 0%;
      background: linear-gradient(90deg, #22c55e, #38bdf8);
      transition: width 0.25s;
    }
    pre.summary-preview {
      margin: 0;
      white-space: pre-wrap;
      font-family: inherit;
      font-size: 13px;
      line-height: 1.55;
      background: var(--surface-2);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 14px 16px;
      max-height: 320px;
      overflow-y: auto;
    }
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <div class="brand">
        <h1>Zabıt</h1>
        <p>Google Calendar · Whisper · Multi-LLM · Obsidian / Markdown Vault</p>
      </div>
      <div class="controls">
        <div class="lang-toggle" role="group" aria-label="UI Language">
          <button id="langEn" type="button" onclick="setUiLang('en')">EN</button>
          <button id="langTr" type="button" onclick="setUiLang('tr')">TR</button>
        </div>
        <span id="privacyBadge" class="badge" role="status">Checking privacy…</span>
        <span class="badge"><span id="stateDot" class="dot idle"></span><span id="stateLabel">Loading...</span></span>
        <input type="text" id="manualTitle" placeholder="Meeting title (optional)" style="width: 205px;" />
        <button id="btnStart" class="btn btn-primary" onclick="startRecording()">Start Recording</button>
        <button id="btnStop" class="btn btn-danger hidden" onclick="stopRecording()">Stop &amp; Process</button>
      </div>
    </header>

    <div class="card" style="margin-bottom: 18px;">
      <div class="checks" style="margin: 0;">
        <label><input type="checkbox" id="offlineMode" onchange="toggleOffline()" /> <span data-i18n="chkOffline">Offline mode: no LLM, draft only, zero outbound network calls</span></label>
      </div>
      <p class="sub" style="margin: 6px 0 0;" data-i18n="offlineSub">Saves the raw transcript without a summary. Also turns off the Whisper API, model downloads, Google Calendar and vault sync.</p>
    </div>

    <!-- LIVE PROCESSING STAGE BAR -->
    <div id="stageBar" class="stage-bar hidden">
      <strong data-i18n="stageHeading">Pipeline:</strong>
      <span id="stageTranscribing" class="stage-step" data-i18n="stage1">1/3 Transcribing (Whisper)</span>
      <span id="stageSummarizing" class="stage-step" data-i18n="stage2">2/3 Summarizing (LLM)</span>
      <span id="stageWriting" class="stage-step" data-i18n="stage3">3/3 Saving to Vault</span>
    </div>

    <!-- LIVE MEETING NOTES (GRANOLA STYLE) -->
    <!-- CHANNEL LEVELS: readable while the recording is still running, because
         that is when a weak or silent channel can still be fixed. -->
    <section id="levelsCard" class="card hidden" style="margin-bottom: 18px;">
      <h2><span data-i18n="levelsTitle">Channel levels</span></h2>
      <!-- Live meters. The scale is dBFS, which is what the measurement is in:
           0 is full scale and everything useful sits below it, so the bar is
           drawn from -70 dBFS up. The RMS bar is the one that says "is there
           enough of it"; the peak is drawn as a thin marker on the same scale
           so a single click cannot look like a healthy channel. -->
      <div id="levelsMeters" style="display: none; margin-bottom: 12px;"></div>
      <pre id="levelsBody" class="sub" style="white-space: pre-wrap; margin: 0;"></pre>
    </section>

    <section id="liveNotesCard" class="card hidden" style="margin-bottom: 18px; border-color: rgba(239, 68, 68, 0.45);">
      <h2>
        <span data-i18n="liveNotesTitle">Live Meeting Notes (prioritized by AI)</span>
        <span id="notesSavedHint" class="hint"></span>
      </h2>
      <p class="sub" data-i18n="liveNotesSub">Jot quick bullets while recording — the summarizer will weave these into your summary and action items.</p>
      <textarea id="liveNotesInput" class="live-notes" oninput="scheduleNotesSync()" placeholder="- Key decision...&#10;- Deadline Friday..."></textarea>
    </section>

    <div class="grid">
      <!-- WHISPER CARD -->
      <section class="card span-7">
        <h2>
          <span data-i18n="whisperTitle">Whisper Transcription</span>
          <span id="resolvedBadge" class="badge" style="font-size: 11px;">—</span>
        </h2>
        <p class="sub" data-i18n="whisperSub">Pick a local CPU/GPU profile tailored to your hardware, or use an OpenAI-compatible API.</p>

        <div id="hwBanner" class="hw-banner">Scanning hardware...</div>

        <div class="tabs">
          <button id="tabLocal" class="tab active" onclick="setWhisperBackend('local')" data-i18n="tabLocal">Local (faster-whisper)</button>
          <button id="tabApi" class="tab" onclick="setWhisperBackend('api')" data-i18n="tabApi">API (Groq / OpenAI / GPU Server)</button>
        </div>

        <div id="panelLocal">
          <div id="profilesGrid" class="profiles-grid"></div>

          <div id="customWhisperRow" class="row hidden">
            <label class="field"><span data-i18n="lblModel">Model</span>
              <select id="whisperModel">
                <option value="tiny">tiny (fastest)</option>
                <option value="base">base</option>
                <option value="small">small (CPU recommended)</option>
                <option value="medium">medium (CPU balanced)</option>
                <option value="large-v3-turbo">large-v3-turbo (GPU recommended)</option>
                <option value="large-v3">large-v3 (highest accuracy)</option>
              </select>
            </label>
            <label class="field"><span data-i18n="lblDevice">Device</span>
              <select id="whisperDevice">
                <option value="auto">auto</option>
                <option value="cpu">cpu</option>
                <option value="cuda">cuda (NVIDIA)</option>
              </select>
            </label>
            <label class="field"><span data-i18n="lblCompute">Precision (compute_type)</span>
              <select id="whisperCompute">
                <option value="auto">auto</option>
                <option value="int8">int8 (CPU)</option>
                <option value="float16">float16 (GPU 8GB+)</option>
                <option value="int8_float16">int8_float16 (GPU 4-6GB)</option>
              </select>
            </label>
          </div>

          <div class="checks">
            <label><input type="checkbox" id="vadFilter" checked /> <span data-i18n="chkVad">Silero VAD (skip silence, prevent hallucinations)</span></label>
            <label><input type="checkbox" id="dualChannel" checked /> <span data-i18n="chkDual">Dual-channel speaker split (Left = Mic, Right = Remote)</span></label>
          </div>
        </div>

        <div id="panelApi" class="hidden">
          <div class="quick-presets">
            <button type="button" onclick="applyApiPreset('groq')">Groq (whisper-large-v3-turbo)</button>
            <button type="button" onclick="applyApiPreset('openai')">OpenAI (whisper-1)</button>
            <button type="button" onclick="applyApiPreset('localgpu')">Self-hosted GPU Server</button>
          </div>
          <div class="row">
            <label class="field">Base URL
              <input type="text" id="apiBaseUrl" />
            </label>
            <label class="field">Model
              <input type="text" id="apiModel" />
            </label>
            <label class="field"><span data-i18n="lblApiKeyEnv">API Key Env Var</span>
              <input type="text" id="apiKeyEnv" />
            </label>
          </div>
        </div>
      </section>

      <!-- GOOGLE CALENDAR CARD -->
      <section class="card span-5">
        <h2>
          <span>Google Calendar</span>
          <span id="googleBadge" class="badge"><span class="dot idle"></span>...</span>
        </h2>
        <p class="sub" data-i18n="calSub">Read-only (<code>calendar.readonly</code>) OAuth2 connection.</p>

        <div class="google-box">
          <div id="googleHint" class="hint"></div>
          <div class="google-actions">
            <input type="file" id="credsFile" accept=".json" class="hidden" onchange="uploadCredentials(this)" />
            <button class="btn" onclick="document.getElementById('credsFile').click()" data-i18n="btnUploadCreds">Upload credentials.json</button>
            <button id="btnGoogleLogin" class="btn btn-google" onclick="googleLogin()">Sign in with Google</button>
            <button id="btnGoogleLogout" class="btn hidden" onclick="googleLogout()" data-i18n="btnLogout">Sign Out</button>
          </div>
          <div id="googleError" class="hint" style="color: var(--danger);"></div>
        </div>

        <div class="row">
          <label class="field"><span data-i18n="lblPoll">Poll Interval (sec)</span>
            <input type="number" id="calPoll" min="15" max="600" value="60" />
          </label>
          <label class="field"><span data-i18n="lblLead">Lead Notice (min)</span>
            <input type="number" id="calLead" min="0" max="15" value="1" />
          </label>
        </div>
        <div class="checks">
          <label><input type="checkbox" id="calEnabled" checked /> <span data-i18n="chkCalEnabled">Calendar watcher enabled</span></label>
          <label><input type="checkbox" id="calFilter" checked /> <span data-i18n="chkCalFilter">Only events with meeting link or 2+ attendees</span></label>
        </div>
      </section>

      <!-- RECORDER, VAULT & SUMMARIZER CARD -->
      <section class="card">
        <h2 data-i18n="recVaultTitle">Audio Recorder &amp; Notes Vault (Obsidian / Markdown)</h2>
        <p class="sub" data-i18n="recVaultSub">Works identically on Windows and Linux with a single config file.</p>
        <div class="row">
          <label class="field"><span data-i18n="lblRecBackend">Audio Recorder</span>
            <select id="recorderBackend" onchange="toggleObsFields()">
              <option value="native">Native (Linux PipeWire / Windows WASAPI)</option>
              <option value="obs">OBS Studio (obs-websocket v5)</option>
            </select>
          </label>
          <label class="field"><span data-i18n="lblSelfName">Your Name (Left Channel &amp; Task Owner)</span>
            <input type="text" id="selfName" />
          </label>
          <label class="field"><span data-i18n="lblLang">Transcript &amp; Summary Language</span>
            <select id="language">
              <option value="en">English (en)</option>
              <option value="tr">Türkçe (tr)</option>
              <option value="auto">Auto (auto)</option>
            </select>
          </label>
          <label class="field"><span data-i18n="lblVaultPath">Vault Path (Obsidian / Markdown)</span>
            <input type="text" id="vaultPath" />
          </label>
          <label class="field"><span data-i18n="lblMeetingsSubdir">Meetings Subfolder</span>
            <input type="text" id="meetingsSubdir" placeholder="Meetings" />
          </label>
          <label class="field"><span data-i18n="lblRetention">Audio Retention (days, 0 = keep)</span>
            <input type="number" id="retentionDays" min="0" max="3650" value="14" />
          </label>
        </div>

        <div id="obsRow" class="row hidden">
          <label class="field">OBS WebSocket Host
            <input type="text" id="obsHost" value="127.0.0.1" />
          </label>
          <label class="field">OBS Port
            <input type="number" id="obsPort" value="4455" />
          </label>
          <label class="field"><span data-i18n="lblObsPass">OBS Password</span>
            <input type="password" id="obsPassword" placeholder="Enter to update" />
          </label>
        </div>

        <div id="nativeAudioRow" class="row">
          <label class="field"><span data-i18n="lblMicDevice">Microphone Device</span>
            <select id="micDevice"><option value="">OS Default</option></select>
          </label>
          <label class="field"><span data-i18n="lblMonDevice">System Audio Monitor</span>
            <select id="monitorDevice"><option value="">OS Default</option></select>
          </label>
          <div class="field" style="justify-content: flex-end;">
            <div style="display:flex;gap:8px;align-items:center;">
              <button type="button" id="btnTestAudio" class="btn btn-sm" onclick="testAudioLevel()" data-i18n="btnTestAudio">Test Mic (2s)</button>
              <span id="audioTestLabel" class="hint">—</span>
            </div>
            <div class="meter-wrap">
              <div class="meter-track"><div id="audioMeterFill" class="meter-fill"></div></div>
            </div>
          </div>
        </div>

        <div class="checks">
          <label><input type="checkbox" id="autoDetectCalls" checked /> <span data-i18n="chkAutoDetectCalls">Auto-detect spontaneous calls (Zoom, Meet, Teams, Discord mic activity)</span></label>
          <label><input type="checkbox" id="autoSync" checked /> <span data-i18n="chkAutoSync">Auto-run <code>beyin.py sync</code> if present in vault</span></label>
        </div>

        <hr style="border:none;border-top:1px solid var(--border);margin:16px 0;" />
        <h2 style="margin-bottom:4px;" data-i18n="sumTitle">Summarizer &amp; Rate-Limit Fallback</h2>
        <p class="sub" data-i18n="sumSub">If Claude hits a rate limit, automatically falls back to the next provider; if all fail, writes raw transcript as a draft.</p>

        <div class="row">
          <label class="field"><span data-i18n="lblSumPrimary">Primary Summarizer</span>
            <select id="sumProvider">
              <option value="claude">Claude CLI (claude -p)</option>
              <option value="codex">Codex CLI (codex exec)</option>
              <option value="ollama">Local Ollama (unlimited / offline)</option>
              <option value="openai-api">OpenAI-compatible API</option>
            </select>
          </label>
          <label class="field"><span data-i18n="lblSumFallbacks">Fallback Order (comma-separated)</span>
            <input type="text" id="sumFallbacks" placeholder="codex, ollama" />
          </label>
          <label class="field"><span data-i18n="lblOllamaModel">Ollama Model (fallback / local)</span>
            <input type="text" id="ollamaModel" placeholder="qwen2.5:7b" />
          </label>
        </div>
        <div class="checks">
          <label><input type="checkbox" id="saveDraftOnFail" checked /> <span data-i18n="chkDraftFallback">Save raw transcript draft to Inbox if all summarizers fail</span></label>
        </div>

        <div class="footer-bar">
          <span id="lastReportInfo" class="hint"></span>
          <button class="btn btn-primary" onclick="saveSettings()" data-i18n="btnSave">Save Settings</button>
        </div>
      </section>

      <!-- LAST MEETING SUMMARY PREVIEW & COPY -->
      <section id="summaryPreviewCard" class="card hidden">
        <h2>
          <span data-i18n="previewTitle">Last Meeting Summary</span>
          <button class="btn btn-sm btn-primary" onclick="copyShareText()" data-i18n="btnCopyTeam">Copy for Team (WhatsApp / Slack)</button>
        </h2>
        <p id="previewPath" class="sub"></p>
        <pre id="summaryPreviewBody" class="summary-preview"></pre>
      </section>

      <!-- RECORDINGS HISTORY CARD -->
      <section class="card">
        <h2>
          <span data-i18n="recHistoryTitle">Recent Recordings &amp; Re-process</span>
          <button class="btn btn-sm" onclick="refreshRecordings()" data-i18n="btnRefresh">Refresh</button>
        </h2>
        <p class="sub" data-i18n="recHistorySub">Re-summarize any past recording in one click — reuses cached <code>.transcript.txt</code> when available so Whisper does not re-run.</p>
        <div id="recordingsList" class="rec-list">
          <span class="hint" data-i18n="noRecordings">No local recordings yet.</span>
        </div>
      </section>
    </div>
  </div>

  <div id="toast" class="toast"></div>

  <script>
    const CSRF_TOKEN = "__CSRF_TOKEN__";
    const INSTANCE_ID = "__INSTANCE_ID__";
    let currentState = null;
    let selectedWhisperBackend = "local";
    let selectedWhisperProfile = "auto";
    let initialLoaded = false;
    let uiLang = localStorage.getItem("zabit_ui_lang") || "en";

    const I18N = {
      en: {
        titlePlaceholder: "Meeting title (optional)",
        btnStart: "Start Recording",
        btnStop: "Stop & Process",
        stateIdle: "Idle",
        stateRecording: "Recording",
        stateProcessing: "Processing...",
        whisperTitle: "Whisper Transcription",
        whisperSub: "Pick a local CPU/GPU profile tailored to your hardware, or use an OpenAI-compatible API.",
        tabLocal: "Local (faster-whisper)",
        tabApi: "API (Groq / OpenAI / GPU Server)",
        lblModel: "Model",
        lblDevice: "Device",
        lblCompute: "Precision (compute_type)",
        chkVad: "Silero VAD (skip silence, prevent hallucinations)",
        chkDual: "Dual-channel speaker split (Left = Mic, Right = Remote)",
        lblApiKeyEnv: "API Key Env Var",
        calSub: "Read-only (<code>calendar.readonly</code>) OAuth2 connection.",
        btnUploadCreds: "Upload credentials.json",
        btnGoogleSignIn: "Sign in with Google",
        btnGoogleReauth: "Re-authenticate",
        btnLogout: "Sign Out",
        lblPoll: "Poll Interval (sec)",
        lblLead: "Lead Notice (min)",
        chkCalEnabled: "Calendar watcher enabled",
        chkCalFilter: "Only events with meeting link or 2+ attendees",
        recVaultTitle: "Audio Recorder & Notes Vault (Obsidian / Markdown)",
        recVaultSub: "Works identically on Windows and Linux with a single config file.",
        lblRecBackend: "Audio Recorder",
        lblSelfName: "Your Name (Left Channel & Task Owner)",
        lblLang: "Transcript & Summary Language",
        lblVaultPath: "Vault Path (Obsidian / Markdown)",
        lblMeetingsSubdir: "Meetings Subfolder",
        lblRetention: "Audio Retention (days, 0 = keep)",
        lblObsPass: "OBS Password",
        chkAutoSync: "Auto-run <code>beyin.py sync</code> if present in vault",
        sumTitle: "Summarizer & Rate-Limit Fallback",
        chkOffline: "Offline mode: no LLM, draft only, zero outbound network calls",
        offlineSub: "Saves the raw transcript without a summary. Also turns off the Whisper API, model downloads, Google Calendar and vault sync.",
        privacyLocal: "Transcript & audio: local",
        privacyLlm: "External LLM API",
        privacyAudio: "External audio API",
        sumSub: "If Claude hits a rate limit, automatically falls back to the next provider; if all fail, writes raw transcript as a draft.",
        lblSumPrimary: "Primary Summarizer",
        lblSumFallbacks: "Fallback Order (comma-separated)",
        lblOllamaModel: "Ollama Model (fallback / local)",
        chkDraftFallback: "Save raw transcript draft to Inbox if all summarizers fail",
        btnSave: "Save Settings",
        recHistoryTitle: "Recent Recordings & Re-process",
        recHistorySub: "Re-summarize any past recording in one click — reuses cached <code>.transcript.txt</code> when available so Whisper does not re-run.",
        btnRefresh: "Refresh",
        noRecordings: "No local recordings yet.",
        cachedBadge: "Transcript cached",
        btnReprocess: "Re-process",
        hwLabel: "Hardware",
        hwRecommended: "Recommended",
        hwNoGpu: "No NVIDIA GPU (CPU mode)",
        gConnected: "Connected",
        gNotSignedIn: "Not signed in",
        gMissingCreds: "credentials.json missing",
        gWaiting: "Waiting for browser consent...",
        gHintConnected: "Google Calendar read-only connection is active.",
        gHintReady: "credentials.json is ready — click Sign in with Google.",
        gHintMissing: "Upload your Google Cloud Desktop OAuth <code>credentials.json</code> first.",
        toastSaved: "Settings saved.",
        toastCredsSaved: "credentials.json saved.",
        toastLoginStarted: "Opening Google sign-in in your browser...",
        toastLoggedOut: "Disconnected Google Calendar.",
        toastRecStarted: "Recording started.",
        toastRecStopped: "Recording stopped — transcribing and summarizing...",
        toastReprocess: "Re-processing started...",
        toastCopied: "Team summary copied to clipboard.",
        stageHeading: "Pipeline:",
        stage1: "1/3 Transcribing (Whisper)",
        stage2: "2/3 Summarizing (LLM)",
        stage3: "3/3 Saving to Vault",
        levelsTitle: "Channel levels",
        meterMic: "Microphone",
        meterSystem: "System audio",
        meterNow: "now",
        meterAvg: "avg",
        meterPeak: "peak",
        meterOk: "ok",
        meterWeak: "too quiet",
        meterSilent: "silent",
        liveNotesTitle: "Live Meeting Notes (prioritized by AI)",
        liveNotesSub: "Jot quick bullets while recording — the summarizer will weave these into your summary and action items.",
        lblMicDevice: "Microphone Device",
        lblMonDevice: "System Audio Monitor",
        btnTestAudio: "Test Mic (2s)",
        chkAutoDetectCalls: "Auto-detect spontaneous calls (Zoom, Meet, Teams, Discord mic activity)",
        previewTitle: "Last Meeting Summary",
        btnCopyTeam: "Copy for Team (WhatsApp / Slack)",
      },
      tr: {
        titlePlaceholder: "Toplantı başlığı (isteğe bağlı)",
        btnStart: "Kaydı Başlat",
        btnStop: "Durdur & İşle",
        stateIdle: "Beklemede",
        stateRecording: "Kayıtta",
        stateProcessing: "İşleniyor...",
        whisperTitle: "Whisper Transkripsiyon Seçenekleri",
        whisperSub: "Donanımına göre yerel CPU/GPU profili seç veya OpenAI-uyumlu API kullan.",
        tabLocal: "Yerel (faster-whisper)",
        chkOffline: "Çevrimdışı mod: LLM yok, yalnızca taslak, dışarıya ağ çağrısı yok",
        offlineSub: "Ham transkripti özetsiz kaydeder. Whisper API, model indirme, Google Takvim ve kasa senkronunu da kapatır.",
        privacyLocal: "Transkript ve ses: yerel",
        privacyLlm: "Harici LLM API",
        privacyAudio: "Harici ses API",
        tabApi: "API (Groq / OpenAI / GPU Sunucu)",
        lblModel: "Model",
        lblDevice: "Cihaz",
        lblCompute: "Precision (compute_type)",
        chkVad: "Silero VAD (sessizlikleri atla, halüsinasyonu önle)",
        chkDual: "Çift kanal konuşmacı ayrımı (Sol = Sen, Sağ = Karşı Taraf)",
        lblApiKeyEnv: "API Key Ortam Değişkeni",
        calSub: "Salt okunur (<code>calendar.readonly</code>) OAuth2 bağlantısı.",
        btnUploadCreds: "credentials.json Yükle",
        btnGoogleSignIn: "Google ile Giriş Yap",
        btnGoogleReauth: "Yeniden Yetkilendir",
        btnLogout: "Çıkış",
        lblPoll: "Kontrol Aralığı (sn)",
        lblLead: "Ön Bildirim (dk)",
        chkCalEnabled: "Takvim izleyici aktif",
        chkCalFilter: "Yalnız toplantı linki veya 2+ katılımcı",
        recVaultTitle: "Ses Kayıt Motoru & Not Kasası (Obsidian / Markdown)",
        recVaultSub: "Hem Windows hem Linux'ta aynı ayar dosyasıyla çalışır.",
        lblRecBackend: "Ses Kayıt Motoru",
        lblSelfName: "Kendi Adın (Sol Kanal & Görev Sahibi)",
        lblLang: "Transkript & Özet Dili",
        lblVaultPath: "Vault Yolu (Obsidian / Markdown)",
        lblMeetingsSubdir: "Toplantı Alt Klasörü",
        lblRetention: "Kayıt Saklama (gün, 0 = sınırsız)",
        lblObsPass: "OBS Parola",
        chkAutoSync: "Kasada varsa otomatik <code>beyin.py sync</code>",
        sumTitle: "Özetleyici & Limit Koruması (Fallback)",
        sumSub: "Claude limiti dolarsa sıradaki yedek özetleyiciye geçer; hepsi başarısızsa ham transkripti Inbox'a taslak olarak kaydeder.",
        lblSumPrimary: "Birincil Özetleyici",
        lblSumFallbacks: "Yedek Sırası (virgülle)",
        lblOllamaModel: "Ollama Model (yedek / yerel)",
        chkDraftFallback: "Tüm özetleyiciler başarısız olursa ham transkripti Inbox'a taslak yaz",
        btnSave: "Ayarları Kaydet",
        recHistoryTitle: "Kayıt Geçmişi & Tekrar Özetle",
        recHistorySub: "Eski bir kaydı tek tıkla tekrar işle — önbellekte <code>.transcript.txt</code> varsa Whisper yeniden çalışmaz.",
        btnRefresh: "Yenile",
        noRecordings: "Henüz yerel kayıt yok.",
        cachedBadge: "Transkript önbellekte",
        btnReprocess: "Tekrar Özetle",
        hwLabel: "Donanım",
        hwRecommended: "Önerilen",
        hwNoGpu: "NVIDIA GPU yok (CPU modu)",
        gConnected: "Bağlı",
        gNotSignedIn: "Giriş yapılmadı",
        gMissingCreds: "credentials.json eksik",
        gWaiting: "Tarayıcıda onay bekleniyor...",
        gHintConnected: "Google Calendar salt-okunur bağlantısı aktif.",
        gHintReady: "credentials.json hazır — Google ile giriş yapabilirsin.",
        gHintMissing: "Önce Google Cloud Desktop OAuth <code>credentials.json</code> dosyasını yükle.",
        toastSaved: "Ayarlar kaydedildi.",
        toastCredsSaved: "credentials.json kaydedildi.",
        toastLoginStarted: "Google giriş penceresi tarayıcıda açılıyor...",
        toastLoggedOut: "Google Calendar bağlantısı kesildi.",
        toastRecStarted: "Kayıt başladı.",
        toastRecStopped: "Kayıt durduruldu, Whisper ve özetleyici işliyor...",
        toastReprocess: "Yeniden işleme başlatıldı...",
        toastCopied: "Ekip özeti panoya kopyalandı.",
        stageHeading: "Aşama:",
        stage1: "1/3 Transkripsiyon (Whisper)",
        stage2: "2/3 Özetleniyor (LLM)",
        stage3: "3/3 Kasaya Yazılıyor",
        levelsTitle: "Kanal seviyeleri",
        meterMic: "Mikrofon",
        meterSystem: "Sistem sesi",
        meterNow: "şimdi",
        meterAvg: "ort",
        meterPeak: "tepe",
        meterOk: "iyi",
        meterWeak: "cok zayif",
        meterSilent: "sessiz",
        liveNotesTitle: "Canlı Toplantı Notları (AI önceliklendirir)",
        liveNotesSub: "Kayıt sürerken kısa maddeler düşebilirsin — özetleyici bunları transkriptle harmanlar.",
        lblMicDevice: "Mikrofon Cihazı",
        lblMonDevice: "Sistem Ses Monitörü",
        btnTestAudio: "Mikrofon Testi (2 sn)",
        chkAutoDetectCalls: "Spontane çağrıları otomatik algıla (Meet, Zoom, Teams, Discord mikrofonu)",
        previewTitle: "Son Toplantı Özeti",
        btnCopyTeam: "Ekibe Kopyala (WhatsApp / Slack)",
      },
    };

    function t(key) {
      return (I18N[uiLang] && I18N[uiLang][key]) || I18N.en[key] || key;
    }

    function applyI18n() {
      document.documentElement.lang = uiLang;
      document.getElementById("langEn").classList.toggle("active", uiLang === "en");
      document.getElementById("langTr").classList.toggle("active", uiLang === "tr");
      document.getElementById("manualTitle").placeholder = t("titlePlaceholder");
      document.getElementById("btnStart").textContent = t("btnStart");
      document.getElementById("btnStop").textContent = t("btnStop");
      document.querySelectorAll("[data-i18n]").forEach(el => {
        const key = el.getAttribute("data-i18n");
        el.innerHTML = t(key);
      });
      if (currentState) updateStatusUI(currentState);
    }

    function setUiLang(lang) {
      uiLang = lang === "tr" ? "tr" : "en";
      localStorage.setItem("zabit_ui_lang", uiLang);
      applyI18n();
      refreshRecordings();
    }

    function showToast(msg) {
      const el = document.getElementById("toast");
      el.textContent = msg;
      el.classList.add("show");
      setTimeout(() => el.classList.remove("show"), 3000);
    }

    async function apiPost(url, payload) {
      const resp = await fetch(url, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": CSRF_TOKEN,
        },
        body: JSON.stringify(payload || {}),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.error || ("HTTP " + resp.status));
      return data;
    }

    function setWhisperBackend(backend) {
      selectedWhisperBackend = backend;
      document.getElementById("tabLocal").classList.toggle("active", backend === "local");
      document.getElementById("tabApi").classList.toggle("active", backend === "api");
      document.getElementById("panelLocal").classList.toggle("hidden", backend !== "local");
      document.getElementById("panelApi").classList.toggle("hidden", backend !== "api");
    }

    function selectProfile(name) {
      selectedWhisperProfile = name;
      document.querySelectorAll(".profile-card").forEach(el => {
        el.classList.toggle("selected", el.dataset.profile === name);
      });
      document.getElementById("customWhisperRow").classList.toggle("hidden", name !== "custom");
    }

    function toggleObsFields() {
      const isObs = document.getElementById("recorderBackend").value === "obs";
      document.getElementById("obsRow").classList.toggle("hidden", !isObs);
      document.getElementById("nativeAudioRow").classList.toggle("hidden", isObs);
    }

    let notesTimer = null;
    function scheduleNotesSync() {
      if (notesTimer) clearTimeout(notesTimer);
      const val = document.getElementById("liveNotesInput").value;
      if (notesRecording) writeNotesDraft(val, notesRecording, false);
      notesTimer = setTimeout(async () => {
        notesTimer = null;
        try {
          await apiPost("/api/notes", { notes: val });
          document.getElementById("notesSavedHint").textContent = uiLang === "tr" ? "Kaydedildi ✓" : "Saved ✓";
        } catch (e) {
          console.error(e);
        }
      }, 450);
    }

    async function loadAudioDevices(selectedMic, selectedMon) {
      try {
        const resp = await fetch("/api/audio/devices");
        const data = await resp.json();
        const micSel = document.getElementById("micDevice");
        const monSel = document.getElementById("monitorDevice");
        const defLabel = uiLang === "tr" ? "Sistem Varsayılanı" : "OS Default";
        micSel.innerHTML = `<option value="">${defLabel}</option>` +
          (data.microphones || []).map(d => `<option value="${d.id}">${d.label}${d.is_default ? " ★" : ""}</option>`).join("");
        monSel.innerHTML = `<option value="">${defLabel}</option>` +
          (data.monitors || []).map(d => `<option value="${d.id}">${d.label}${d.is_default ? " ★" : ""}</option>`).join("");
        if (selectedMic) micSel.value = selectedMic;
        if (selectedMon) monSel.value = selectedMon;
      } catch (e) {
        console.error(e);
      }
    }

    async function testAudioLevel() {
      const btn = document.getElementById("btnTestAudio");
      const lbl = document.getElementById("audioTestLabel");
      const fill = document.getElementById("audioMeterFill");
      btn.disabled = true;
      lbl.textContent = uiLang === "tr" ? "Dinleniyor (2 sn)..." : "Listening (2s)...";
      try {
        const sourceId = document.getElementById("micDevice").value;
        const res = await apiPost("/api/audio/test", { source_id: sourceId });
        fill.style.width = (res.level_pct || 0) + "%";
        lbl.textContent = res.has_signal
          ? `OK (${res.max_db} dB)`
          : (uiLang === "tr" ? `Sessiz (${res.max_db} dB)` : `Quiet (${res.max_db} dB)`);
      } catch (err) {
        lbl.textContent = "Error: " + err.message;
      } finally {
        btn.disabled = false;
      }
    }

    async function copyShareText() {
      const text = (currentState && (currentState.last_share_text || currentState.last_summary_markdown)) || "";
      if (!text) return;
      try {
        await navigator.clipboard.writeText(text);
        showToast(t("toastCopied"));
      } catch (err) {
        showToast("Error: " + err.message);
      }
    }

    function applyApiPreset(kind) {
      if (kind === "groq") {
        document.getElementById("apiBaseUrl").value = "https://api.groq.com/openai/v1";
        document.getElementById("apiModel").value = "whisper-large-v3-turbo";
        document.getElementById("apiKeyEnv").value = "GROQ_API_KEY";
      } else if (kind === "openai") {
        document.getElementById("apiBaseUrl").value = "https://api.openai.com/v1";
        document.getElementById("apiModel").value = "whisper-1";
        document.getElementById("apiKeyEnv").value = "OPENAI_API_KEY";
      } else {
        document.getElementById("apiBaseUrl").value = "http://127.0.0.1:8000/v1";
        document.getElementById("apiModel").value = "Systran/faster-whisper-large-v3";
        document.getElementById("apiKeyEnv").value = "WHISPER_API_KEY";
      }
    }

    function renderProfiles(profiles, recommended) {
      const grid = document.getElementById("profilesGrid");
      const items = [
        {
          name: "auto",
          badge: t("hwRecommended") + ": " + recommended,
          desc: uiLang === "tr"
            ? "Donanımı algılayıp GPU varsa CUDA, yoksa CPU int8 seçer."
            : "Auto-detects NVIDIA GPU (CUDA) or falls back to CPU int8."
        },
        ...profiles.map(p => ({
          name: p.name,
          badge: p.model + " · " + p.device,
          desc: p.description
        })),
        {
          name: "custom",
          badge: uiLang === "tr" ? "Manuel" : "Manual",
          desc: uiLang === "tr"
            ? "Model, cihaz (CPU/CUDA) ve precision değerlerini elle seç."
            : "Manually choose model, device (CPU/CUDA), and precision."
        }
      ];
      grid.innerHTML = items.map(item => `
        <button type="button" class="profile-card" data-profile="${item.name}" onclick="selectProfile('${item.name}')">
          <div class="profile-title">
            <span>${item.name}</span>
            <span class="pill">${item.badge}</span>
          </div>
          <div class="profile-desc">${item.desc}</div>
        </button>
      `).join("");
      selectProfile(selectedWhisperProfile);
    }

    // dBFS to a 0..1 bar position. -70 is the floor: below that nothing
    // useful was recorded, and a linear dB scale keeps equal steps equal.
    const METER_FLOOR_DB = -70;
    function meterFraction(db) {
      if (db === null || db === undefined || db === "-Infinity" || db <= METER_FLOOR_DB) return 0;
      if (db >= 0) return 1;
      return (db - METER_FLOOR_DB) / (0 - METER_FLOOR_DB);
    }
    function meterLabel(db) {
      if (db === null || db === undefined || db === "-Infinity" || db <= METER_FLOOR_DB) return "-inf";
      return Math.round(db) + " dBFS";
    }
    function renderLevelMeters(meters) {
      const host = document.getElementById("levelsMeters");
      const keys = Object.keys(meters);
      if (!keys.length) { host.style.display = "none"; host.innerHTML = ""; host.dataset.keys = ""; return; }
      host.style.display = "block";
      // Built once and then updated in place: rebuilding the markup on every
      // reading would restart the width transition and the bar would jump.
      if (host.dataset.keys !== keys.join(",")) {
        host.dataset.keys = keys.join(",");
        host.innerHTML = keys.map(k => `
          <div data-meter="${k}" style="margin-bottom:10px;">
            <div style="display:flex;justify-content:space-between;font-size:12px;margin-bottom:3px;">
              <span><span data-part="name"></span> <span data-part="verdict" style="opacity:.6"></span></span>
              <span data-part="numbers" style="opacity:.75;font-variant-numeric:tabular-nums;"></span>
            </div>
            <div style="position:relative;height:10px;border-radius:5px;background:rgba(127,127,127,.18);overflow:hidden;">
              <div data-part="bar" style="height:100%;width:0;transition:width .15s linear;"></div>
              <div data-part="peak" style="position:absolute;top:0;bottom:0;width:2px;background:rgba(255,255,255,.85);box-shadow:0 0 0 1px rgba(0,0,0,.35);transition:left .15s linear;"></div>
            </div>
          </div>`).join("");
      }
      const names = { mic: t("meterMic"), system: t("meterSystem") };
      keys.forEach(k => {
        const m = meters[k];
        const part = name => host.querySelector(`[data-meter="${k}"] [data-part="${name}"]`);
        part("name").textContent = names[k] || k;
        // The verdict covers the whole recording and decides the colour; the
        // thresholds live on the Python side. Only the length is the moment.
        part("verdict").textContent = m.silent ? t("meterSilent") : (m.weak ? t("meterWeak") : t("meterOk"));
        part("numbers").textContent = t("meterNow") + " " + meterLabel(m.live_rms_db)
          + " · " + t("meterAvg") + " " + meterLabel(m.rms_db)
          + " / " + t("meterPeak") + " " + meterLabel(m.peak_db);
        const bar = part("bar");
        bar.style.width = (meterFraction(m.live_rms_db) * 100).toFixed(1) + "%";
        bar.style.background = m.silent ? "#6b7280" : (m.weak ? "#f59e0b" : "#22c55e");
        const peak = part("peak");
        const at = meterFraction(m.live_peak_db);
        peak.style.left = `calc(${(at * 100).toFixed(1)}% - 2px)`;
        peak.style.opacity = at > 0 ? 1 : 0;
      });
    }

    // The meter has its own short poll, because the full status is far too heavy
    // to ask for this often. It waits for each answer before asking again, and
    // it only runs while something is being recorded in a visible tab.
    let levelsPolling = false;
    async function pollLevels() {
      if (levelsPolling) return;
      levelsPolling = true;
      try {
        while (currentState && currentState.state === "recording" && !document.hidden) {
          const resp = await fetch("/api/levels");
          if (!resp.ok) break;
          const data = await resp.json();
          if (reloadIfStale(data)) return;
          if (data.state !== "recording") { refreshStatus(); break; }
          renderLevelMeters(data.channel_meters || {});
          await new Promise(done => setTimeout(done, 150));
        }
      } catch (e) {
        console.error(e);
      } finally {
        levelsPolling = false;
      }
    }
    document.addEventListener("visibilitychange", () => { if (!document.hidden) refreshStatus(); });

    // A page outlives the daemon that served it. After a restart its CSRF token
    // is refused and its code may be a version behind, and nothing on screen says
    // so. The daemon names its run in every answer; a different name means reload.
    function reloadIfStale(data) {
      if (!data.instance_id || data.instance_id === INSTANCE_ID) return false;
      const draft = readNotesDraft();
      if (draft) writeNotesDraft(draft.text, draft.recording, true);
      sessionStorage.setItem("zabit_title_draft", document.getElementById("manualTitle").value);
      location.reload();
      return true;
    }

    // Live notes are kept in the browser as well, under the recording they were
    // written for. The daemon holds them in memory only, so a restart would
    // otherwise lose them along with the page.
    const NOTES_DRAFT = "zabit_notes_draft";
    const RESTART_DRAFT_MS = 30 * 60 * 1000;
    let notesRecording = null;
    function readNotesDraft() {
      try { return JSON.parse(localStorage.getItem(NOTES_DRAFT)); } catch (e) { return null; }
    }
    function writeNotesDraft(text, recording, restarted) {
      localStorage.setItem(NOTES_DRAFT, JSON.stringify({ text, recording, restarted: !!restarted, at: Date.now() }));
    }
    function syncNotesWithRecording(data) {
      const recording = data.state === "recording" ? data.active_recording : null;
      if (recording === notesRecording) return;
      const input = document.getElementById("liveNotesInput");
      // Whatever is still waiting to be sent belongs to the previous recording.
      if (notesTimer) { clearTimeout(notesTimer); notesTimer = null; }
      const finished = notesRecording !== null;
      notesRecording = recording;
      document.getElementById("notesSavedHint").textContent = "";
      if (finished) localStorage.removeItem(NOTES_DRAFT);
      input.value = "";
      if (!recording) return;
      const draft = readNotesDraft();
      // Another recording's draft is only offered right after a restart, when
      // the meeting is the same one and only its file is new.
      const mine = draft && draft.text && (draft.recording === recording
        || (draft.restarted && Date.now() - draft.at < RESTART_DRAFT_MS));
      input.value = mine ? draft.text : (data.live_notes || "");
      if (mine && draft.text !== data.live_notes) scheduleNotesSync();
    }

    function renderPrivacy(p) {
      const parts = [];
      if (p.llm_providers.length) parts.push(t("privacyLlm") + ": " + p.llm_providers.join(", "));
      if (p.audio_api) parts.push(t("privacyAudio") + ": " + p.audio_api);
      const badge = document.getElementById("privacyBadge");
      badge.textContent = parts.join(" + ") || t("privacyLocal");
      badge.style.color = p.external ? "var(--warn)" : "var(--ok)";
      badge.style.borderColor = badge.style.color;
      const box = document.getElementById("offlineMode");
      box.checked = p.offline;
      box.disabled = p.forced;
    }

    async function toggleOffline() {
      const box = document.getElementById("offlineMode");
      try {
        // Applies immediately, without waiting for Save Settings.
        updateStatusUI(await apiPost("/api/config", { general: { offline: box.checked } }));
        showToast(t("toastSaved"));
      } catch (err) {
        box.checked = !box.checked;
        showToast("Error: " + err.message);
      }
    }

    function updateStatusUI(data) {
      if (reloadIfStale(data)) return;
      currentState = data;
      syncNotesWithRecording(data);
      renderPrivacy(data.privacy);

      const dot = document.getElementById("stateDot");
      const lbl = document.getElementById("stateLabel");
      dot.className = "dot " + data.state;
      lbl.textContent = data.state === "recording"
        ? t("stateRecording")
        : (data.state === "processing" ? t("stateProcessing") : t("stateIdle"));

      document.getElementById("btnStart").classList.toggle("hidden", data.state === "recording");
      document.getElementById("btnStop").classList.toggle("hidden", data.state !== "recording");
      document.getElementById("liveNotesCard").classList.toggle("hidden", data.state !== "recording");

      // Channel levels, live while recording and kept after it: a warning line
      // is marked so a weak or silent channel is not read as ordinary text.
      const levelsCard = document.getElementById("levelsCard");
      const levels = data.channel_levels || "";
      levelsCard.classList.toggle("hidden", !levels);
      if (levels) {
        const body = document.getElementById("levelsBody");
        body.textContent = levels;
        body.style.color = levels.indexOf("[UYARI]") >= 0 ? "var(--danger, #ef4444)" : "";
      }
      renderLevelMeters(data.channel_meters || {});
      if (data.state === "recording") pollLevels();

      // Processing stage progress bar
      const stageBar = document.getElementById("stageBar");
      // Shown while recording too: the previous meeting may still be on its way.
      const processing = data.processing_count > 0;
      stageBar.classList.toggle("hidden", !processing);
      if (processing) {
        const st = data.processing_stage || "transcribing";
        const order = ["transcribing", "summarizing", "writing"];
        const curIdx = Math.max(0, order.indexOf(st));
        ["stageTranscribing", "stageSummarizing", "stageWriting"].forEach((id, idx) => {
          const el = document.getElementById(id);
          el.classList.toggle("done", idx < curIdx);
          el.classList.toggle("active", idx === curIdx);
        });
      }

      // Last summary preview card
      const prevCard = document.getElementById("summaryPreviewCard");
      if (data.last_summary_markdown) {
        prevCard.classList.remove("hidden");
        document.getElementById("summaryPreviewBody").textContent = data.last_summary_markdown;
        document.getElementById("previewPath").textContent = data.last_report ? data.last_report.note_path : "";
      } else {
        prevCard.classList.add("hidden");
      }

      const hw = data.hardware;
      const gpuText = hw.gpu ? `${hw.gpu.name} (${hw.gpu.vram_mb} MB VRAM)` : t("hwNoGpu");
      document.getElementById("hwBanner").innerHTML =
        `<span><strong>${t("hwLabel")}:</strong> ${hw.os_name} · ${hw.cpu_cores} cores · ${gpuText}</span>` +
        `<span><strong>${t("hwRecommended")}:</strong> ${hw.recommended_profile} (${hw.recommended_compute_type})</span>`;

      const res = data.resolved_whisper;
      document.getElementById("resolvedBadge").textContent =
        res.backend === "api"
          ? `API · ${res.api_model}`
          : `${res.profile} · ${res.model} (${res.device}/${res.compute_type})`;

      const g = data.google;
      const gBadge = document.getElementById("googleBadge");
      const gBtn = document.getElementById("btnGoogleLogin");
      const gOut = document.getElementById("btnGoogleLogout");
      document.getElementById("googleError").textContent = g.auth_error || "";

      if (g.auth_in_progress) {
        gBadge.innerHTML = `<span class="dot processing"></span>${t("gWaiting")}`;
        gBtn.disabled = true;
      } else if (g.is_authenticated) {
        gBadge.innerHTML = `<span class="dot ok"></span>${t("gConnected")}`;
        gBtn.textContent = t("btnGoogleReauth");
        gBtn.disabled = false;
        gOut.classList.remove("hidden");
        document.getElementById("googleHint").textContent = t("gHintConnected");
      } else if (g.has_credentials) {
        gBadge.innerHTML = `<span class="dot idle"></span>${t("gNotSignedIn")}`;
        gBtn.textContent = t("btnGoogleSignIn");
        gBtn.disabled = false;
        gOut.classList.add("hidden");
        document.getElementById("googleHint").textContent = t("gHintReady");
      } else {
        gBadge.innerHTML = `<span class="dot processing"></span>${t("gMissingCreds")}`;
        gBtn.textContent = t("btnGoogleSignIn");
        gBtn.disabled = true;
        gOut.classList.add("hidden");
        document.getElementById("googleHint").innerHTML = t("gHintMissing");
      }

      const info = document.getElementById("lastReportInfo");
      if (data.last_error) {
        info.textContent = "Error: " + data.last_error;
        info.style.color = "var(--danger)";
      } else if (data.last_report) {
        info.textContent = `${data.last_report.note_path} (+${data.last_report.tasks_added} tasks)`;
        info.style.color = "var(--muted)";
      }

      if (!initialLoaded) {
        initialLoaded = true;
        const c = data.config;
        if (!localStorage.getItem("zabit_ui_lang") && c.general.language === "tr") {
          uiLang = "tr";
        }
        selectedWhisperBackend = c.whisper.backend;
        selectedWhisperProfile = c.whisper.profile;
        renderProfiles(data.profiles, hw.recommended_profile);
        setWhisperBackend(c.whisper.backend);
        document.getElementById("whisperModel").value = c.whisper.model || "small";
        document.getElementById("whisperDevice").value = c.whisper.device || "auto";
        document.getElementById("whisperCompute").value = c.whisper.compute_type || "auto";
        document.getElementById("vadFilter").checked = !!c.whisper.vad_filter;
        document.getElementById("dualChannel").checked = !!c.whisper.dual_channel;
        document.getElementById("apiBaseUrl").value = c.whisper.api_base_url;
        document.getElementById("apiModel").value = c.whisper.api_model;
        document.getElementById("apiKeyEnv").value = c.whisper.api_key_env;

        document.getElementById("calPoll").value = c.calendar.poll_interval_seconds;
        document.getElementById("calLead").value = c.calendar.lead_minutes;
        document.getElementById("calEnabled").checked = !!c.calendar.enabled;
        document.getElementById("calFilter").checked = !!c.calendar.only_with_link_or_attendees;

        document.getElementById("recorderBackend").value = c.recorder.backend;
        document.getElementById("obsHost").value = c.recorder.obs_host;
        document.getElementById("obsPort").value = c.recorder.obs_port;
        document.getElementById("retentionDays").value = c.recorder.retention_days ?? 14;
        document.getElementById("autoDetectCalls").checked = c.recorder.auto_detect_calls !== false;
        loadAudioDevices(c.recorder.mic_device, c.recorder.monitor_device);
        toggleObsFields();

        document.getElementById("selfName").value = c.general.self_name;
        document.getElementById("language").value = c.general.language;
        document.getElementById("vaultPath").value = c.vault.path;
        document.getElementById("meetingsSubdir").value = c.vault.meetings_subdir || "Meetings";
        document.getElementById("autoSync").checked = !!c.vault.auto_sync;

        if (c.claude) {
          document.getElementById("sumProvider").value = c.claude.provider || "claude";
          document.getElementById("sumFallbacks").value = (c.claude.fallback_providers || []).join(", ");
          document.getElementById("ollamaModel").value = c.claude.ollama_model || "qwen2.5:7b";
          document.getElementById("saveDraftOnFail").checked = c.claude.save_draft_on_failure !== false;
        }
        applyI18n();
      } else {
        renderProfiles(data.profiles, hw.recommended_profile);
      }
    }

    async function refreshStatus() {
      try {
        const resp = await fetch("/api/status");
        const data = await resp.json();
        updateStatusUI(data);
      } catch (e) {
        console.error(e);
      }
    }

    async function refreshRecordings() {
      try {
        const resp = await fetch("/api/recordings");
        const data = await resp.json();
        const box = document.getElementById("recordingsList");
        const list = data.recordings || [];
        if (!list.length) {
          box.innerHTML = `<span class="hint">${t("noRecordings")}</span>`;
          return;
        }
        box.innerHTML = list.map(r => {
          const sizeStr = r.size_kb >= 1024 ? (r.size_kb / 1024).toFixed(1) + " MB" : r.size_kb + " KB";
          const cached = r.has_transcript ? `<span class="tag-ok">${t("cachedBadge")}</span>` : "";
          const safeName = r.filename.replace(/'/g, "\\'");
          return `
            <div class="rec-item">
              <div class="rec-meta">
                <strong>${r.filename}</strong>
                <span class="hint">${sizeStr}</span>
                ${cached}
              </div>
              <button class="btn btn-sm" onclick="reprocessRecording('${safeName}')">${t("btnReprocess")}</button>
            </div>
          `;
        }).join("");
      } catch (e) {
        console.error(e);
      }
    }

    async function reprocessRecording(filename) {
      try {
        await apiPost("/api/recordings/reprocess", { filename });
        showToast(t("toastReprocess"));
        await refreshStatus();
      } catch (err) {
        showToast("Error: " + err.message);
      }
    }

    async function saveSettings() {
      const payload = {
        general: {
          self_name: document.getElementById("selfName").value.trim() || "Me",
          language: document.getElementById("language").value,
        },
        vault: {
          path: document.getElementById("vaultPath").value.trim(),
          meetings_subdir: document.getElementById("meetingsSubdir").value.trim() || "Meetings",
          auto_sync: document.getElementById("autoSync").checked,
        },
        recorder: {
          backend: document.getElementById("recorderBackend").value,
          mic_device: document.getElementById("micDevice").value,
          monitor_device: document.getElementById("monitorDevice").value,
          obs_host: document.getElementById("obsHost").value.trim() || "127.0.0.1",
          obs_port: parseInt(document.getElementById("obsPort").value, 10) || 4455,
          obs_password: document.getElementById("obsPassword").value,
          retention_days: parseInt(document.getElementById("retentionDays").value, 10) || 0,
          auto_detect_calls: document.getElementById("autoDetectCalls").checked,
        },
        whisper: {
          backend: selectedWhisperBackend,
          profile: selectedWhisperProfile,
          model: selectedWhisperProfile === "custom" ? document.getElementById("whisperModel").value : null,
          device: selectedWhisperProfile === "custom" ? document.getElementById("whisperDevice").value : null,
          compute_type: selectedWhisperProfile === "custom" ? document.getElementById("whisperCompute").value : null,
          vad_filter: document.getElementById("vadFilter").checked,
          dual_channel: document.getElementById("dualChannel").checked,
          api_base_url: document.getElementById("apiBaseUrl").value.trim(),
          api_model: document.getElementById("apiModel").value.trim(),
          api_key_env: document.getElementById("apiKeyEnv").value.trim(),
        },
        calendar: {
          enabled: document.getElementById("calEnabled").checked,
          poll_interval_seconds: parseInt(document.getElementById("calPoll").value, 10) || 60,
          lead_minutes: parseInt(document.getElementById("calLead").value, 10) || 1,
          only_with_link_or_attendees: document.getElementById("calFilter").checked,
        },
        claude: {
          provider: document.getElementById("sumProvider").value,
          fallback_providers: document.getElementById("sumFallbacks").value
            .split(",")
            .map(s => s.trim())
            .filter(Boolean),
          ollama_model: document.getElementById("ollamaModel").value.trim() || "qwen2.5:7b",
          save_draft_on_failure: document.getElementById("saveDraftOnFail").checked,
        },
      };
      try {
        const data = await apiPost("/api/config", payload);
        updateStatusUI(data);
        showToast(t("toastSaved"));
      } catch (err) {
        showToast("Error: " + err.message);
      }
    }

    async function uploadCredentials(input) {
      const file = input.files && input.files[0];
      if (!file) return;
      const text = await file.text();
      try {
        await apiPost("/api/google/credentials", { content: text });
        showToast(t("toastCredsSaved"));
        await refreshStatus();
      } catch (err) {
        showToast("Error: " + err.message);
      } finally {
        input.value = "";
      }
    }

    async function googleLogin() {
      try {
        await apiPost("/api/google/login", {});
        showToast(t("toastLoginStarted"));
        await refreshStatus();
      } catch (err) {
        showToast("Error: " + err.message);
      }
    }

    async function googleLogout() {
      try {
        await apiPost("/api/google/logout", {});
        showToast(t("toastLoggedOut"));
        await refreshStatus();
      } catch (err) {
        showToast("Error: " + err.message);
      }
    }

    async function startRecording() {
      try {
        const title = document.getElementById("manualTitle").value.trim();
        await apiPost("/api/recording/start", { title });
        showToast(t("toastRecStarted"));
        await refreshStatus();
      } catch (err) {
        showToast("Error: " + err.message);
      }
    }

    async function stopRecording() {
      try {
        // The last words typed may still be waiting for the debounce.
        if (notesTimer) {
          clearTimeout(notesTimer);
          notesTimer = null;
          await apiPost("/api/notes", { notes: document.getElementById("liveNotesInput").value });
        }
        await apiPost("/api/recording/stop", {});
        showToast(t("toastRecStopped"));
        await refreshStatus();
        setTimeout(refreshRecordings, 1500);
      } catch (err) {
        showToast("Error: " + err.message);
      }
    }

    document.getElementById("manualTitle").value = sessionStorage.getItem("zabit_title_draft") || "";
    sessionStorage.removeItem("zabit_title_draft");
    applyI18n();
    refreshStatus();
    refreshRecordings();
    setInterval(refreshStatus, 2500);
  </script>
</body>
</html>
"""


def render_dashboard_html(csrf_token: str, instance_id: str = "") -> str:
    return HTML_TEMPLATE.replace("__CSRF_TOKEN__", csrf_token).replace(
        "__INSTANCE_ID__", instance_id
    )
