"""Self-contained offline HTML/CSS/JS dashboard for zabit."""

from __future__ import annotations

HTML_TEMPLATE = """<!doctype html>
<html lang="tr">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Zabıt — Kontrol Paneli</title>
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
      max-width: 1080px;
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
      font-size: 20px;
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
      .span-6 { grid-column: span 6; }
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
    .hint {
      font-size: 12px;
      color: var(--muted);
    }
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
        <span class="badge"><span id="stateDot" class="dot idle"></span><span id="stateLabel">Yükleniyor...</span></span>
        <input type="text" id="manualTitle" placeholder="Toplantı başlığı (isteğe bağlı)" style="width: 210px;" />
        <button id="btnStart" class="btn btn-primary" onclick="startRecording()">Kaydı Başlat</button>
        <button id="btnStop" class="btn btn-danger hidden" onclick="stopRecording()">Durdur &amp; İşle</button>
      </div>
    </header>

    <div class="grid">
      <!-- WHISPER CARD -->
      <section class="card span-7">
        <h2>
          <span>Whisper Transkripsiyon Seçenekleri</span>
          <span id="resolvedBadge" class="badge" style="font-size: 11px;">—</span>
        </h2>
        <p class="sub">Donanımına göre yerel CPU/GPU profili seç veya OpenAI-uyumlu API kullan.</p>

        <div id="hwBanner" class="hw-banner">Donanım taranıyor...</div>

        <div class="tabs">
          <button id="tabLocal" class="tab active" onclick="setWhisperBackend('local')">Yerel (faster-whisper)</button>
          <button id="tabApi" class="tab" onclick="setWhisperBackend('api')">API (Groq / OpenAI / GPU Sunucu)</button>
        </div>

        <div id="panelLocal">
          <div id="profilesGrid" class="profiles-grid"></div>

          <div id="customWhisperRow" class="row hidden">
            <label class="field">Model
              <select id="whisperModel">
                <option value="tiny">tiny (en hızlı)</option>
                <option value="base">base</option>
                <option value="small">small (CPU önerilen)</option>
                <option value="medium">medium (CPU dengeli)</option>
                <option value="large-v3-turbo">large-v3-turbo (GPU önerilen)</option>
                <option value="large-v3">large-v3 (en yüksek doğruluk)</option>
              </select>
            </label>
            <label class="field">Cihaz
              <select id="whisperDevice">
                <option value="auto">auto</option>
                <option value="cpu">cpu</option>
                <option value="cuda">cuda (NVIDIA)</option>
              </select>
            </label>
            <label class="field">Precision (compute_type)
              <select id="whisperCompute">
                <option value="auto">auto</option>
                <option value="int8">int8 (CPU)</option>
                <option value="float16">float16 (GPU 8GB+)</option>
                <option value="int8_float16">int8_float16 (GPU 4-6GB)</option>
              </select>
            </label>
          </div>

          <div class="checks">
            <label><input type="checkbox" id="vadFilter" checked /> Silero VAD (sessizlikleri atla, halüsinasyonu önle)</label>
            <label><input type="checkbox" id="dualChannel" checked /> Çift kanal konuşmacı ayrımı (Sol=Sen, Sağ=Karşı Taraf)</label>
          </div>
        </div>

        <div id="panelApi" class="hidden">
          <div class="quick-presets">
            <button type="button" onclick="applyApiPreset('groq')">Groq (whisper-large-v3-turbo)</button>
            <button type="button" onclick="applyApiPreset('openai')">OpenAI (whisper-1)</button>
            <button type="button" onclick="applyApiPreset('localgpu')">Self-hosted GPU Sunucu</button>
          </div>
          <div class="row">
            <label class="field">Base URL
              <input type="text" id="apiBaseUrl" />
            </label>
            <label class="field">Model
              <input type="text" id="apiModel" />
            </label>
            <label class="field">API Key Ortam Değişkeni
              <input type="text" id="apiKeyEnv" />
            </label>
          </div>
        </div>
      </section>

      <!-- GOOGLE CALENDAR CARD -->
      <section class="card span-5">
        <h2>
          <span>Google Calendar</span>
          <span id="googleBadge" class="badge"><span class="dot idle"></span>Kontrol ediliyor</span>
        </h2>
        <p class="sub">Salt okunur (<code>calendar.readonly</code>) OAuth2 bağlantısı.</p>

        <div class="google-box">
          <div id="googleHint" class="hint">Google Cloud Desktop OAuth <code>credentials.json</code> dosyasını yükleyip giriş yap.</div>
          <div class="google-actions">
            <input type="file" id="credsFile" accept=".json" class="hidden" onchange="uploadCredentials(this)" />
            <button class="btn" onclick="document.getElementById('credsFile').click()">credentials.json Yükle</button>
            <button id="btnGoogleLogin" class="btn btn-google" onclick="googleLogin()">Google ile Giriş Yap</button>
            <button id="btnGoogleLogout" class="btn hidden" onclick="googleLogout()">Çıkış</button>
          </div>
          <div id="googleError" class="hint" style="color: var(--danger);"></div>
        </div>

        <div class="row">
          <label class="field">Kontrol Aralığı (sn)
            <input type="number" id="calPoll" min="15" max="600" value="60" />
          </label>
          <label class="field">Ön Bildirim (dk)
            <input type="number" id="calLead" min="0" max="15" value="1" />
          </label>
        </div>
        <div class="checks">
          <label><input type="checkbox" id="calEnabled" checked /> Takvim izleyici aktif</label>
          <label><input type="checkbox" id="calFilter" checked /> Yalnız toplantı linki veya 2+ katılımcı</label>
        </div>
      </section>

      <!-- RECORDER & VAULT CARD -->
      <section class="card span-12">
        <h2>Ses Kayıt Motoru &amp; Not Kasası (Obsidian / Markdown)</h2>
        <p class="sub">Hem Windows hem Linux'ta aynı ayar dosyasıyla çalışır.</p>
        <div class="row">
          <label class="field">Ses Kayıt Motoru
            <select id="recorderBackend" onchange="toggleObsFields()">
              <option value="native">Native (Linux PipeWire / Windows WASAPI)</option>
              <option value="obs">OBS Studio (obs-websocket v5)</option>
            </select>
          </label>
          <label class="field">Kendi Adın (Sol Kanal &amp; Görev Sahibi)
            <input type="text" id="selfName" />
          </label>
          <label class="field">Dil
            <select id="language">
              <option value="tr">Türkçe (tr)</option>
              <option value="en">İngilizce (en)</option>
              <option value="auto">Otomatik (auto)</option>
            </select>
          </label>
          <label class="field">Vault Yolu (Obsidian / Markdown)
            <input type="text" id="vaultPath" />
          </label>
        </div>

        <div id="obsRow" class="row hidden">
          <label class="field">OBS WebSocket Host
            <input type="text" id="obsHost" value="127.0.0.1" />
          </label>
          <label class="field">OBS Port
            <input type="number" id="obsPort" value="4455" />
          </label>
          <label class="field">OBS Parola
            <input type="password" id="obsPassword" placeholder="Değiştirmek için gir" />
          </label>
        </div>

        <div class="checks">
          <label><input type="checkbox" id="autoSync" checked /> Toplantı notu sonrası otomatik <code>beyin.py sync</code></label>
        </div>

        <hr style="border:none;border-top:1px solid var(--border);margin:16px 0;" />
        <h2 style="margin-bottom:4px;">Özetleyici &amp; Limit Koruması (Fallback)</h2>
        <p class="sub">Claude limiti dolarsa sıradaki yedek özetleyiciye geçer; hepsi başarısızsa ham transkripti Inbox'a taslak olarak kaydeder.</p>

        <div class="row">
          <label class="field">Birincil Özetleyici
            <select id="sumProvider">
              <option value="claude">Claude CLI (claude -p)</option>
              <option value="codex">Codex CLI (codex exec)</option>
              <option value="ollama">Yerel Ollama (limitsiz / offline)</option>
              <option value="openai-api">OpenAI-uyumlu API</option>
            </select>
          </label>
          <label class="field">Yedek Sırası (virgülle)
            <input type="text" id="sumFallbacks" placeholder="codex, ollama" />
          </label>
          <label class="field">Ollama Model (yedek / yerel)
            <input type="text" id="ollamaModel" placeholder="qwen2.5:7b" />
          </label>
        </div>
        <div class="checks">
          <label><input type="checkbox" id="saveDraftOnFail" checked /> Tüm özetleyiciler başarısız olursa ham transkripti Inbox'a taslak olarak yaz</label>
        </div>

        <div class="footer-bar">
          <span id="lastReportInfo" class="hint"></span>
          <button class="btn btn-primary" onclick="saveSettings()">Ayarları Kaydet</button>
        </div>
      </section>
    </div>
  </div>

  <div id="toast" class="toast"></div>

  <script>
    const CSRF_TOKEN = "__CSRF_TOKEN__";
    let currentState = null;
    let selectedWhisperBackend = "local";
    let selectedWhisperProfile = "auto";
    let initialLoaded = false;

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
      if (!resp.ok) {
        throw new Error(data.error || ("HTTP " + resp.status));
      }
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
          badge: "Önerilen: " + recommended,
          desc: "Donanımı algılayıp GPU varsa CUDA, yoksa CPU int8 seçer."
        },
        ...profiles.map(p => ({
          name: p.name,
          badge: p.model + " · " + p.device,
          desc: p.description
        })),
        {
          name: "custom",
          badge: "Manuel",
          desc: "Model, cihaz (CPU/CUDA) ve precision değerlerini elle seç."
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

    function updateStatusUI(data) {
      currentState = data;

      // Top state badge
      const dot = document.getElementById("stateDot");
      const lbl = document.getElementById("stateLabel");
      dot.className = "dot " + data.state;
      lbl.textContent = data.state === "recording" ? "Kayıtta" : (data.state === "processing" ? "İşleniyor..." : "Beklemede");

      document.getElementById("btnStart").classList.toggle("hidden", data.state !== "idle");
      document.getElementById("btnStop").classList.toggle("hidden", data.state !== "recording");

      // Hardware banner
      const hw = data.hardware;
      const gpuText = hw.gpu ? `${hw.gpu.name} (${hw.gpu.vram_mb} MB VRAM)` : "NVIDIA GPU yok (CPU modu)";
      document.getElementById("hwBanner").innerHTML =
        `<span><strong>Donanım:</strong> ${hw.os_name} · ${hw.cpu_cores} çekirdek · ${gpuText}</span>` +
        `<span><strong>Önerilen:</strong> ${hw.recommended_profile} (${hw.recommended_compute_type})</span>`;

      const res = data.resolved_whisper;
      document.getElementById("resolvedBadge").textContent =
        res.backend === "api"
          ? `API · ${res.api_model}`
          : `${res.profile} · ${res.model} (${res.device}/${res.compute_type})`;

      // Google Calendar badge
      const g = data.google;
      const gBadge = document.getElementById("googleBadge");
      const gBtn = document.getElementById("btnGoogleLogin");
      const gOut = document.getElementById("btnGoogleLogout");
      document.getElementById("googleError").textContent = g.auth_error || "";

      if (g.auth_in_progress) {
        gBadge.innerHTML = '<span class="dot processing"></span>Tarayıcıda onay bekleniyor...';
        gBtn.disabled = true;
      } else if (g.is_authenticated) {
        gBadge.innerHTML = '<span class="dot ok"></span>Bağlı';
        gBtn.textContent = "Yeniden Yetkilendir";
        gBtn.disabled = false;
        gOut.classList.remove("hidden");
        document.getElementById("googleHint").textContent = "Google Calendar salt-okunur bağlantısı aktif.";
      } else if (g.has_credentials) {
        gBadge.innerHTML = '<span class="dot idle"></span>Giriş yapılmadı';
        gBtn.textContent = "Google ile Giriş Yap";
        gBtn.disabled = false;
        gOut.classList.add("hidden");
        document.getElementById("googleHint").textContent = "credentials.json hazır — Google ile giriş yapabilirsin.";
      } else {
        gBadge.innerHTML = '<span class="dot processing"></span>credentials.json eksik';
        gBtn.textContent = "Google ile Giriş Yap";
        gBtn.disabled = true;
        gOut.classList.add("hidden");
        document.getElementById("googleHint").innerHTML = "Önce Google Cloud Desktop OAuth <code>credentials.json</code> dosyasını yükle.";
      }

      // Last report
      const info = document.getElementById("lastReportInfo");
      if (data.last_error) {
        info.textContent = "Son hata: " + data.last_error;
        info.style.color = "var(--danger)";
      } else if (data.last_report) {
        info.textContent = `Son not: ${data.last_report.note_path} (+${data.last_report.tasks_added} onay bekleyen görev)`;
        info.style.color = "var(--muted)";
      }

      if (!initialLoaded) {
        initialLoaded = true;
        const c = data.config;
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
        toggleObsFields();

        document.getElementById("selfName").value = c.general.self_name;
        document.getElementById("language").value = c.general.language;
        document.getElementById("vaultPath").value = c.vault.path;
        document.getElementById("autoSync").checked = !!c.vault.auto_sync;

        if (c.claude) {
          document.getElementById("sumProvider").value = c.claude.provider || "claude";
          document.getElementById("sumFallbacks").value = (c.claude.fallback_providers || []).join(", ");
          document.getElementById("ollamaModel").value = c.claude.ollama_model || "qwen2.5:7b";
          document.getElementById("saveDraftOnFail").checked = c.claude.save_draft_on_failure !== false;
        }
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

    async function saveSettings() {
      const payload = {
        general: {
          self_name: document.getElementById("selfName").value.trim() || "Me",
          language: document.getElementById("language").value,
        },
        vault: {
          path: document.getElementById("vaultPath").value.trim(),
          auto_sync: document.getElementById("autoSync").checked,
        },
        recorder: {
          backend: document.getElementById("recorderBackend").value,
          obs_host: document.getElementById("obsHost").value.trim() || "127.0.0.1",
          obs_port: parseInt(document.getElementById("obsPort").value, 10) || 4455,
          obs_password: document.getElementById("obsPassword").value,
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
        showToast("Ayarlar kaydedildi.");
      } catch (err) {
        showToast("Hata: " + err.message);
      }
    }

    async function uploadCredentials(input) {
      const file = input.files && input.files[0];
      if (!file) return;
      const text = await file.text();
      try {
        await apiPost("/api/google/credentials", { content: text });
        showToast("credentials.json kaydedildi.");
        await refreshStatus();
      } catch (err) {
        showToast("Hata: " + err.message);
      } finally {
        input.value = "";
      }
    }

    async function googleLogin() {
      try {
        await apiPost("/api/google/login", {});
        showToast("Google giriş penceresi tarayıcıda açılıyor...");
        await refreshStatus();
      } catch (err) {
        showToast("Hata: " + err.message);
      }
    }

    async function googleLogout() {
      try {
        await apiPost("/api/google/logout", {});
        showToast("Google Calendar bağlantısı kesildi.");
        await refreshStatus();
      } catch (err) {
        showToast("Hata: " + err.message);
      }
    }

    async function startRecording() {
      try {
        const title = document.getElementById("manualTitle").value.trim();
        await apiPost("/api/recording/start", { title });
        showToast("Kayıt başladı.");
        await refreshStatus();
      } catch (err) {
        showToast("Hata: " + err.message);
      }
    }

    async function stopRecording() {
      try {
        await apiPost("/api/recording/stop", {});
        showToast("Kayıt durduruldu, Whisper ve Claude işliyor...");
        await refreshStatus();
      } catch (err) {
        showToast("Hata: " + err.message);
      }
    }

    refreshStatus();
    setInterval(refreshStatus, 2500);
  </script>
</body>
</html>
"""


def render_dashboard_html(csrf_token: str) -> str:
    return HTML_TEMPLATE.replace("__CSRF_TOKEN__", csrf_token)
