// The night panel: Zabit's state in, the room and its side panel out.
// Texts are Turkish in the code; english.js holds the translation of each one.
"use strict";
(() => {
  const DRAFT = "zabit_notes_draft"; // shared with the classic panel on purpose
  const RESTART_DRAFT_MS = 30 * 60 * 1000;
  const STATUS_MS = 2500, LIVE_MS = 500;

  // form field -> [config section, key, how the form value becomes the stored one]
  const same = (v) => v, number = (v) => { const n = Number(v); if (String(v).trim() === "" || !Number.isInteger(n)) throw new Error("Bu alana tam sayı yaz"); return n; };
  const orNull = (v) => (v === "auto" ? null : v);
  const FIELDS = {
    izle: ["calendar", "enabled", same], suz: ["calendar", "only_with_link_or_attendees", same], once: ["calendar", "lead_minutes", number], sik: ["calendar", "poll_interval_seconds", number],
    mik: ["recorder", "mic_device", same], sis: ["recorder", "monitor_device", same], kaydedici: ["recorder", "backend", same], oto: ["recorder", "auto_start_calls", same], sakla: ["recorder", "retention_days", number],
    obsAdres: ["recorder", "obs_host", same], obsPort: ["recorder", "obs_port", number], obsParola: ["recorder", "obs_password", same],
    yer: ["whisper", "backend", same], model: ["whisper", "profile", same], sessiz: ["whisper", "vad_filter", same], ayir: ["whisper", "dual_channel", same], cihaz: ["whisper", "device", orNull], hesap: ["whisper", "compute_type", orNull],
    apiAdres: ["whisper", "api_base_url", same], apiModel: ["whisper", "api_model", same], apiAnahtar: ["whisper", "api_key_env", same],
    dil: ["general", "language", same], ad: ["general", "self_name", same], tur: ["general", "ask_meeting_type", same],
    kasa: ["vault", "path", same], altKlasor: ["vault", "meetings_subdir", same], esitle: ["vault", "auto_sync", same],
    ozet: ["claude", "provider", same], yedek: ["claude", "fallback_providers", (v) => v.split(",").filter(Boolean)], taslak: ["claude", "save_draft_on_failure", same],
    ollamaModel: ["claude", "ollama_model", same], ozApi: ["claude", "api_base_url", same], ozModel: ["claude", "api_model", same], ozAnahtar: ["claude", "api_key_env", same],
  };
  // The server keeps the old value when one of these arrives empty, so say so instead.
  const REQUIRED = ["obsAdres", "apiAdres", "apiModel", "apiAnahtar", "ad", "kasa", "altKlasor", "ollamaModel", "ozApi", "ozModel", "ozAnahtar"];

  function formOf(status) {
    const f = {};
    for (const [k, [section, key]] of Object.entries(FIELDS)) f[k] = status.config[section][key];
    f.cihaz = f.cihaz || "auto"; f.hesap = f.hesap || "auto"; f.yedek = f.yedek.join(","); f.obsParola = "";
    f.oto = f.oto && status.config.recorder.auto_detect_calls;
    f.cevrimdisi = status.privacy.offline;
    return f;
  }
  function changes(before, after) {
    const body = {};
    for (const [k, [section, key, store]] of Object.entries(FIELDS)) {
      if (String(before[k]) === String(after[k])) continue;
      if (REQUIRED.includes(k) && !String(after[k]).trim()) throw new Error("Bu alan boş bırakılamaz");
      (body[section] ||= {})[key] = store(after[k]);
      if (k === "model" && before.model === "custom") body.whisper.model = null;
      // Recording on its own needs the call watch; turning it off only goes back to asking.
      if (k === "oto" && after.oto) body.recorder.auto_detect_calls = true;
    }
    return body;
  }

  async function ask(url, body) {
    const resp = await fetch(url, body === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": ZABIT.csrf }, body: JSON.stringify(body),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.error || "HTTP " + resp.status);
    return data;
  }

  class NightPanel extends NightScene {
    constructor() {
      super();
      const dil = localStorage.getItem("zabit_night_lang") || (navigator.language.startsWith("tr") ? "tr" : "en");
      document.documentElement.lang = dil;
      this.state = {
        st: null, live: null, koptu: false, mod: "bos", sn: 0, kesikBas: null, adim: 0, kuyruk: null, google: "bekliyor", zayif: false, isaretler: [], bosluk: [],
        sekme: "not", dil, baslik: "", notlar: "", notDurum: "", ara: "", kayitlar: null, yenile: null, aygit: { microphones: [], monitors: [] },
        bildirim: "", kopya: false, dene: "", mesgul: false, kf: null, f: {}, tur: {}, ktur: {}, sab: null,
      };
      this.yazilan = {}; // mark id -> label typed here and not yet stored
      this.hata = 0;
    }
    tr(x) { return (this.state.dil === "en" && NIGHT_ENGLISH[x]) || x; }

    basla0() {
      this.mq = window.matchMedia("(prefers-reduced-motion: reduce)");
      this.mount(document.getElementById("panel"), document.body);
      setInterval(() => { if (document.hidden) return; const d = this.state.mod; this.vurus = (this.vurus || 0) + 1; if (d === "kayit" || d === "isle" || this.kayan >= 0 || this.vurus % 2) this.ciz(); }, 100);
      setInterval(() => { if (!document.hidden) this.oyunKare(); }, 50);
      const loop = async (ms, job) => { for (;;) { if (!document.hidden) await job(); await new Promise((r) => setTimeout(r, ms)); } };
      loop(STATUS_MS, () => this.durumAl());
      loop(LIVE_MS, () => (this.state.mod === "kayit" ? this.canliAl() : null));
      document.addEventListener("visibilitychange", () => { if (!document.hidden) this.durumAl(); });
      this.kayitAl(); this.aygitAl();
    }

    // --- reading ---------------------------------------------------------------
    // A page outlives the daemon that served it; a new run refuses the old token.
    eskidi(data) {
      if (!data.instance_id || data.instance_id === ZABIT.instance) return false;
      const t = this.taslak(); if (t) this.taslakYaz(t.text, t.recording, true);
      location.reload(); return true;
    }
    async durumAl() {
      const no = (this.durumNo = (this.durumNo || 0) + 1);
      try {
        const st = await ask("/api/night/status");
        this.hata = 0;
        if (this.eskidi(st) || no !== this.durumNo) return; // a newer question is out
        this.isle(st);
      } catch (e) { if (++this.hata > 1) this.setState({ koptu: true }); }
    }
    isle(st) {
      // Until a language is picked here, a Turkish Zabit speaks Turkish in any browser.
      if (!this.state.st && !localStorage.getItem("zabit_night_lang") && st.config.general.language === "tr") { document.documentElement.lang = "tr"; this.setState({ dil: "tr" }); }
      const s = this.state, n = st.night, kayit = st.state === "recording", once = s.st;
      const isler = st.processing_count > 0, mod = kayit ? "kayit" : isler ? "isle" : this.gordu && st.last_report && !n.error ? "bitti" : "bos";
      if (isler) this.gordu = true;
      const yeni = { st, koptu: false, mod, adim: isler && !kayit ? n.stage * 3 + 1 : 0, kuyruk: isler && kayit ? n.stage * 15 + 7 : null };
      const g = st.google, t = n.calendar.state;
      yeni.google = g.auth_in_progress ? "bekliyor" : !g.is_authenticated ? (g.has_credentials ? "hazir" : g.credentials_unusable ? "gecersiz" : "yok") : t === "expired" ? "doldu" : t === "unreachable" ? "ulasilmiyor" : t === "unknown" ? "bakiliyor" : t === "offline" ? "cevrimdisi" : "bagli";
      if (kayit || once?.state === "recording") {
        if (kayit) {
          yeni.isaretler = n.marks.map((m) => ({ id: m.id, t: m.at, ad: this.yazilan[m.id] ?? m.label }));
          yeni.bosluk = (n.gaps || []).filter((b) => b.side !== "mic").map((b) => [b.at, b.seconds]);
        } else { yeni.kesikBas = null; yeni.zayif = false; yeni.zayifKapali = false; yeni.sisKapali = false; yeni.yedek = null; yeni.yedekKapali = false; yeni.iptalSor = false; }
      }
      if (s.kf === null) yeni.f = formOf(st); else yeni.f = { ...s.f, cevrimdisi: st.privacy.offline };
      if (once && s.kuyruk !== null && !isler && !n.error) this.haber("Önceki toplantının notu kasada");
      if (once?.google.auth_in_progress && !g.auth_in_progress && g.is_authenticated) this.haber("Google Takvim bağlandı");
      if (once && once.processing_count > st.processing_count) this.kayitAl();
      if (mod === "bitti" && s.mod === "isle") yeni.sekme = "not";
      this.setState(yeni);
      this.notEsle(st);
    }
    async canliAl() {
      const ad = this.izAd;
      try {
        const c = await ask("/api/night/live?since=" + (ad ? this.trail.length : 0));
        if (this.eskidi(c)) return;
        if (c.state !== "recording") return this.durumAl();
        // Another recording than the one asked about: what came is only its tail.
        if (c.recording !== ad) { this.izAd = c.recording; this.trail = []; if (ad) return; }
        this.trail = this.trail.slice(0, c.trace_from).concat(c.trace);
        const m = c.meters.mic, sis = c.meters.system;
        this.setState({ live: c, sn: c.elapsed, kesikBas: c.problem ? c.problem.since : null, zayif: !!m && c.elapsed > 20 && (m.weak || m.silent), sisYok: !!sis && c.elapsed > 60 && sis.silent, yedek: c.output_fallback || null });
      } catch (e) { /* the status loop reports a lost connection */ }
    }
    async kayitAl(elle) { try { this.setState({ kayitlar: (await ask("/api/night/recordings")).recordings, yenile: null }); if (elle) this.haber("Kayıt listesi yenilendi"); } catch (e) { if (elle) this.haber(e.message); } }
    async aygitAl() { try { this.setState({ aygit: await ask("/api/night/devices") }); } catch (e) { /* the saved choice stays selectable */ } }

    // --- notes -----------------------------------------------------------------
    taslak() { try { return JSON.parse(localStorage.getItem(DRAFT)); } catch (e) { return null; } }
    taslakYaz(text, recording, restarted) { localStorage.setItem(DRAFT, JSON.stringify({ text, recording, restarted: !!restarted, at: Date.now() })); }
    notEsle(st) {
      const kayit = st.state === "recording" ? st.active_recording : null;
      if (kayit === (this.notKayit ?? null)) return;
      clearTimeout(this.t7); const bitti = !!this.notKayit; this.notKayit = kayit;
      if (bitti) localStorage.removeItem(DRAFT);
      const eldeki = bitti ? "" : this.state.notlar; // typed before the recording started
      if (!kayit) return this.setState({ notlar: eldeki, notDurum: "" });
      const t = this.taslak(), benim = t && t.text && (t.recording === kayit || (t.restarted && Date.now() - t.at < RESTART_DRAFT_MS));
      const metin = benim ? t.text : [st.live_notes, eldeki].filter(Boolean).join("\n");
      this.yazilan = {}; this.setState({ notlar: metin, notDurum: "" });
      if (metin !== st.live_notes) this.notYolla(metin);
    }
    notYaz(metin) {
      this.setState({ notlar: metin, notDurum: this.notKayit ? "Kaydediliyor" : "" });
      if (!this.notKayit) return; // sent when the recording starts
      this.taslakYaz(metin, this.notKayit); clearTimeout(this.t7); this.t7 = setTimeout(() => this.notYolla(metin), 600);
    }
    async notYolla(metin) {
      clearTimeout(this.t7);
      try { await ask("/api/notes", { notes: metin }); if (this.state.notlar === metin) this.setState({ notDurum: "Kaydedildi" }); }
      catch (e) { this.setState({ notDurum: "Kaydedilemedi" }); }
    }

    // --- actions ---------------------------------------------------------------
    haber(m, ms = 3000) { this.setState({ bildirim: this.tr(m) }); clearTimeout(this.t5); this.t5 = setTimeout(() => this.setState({ bildirim: "" }), ms); }
    // One action at a time: a second click on "stop" must not start a recording.
    async yap(is, tamam) {
      if (this.state.mesgul) return false;
      this.setState({ mesgul: true });
      try { await is(); if (tamam) this.haber(tamam); return true; } catch (e) { this.haber(e.message, 6000); return false; } finally { this.setState({ mesgul: false }); this.durumAl(); }
    }
    basla() { return this.yap(async () => { await ask("/api/recording/start", { title: this.state.baslik.trim() }); this.setState({ baslik: "", sekme: "not", kopya: false, live: null, sn: 0 }); }); }
    iptalEt() { return this.yap(async () => { await ask("/api/recording/cancel", {}); this.setState({ iptalSor: false, live: null, sn: 0 }); }, "Kayıt silindi, özet yazılmayacak"); }
    bitir() {
      return this.yap(async () => {
        if (this.notKayit) await ask("/api/notes", { notes: this.state.notlar });
        for (const id of Object.keys(this.yazilan)) await this.isaretYolla(id);
        await ask("/api/recording/stop", {});
      });
    }
    async isaretle() {
      if (!this.mq.matches) this.kayan = 0;
      try { await ask("/api/marks/add", { label: this.tr("Önemli an") }); this.setState({ sekme: "not" }); } catch (e) { this.haber(e.message); }
      this.durumAl();
    }
    isaretYaz(id, ad) {
      this.yazilan[id] = ad; this.setState((s) => ({ isaretler: s.isaretler.map((i) => (i.id === id ? { ...i, ad } : i)) }));
      clearTimeout(this.t8); this.t8 = setTimeout(() => Object.keys(this.yazilan).forEach((k) => this.isaretYolla(k).catch((e) => this.haber(e.message))), 600);
    }
    async isaretYolla(id) { const ad = this.yazilan[id]; await ask("/api/marks/rename", { id: Number(id), label: ad }); if (this.yazilan[id] === ad) delete this.yazilan[id]; }
    async isaretSil(id) { delete this.yazilan[id]; try { await ask("/api/marks/remove", { id }); } catch (e) { this.haber(e.message); } this.durumAl(); }
    kaydet() {
      const { kf, f } = this.state; if (!this.kirli(this.state)) return this.haber("Bütün ayarlar kayıtlı");
      return this.yap(async () => { await ask("/api/config", changes(kf, f)); this.setState({ kf: null }); }, "Ayarlar kaydedildi");
    }
    cevrimdisi(v) { this.setState((s) => ({ f: { ...s.f, cevrimdisi: v } })); return this.yap(() => ask("/api/config", { general: { offline: v } })); }
    dilSec(d) { localStorage.setItem("zabit_night_lang", d); document.documentElement.lang = d; this.setState({ dil: d }); }
    googleGir() { return this.yap(() => ask("/api/google/login", {})); }
    async dosyaSec(e) {
      const dosya = e.target.files[0]; if (!dosya) return; const metin = await dosya.text(); e.target.value = "";
      this.yap(() => ask("/api/google/credentials", { content: metin }), "Kimlik dosyası kaydedildi");
    }
    async sesDene() {
      if (this.state.dene === "dinle") return; this.setState({ dene: "dinle" });
      try { const r = await ask("/api/audio/test", { source_id: this.state.f.mik }); this.setState({ dene: r.has_signal ? "var" : "yok" }); } catch (e) { this.setState({ dene: "" }); this.haber(e.message, 6000); }
    }
    async hopDene() {
      if (this.state.hop === "cal") return; this.setState({ hop: "cal" });
      try { const r = await ask("/api/audio/test-output", { monitor_id: this.state.f.sis }); this.setState({ hop: r.has_signal ? "var" : "yok" }); } catch (e) { this.setState({ hop: "" }); this.haber(e.message, 6000); }
    }
    // --- meeting types ----------------------------------------------------------
    // "Not a meeting" excludes the rest; any other pick takes it back out.
    turDegis(liste, k) { return k === "none" ? (liste.includes(k) ? [] : [k]) : liste.includes(k) ? liste.filter((x) => x !== k) : [...liste.filter((x) => x !== "none"), k]; }
    async turCanli(k) { try { await ask("/api/meeting/types", { types: this.turDegis(this.state.st.night.types.recording, k) }); } catch (e) { this.haber(e.message); } this.durumAl(); }
    turOnayla(kayit, turler) { return this.yap(async () => { await ask("/api/meeting/types", { recording: kayit, types: turler }); this.setState((s) => { const tur = { ...s.tur }; delete tur[kayit]; return { tur }; }); }, "Tür seçildi, özet yazılıyor"); }
    notAc(dosya) { return this.yap(() => ask("/api/recordings/open", { filename: dosya })); }
    turleOzetle(dosya, turler) { return this.yap(async () => { await ask("/api/recordings/reprocess", { filename: dosya, types: turler }); this.setState((s) => { const ktur = { ...s.ktur }; delete ktur[dosya]; return { ktur, yenile: dosya }; }); }, turler.length ? "Sıraya alındı, bu türlerle özetlenecek" : "Yeniden özetleniyor"); }
    // --- the person's own kinds and templates ------------------------------------
    sabAc(k) { this.setState({ sab: k ? { key: k.key, name: k.name, about: k.about, sections: k.sections.map((b) => [...b]), custom: k.custom, changed: k.changed } : { key: "", name: "", about: "", sections: [["", ""]], custom: true, changed: false } }); }
    sabYaz(alan, v) { this.setState((s) => ({ sab: { ...s.sab, [alan]: v } })); }
    sabBolum(i, j, v) { this.setState((s) => ({ sab: { ...s.sab, sections: s.sab.sections.map((b, n) => (n === i ? (j ? [b[0], v] : [v, b[1]]) : b)) } })); }
    sabKaydet() { const b = this.state.sab; return this.yap(async () => { await ask("/api/meeting/catalog", { key: b.key, name: b.name, about: b.about, sections: b.sections.filter((x) => x[0].trim()) }); this.setState({ sab: null }); }, "Tür kaydedildi"); }
    sabSil() { const b = this.state.sab; return this.yap(async () => { await ask("/api/meeting/catalog/remove", { key: b.key }); this.setState({ sab: null }); }, b.custom ? "Tür silindi" : "Tür ilk hâline döndü"); }
    turHatirlat() { this.haber("Önce toplantının türünü seç. Seçmeden özet yazılmaz, pencere de kapanmaz.", 7000); }
    kopyala() { navigator.clipboard.writeText(this.state.st.last_share_text).then(() => { this.setState({ kopya: true }); clearTimeout(this.t4); this.t4 = setTimeout(() => this.setState({ kopya: false }), 2500); }).catch(() => this.haber("Kopyalanamadı")); }

    // --- what the scene asks ---------------------------------------------------
    disari(s) { const p = s.st?.privacy, o = []; if (p?.audio_api) o.push(["ses", p.audio_api]); if (p?.llm_providers.length) o.push(["metin", p.llm_providers]); return o; }
    kirli(s) { return !!s.kf && Object.keys(FIELDS).some((k) => String(s.kf[k]) !== String(s.f[k])); }
    sorunSay(s) { return this.sorunlar(s).length; }
    baslik(x) { return x === "Manuel Toplantı" ? this.tr("Başlıksız toplantı") : x; }
    sorunlar(s) {
      const st = s.st, c = (x) => this.tr(x), dg = (a, ac) => ({ ad: c(a), ac }), o = []; if (!st) return o;
      const e = st.night.error, gir = dg("Yeniden giriş yap", () => { this.setState({ sekme: "takvim" }); this.googleGir(); });
      if (e) o.push({ ad: e.title ? c("İşlenemeyen toplantı: ") + this.baslik(e.title) : c("Toplantı işlenemedi"), neden: e.text, dugmeler: [...(e.can_retry ? [dg("Yeniden dene", () => this.yap(() => ask("/api/error/retry", {}), "Yeniden özetleniyor"))] : []), dg("Kapat", () => this.yap(() => ask("/api/error/dismiss", {})))] });
      if (s.google === "doldu") o.push({ ad: c("Google Takvim’e bağlanılamıyor"), neden: c("İznin süresi dolmuş. Yeniden giriş yapana kadar takvimindeki toplantılar sorulmaz."), dugmeler: [gir] });
      if (s.google === "ulasilmiyor") o.push({ ad: c("Google Takvim yanıt vermiyor"), neden: st.night.calendar.error || "", dugmeler: [dg("Takvime bak", () => this.setState({ sekme: "takvim" }))] });
      if (st.google.auth_error) o.push({ ad: c("Google girişi tamamlanamadı"), neden: st.google.auth_error, dugmeler: [gir] });
      if (st.config.claude.provider === "claude" && !st.hardware.claude && !st.privacy.offline) o.push({ ad: c("Claude bu bilgisayarda bulunamadı"), neden: c("Özeti yedekler yazar. Onlar da yoksa ham metin taslak olarak saklanır."), dugmeler: [dg("Özet ayarlarına bak", () => this.setState({ sekme: "kasa" }))] });
      return o;
    }

    renderVals() {
      const s = this.state, st = s.st, c = (x) => this.tr(x), en = s.dil === "en", set = (o) => this.setState(o), yerel = en ? "en-GB" : "tr-TR", kesik = s.kesikBas !== null, n = st?.night;
      const sec = (acik) => ({ background: acik ? "#ebeaff" : "#2f2f63", color: acik ? "#15152f" : "#ebeaff", boxShadow: acik ? "none" : "inset 0 -4px 0 #26264f", padding: "0 8px", fontWeight: acik ? 700 : 500 });
      const yaz = (k, v) => this.setState((q) => ({ kf: q.kf || q.f, f: { ...q.f, [k]: v } })), y = {};
      Object.keys(FIELDS).forEach((k) => { y[k] = (e) => yaz(k, e.target.type === "checkbox" ? e.target.checked : e.target.value); });
      y.cevrimdisi = (e) => this.cevrimdisi(e.target.checked);
      const saat = (iso) => new Date(iso).toLocaleTimeString(yerel, { hour: "2-digit", minute: "2-digit" });
      const uzun = (sn) => { const d = Math.round(sn / 60), h = Math.floor(d / 60); return sn < 60 ? sn + c(" sn") : (h ? h + c(" sa ") : "") + (d % 60) + c(" dk"); };
      const baslik = (x) => this.baslik(x);

      // the clickable outline of each object: its box, cut to the drawing's edge
      const kutu = (l) => { const x = l.map((q) => q[0]), yy = l.map((q) => q[1]), a = Math.min(...x), b = Math.min(...yy); return [a, b, Math.max(...x) - a, Math.max(...yy) - b]; }, yz = (v) => +v.toFixed(3) + "%";
      const yer = (ad) => { const p = this.alan[ad], [x, yy, w, h] = kutu(p.flat()), nk = p.flatMap((q) => [...q, q[0]]).concat(p.length > 1 ? [p[0][0]] : []); return { left: yz(x / 15.36), top: yz(yy / 8.64), width: yz(w / 15.36), height: yz(h / 8.64), clipPath: "polygon(" + nk.map(([a, b]) => yz(((a - x) / w) * 100) + " " + yz(((b - yy) / h) * 100)).join(",") + ")" }; };
      const et = (ad) => { const [x, yy, w, h] = kutu(ad === "not" ? this.alan[ad].flat() : this.alan[ad][0]); return { left: yz(Math.min(x + w / 2, 1440) / 15.36), top: yz((h < 170 ? yy + h + 26 : yy + h / 2) / 8.64) }; };
      if (this.esyaDil !== s.dil) { this.esyaDil = s.dil; this.esya = [["Geçmiş kayıtlar", "kayit"], ["Takvim", "takvim"], ["Google bağlantısı", "google", "takvim"], ["Ses kaynağı", "ses"], ["Ses seviyeleri", "seviye", "ses"], ["Notlar", "not"], ["Yazıya dökme", "yazi"], ["Kasa ve özet", "kasa"], ["Ayarları kaydet", "disket", () => this.kaydet()], ["Verin nereye gidiyor?", "gizli"], ["Sorunlar", "sorun"], ["Toplantı türleri", "tur"], ["Son notun klasörünü aç", "sandik", () => this.notAc("")], ["English", "dil", () => this.dilSec(this.state.dil === "en" ? "tr" : "en")]].map(([ad, k, h]) => ({ ad: c(ad), yer: yer(k), et: et(k), ac: typeof h === "function" ? h : () => this.setState({ sekme: h || k }), gir: () => { this.ust = k; this.ciz(); }, cik: () => { if (this.ust === k) { this.ust = null; this.ciz(); } } })); }

      const ac = (k) => () => set({ sekme: k }), dg = (a, f) => ({ ad: c(a), ac: f }), serit = (z, yy) => ({ display: "flex", flexWrap: "wrap", alignItems: "center", gap: "12px 20px", padding: "12px 24px", background: z, color: yy });
      const sorunlar = this.sorunlar(s), sayi = kesik ? s.sn - s.kesikBas : 0, kayitta = s.mod === "kayit";
      const uyarilar = [
        ...(s.koptu ? [{ ad: c("Zabıt yanıt vermiyor. Kapanmış olabilir; açılınca bu sayfa kendiliğinden bağlanır."), stil: serit("#ff6b6b", "#22060c"), dugmeler: [] }] : []),
        ...(kesik ? [{ ad: (en ? `A sound source has been lost for ${sayi} seconds: ` : `Ses kaynağı ${sayi} saniyedir kayıp: `) + (s.live?.problem?.text || ""), stil: serit("#ff6b6b", "#22060c"), dugmeler: [dg("Ses kaynağına bak", ac("ses"))] }] : []),
        ...(kayitta && s.zayif && !s.zayifKapali ? [{ ad: c("Mikrofonun çok zayıf geliyor. Yaklaş ya da başka bir mikrofon seç."), stil: serit("#ffc04d", "#241703"), dugmeler: [dg("Seviyelere bak", ac("ses")), dg("Kapat", () => set({ zayifKapali: true }))] }] : []),
        ...(kayitta && s.yedek && !s.yedekKapali ? [{ ad: c("Seçili ses kaynağı şu an bağlı değil:") + " " + s.yedek.wanted + ". " + c("Onun yerine kaydedilen:") + " " + (s.yedek.used || c("varsayılan çıkış")), stil: serit("#ffc04d", "#241703"), dugmeler: [dg("Seviyelere bak", ac("ses")), dg("Kapat", () => set({ yedekKapali: true }))] }] : []),
        ...(kayitta && s.sisYok && !s.sisKapali ? [{ ad: c("Karşı taraftan henüz hiç ses gelmedi. Konuşan varsa ses kaynağını kontrol et."), stil: serit("#ffc04d", "#241703"), dugmeler: [dg("Seviyelere bak", ac("ses")), dg("Kapat", () => set({ sisKapali: true }))] }] : []),
        ...sorunlar.map((u) => ({ ad: u.ad, stil: serit("#ff9d8a", "#22060c"), dugmeler: [dg("Ayrıntıya bak", ac("sorun")), u.dugmeler[0]].filter(Boolean) })),
      ];

      const toplantilar = (n?.calendar.events || []).map((o) => ({ saat: saat(o.start), ad: o.title, alt: c(!st.config.calendar.enabled ? "Takvim izlenmiyor, sorulmaz" : o.recordable ? "Başlarken kaydedeyim mi diye sorar" : "Süzgece takılıyor, sorulmaz") }));
      const D = kesik ? [c("Ses kesildi"), "#ff9a92", baslik(n?.recording_title || "")]
        : !st ? [c("Bağlanıyorum"), "#b4c3ff", ""]
        : { kayit: [c("Kaydediyorum"), "#7fdcff", baslik(n.recording_title)], isle: [c("Notu yazıyorum"), "#cdb0ff", c("Bu pencereyi kapatabilirsin")], bitti: [c("Not kasada"), "#ffe27a", ""], bos: [c("Hazırım"), "#b4c3ff", toplantilar.length ? c("Sıradaki toplantı: ") + toplantilar[0].saat + " " + toplantilar[0].ad : s.google === "bagli" ? c("Yakında toplantı yok") : c("Takvim bağlı değil")] }[s.mod];

      const T = n?.types, TA = { work: "İş toplantısı", status: "Durum turu ve duyuru", training: "Eğitim", presentation: "Tanıtım ve servis anlatımı", review: "İnceleme ve geri bildirim", external: "Dış görüşme", none: "Toplantı değil" };
      const kat = T?.catalog || [], tAd = (k) => { const q = kat.find((x) => x.key === k); return q && (q.custom || q.changed) ? q.name : c(TA[k] || q?.name || k); };
      const cipler = (secili, tikla) => (T?.all || []).map((k) => ({ ad: tAd(k), acik: secili.includes(k), sec: () => tikla(k), stil: { ...sec(secili.includes(k)), fontSize: "14px", minHeight: "36px" } }));
      const sari = (acik) => (acik ? { background: "#ffe27a", color: "#231b02", fontWeight: 700, boxShadow: "inset 0 -4px 0 #c9a63f", fontSize: "14px", minHeight: "36px" } : { fontSize: "14px", minHeight: "36px" });
      const turKutu = (ad, alt, secili, tikla, onay, vurgu) => ({ ad, alt, stil: { display: "flex", flexDirection: "column", gap: "10px", padding: "12px 14px", background: "#222250", boxShadow: vurgu ? "inset 0 0 0 2px #ffe27a" : "none" }, turler: cipler(secili, tikla), onay });
      const turKutulari = !T?.on ? [] : [
        ...(kayitta ? [turKutu(c("Bu toplantının türü (isteğe bağlı)"), c("Seçmezsen kayıt bitince sorarım. Birden fazla seçebilirsin."), T.recording, (k) => this.turCanli(k), [], false)] : []),
        ...T.questions.map((q) => {
          const o = q.suggestion, secili = s.tur[q.recording] ?? (o ? o.types || [o.type] : []);
          const alt = !o ? "" : o.source === "previous" ? c("Önceki seçimin işaretli") : c("Önerim: ") + tAd(o.type) + (en ? ` (${Math.round(o.confidence * 100)}% sure)` : ` (%${Math.round(o.confidence * 100)} emin)`);
          return turKutu(c(q.asking ? "Bu toplantı ne türdü: " : "Yazıya dökülüyor, türünü şimdiden seçebilirsin: ") + baslik(q.title), alt, secili, (k) => set({ tur: { ...s.tur, [q.recording]: this.turDegis(secili, k) } }),
            [{ ad: c(secili.length > 1 ? "Bu türlerle özetle" : "Bu türle özetle"), ac: () => this.turOnayla(q.recording, secili), kapali: !secili.length, stil: sari(secili.length) }], q.asking);
        }),
        // Chosen, not written yet: the choice can still be changed.
        ...(T.choices || []).map((q) => {
          const secili = s.tur[q.recording] ?? q.types, degisti = secili.length && secili.join() !== q.types.join();
          return turKutu(c(q.stage === "summarizing" ? "Özetleniyor: " : "Yazıya dökülüyor: ") + baslik(q.title), c("Not yazılana kadar türünü değiştirebilirsin"), secili, (k) => set({ tur: { ...s.tur, [q.recording]: this.turDegis(secili, k) } }),
            [{ ad: c("Türü değiştir"), ac: () => this.turOnayla(q.recording, secili), kapali: !degisti, stil: sari(degisti) }], false);
        }),
      ];
      const turBekliyor = !!T?.on && T.questions.some((q) => q.asking), etk = T?.labels;
      if (turBekliyor && !kayitta && !kesik && st) { D[0] = c("Türünü bekliyorum"); D[1] = "#ffe27a"; D[2] = c("Tür seçilmeden özet yazılmaz"); }
      const dis = this.disari(s), kirli = this.kirli(s), adlar = { claude: "Claude", codex: "Codex", ollama: "Ollama", "openai-api": c("Başka bir API") };
      const gd = {
        bagli: ["Bağlı", "#8fe8b4", "Takvimin yalnız okunuyor, Zabıt ona bir şey yazmıyor."], hazir: ["Giriş yapılmadı", "#ffc04d", "Kimlik dosyası hazır. Google ile giriş yapınca toplantıların görünür."],
        bekliyor: ["Onay bekleniyor", "#ffe27a", "Google penceresi tarayıcında açıldı. Beş dakika içinde onaylamazsan giriş iptal olur."], bakiliyor: ["Bağlantı denetleniyor", "#ffe27a", "Takvim okunuyor."], doldu: ["Bağlantı koptu", "#ffaaa3", "İznin süresi dolmuş. Yeniden giriş yap."],
        ulasilmiyor: ["Google yanıt vermiyor", "#ffaaa3", "Bir dakika içinde kendiliğinden yeniden denenir."], cevrimdisi: ["Çevrimdışı", "#bdbde6", "Çevrimdışı çalışırken takvim okunmaz."], yok: ["Kimlik dosyası yok", "#ffaaa3", "Google Cloud’da türü “Masaüstü uygulaması” olan bir kimlik oluştur, JSON dosyasını indirip buraya yükle."],
        gecersiz: ["Kimlik dosyası geçersiz", "#ffaaa3", "Kayıtlı dosya gerçek bir Google kimliği değil. Google Cloud’da türü “Masaüstü uygulaması” olan bir kimlik oluştur, JSON dosyasını indirip buraya yükle."],
      }[s.google];
      const yukle = dg(s.google === "yok" || s.google === "gecersiz" ? "Kimlik dosyası yükle" : "Kimlik dosyasını değiştir", () => this.dosya.click()), cikis = dg("Çıkış yap", () => this.yap(() => ask("/api/google/logout", {}), "Google Takvim’den çıkıldı")), gir = (a) => dg(a, () => this.googleGir());
      const bulut = dg("Google Cloud’u aç", () => window.open("https://console.cloud.google.com/auth/clients", "_blank", "noopener"));
      const gdug = { bagli: [cikis, yukle], hazir: [gir("Google ile giriş yap"), yukle], bekliyor: [], bakiliyor: [cikis], doldu: [gir("Yeniden giriş yap"), cikis], ulasilmiyor: [cikis], cevrimdisi: [], yok: [yukle, bulut], gecersiz: [yukle, bulut] }[s.google];

      const oran = (v) => (v == null ? 0 : Math.max(0, Math.min(100, (v + 70) / 0.7))), dy = (v) => (v == null ? "-∞" : Math.round(v));
      const kanal = (ad, k) => { const rk = k.silent ? "#ffaaa3" : k.weak ? "#ffc04d" : "#8fe8b4"; return { ad: c(ad), renk: rk, hukum: c(k.silent ? "Sessiz" : k.weak ? "Çok zayıf" : "İyi"), dolu: { height: "100%", width: oran(k.live_rms_db) + "%", background: rk }, tepe: { position: "absolute", top: 0, bottom: 0, width: "3px", left: oran(k.peak_db) + "%", background: "#ffffff" }, sayi: [["şimdi", k.live_rms_db], ["ortalama", k.rms_db], ["tepe", k.peak_db]].map(([p, v]) => c(p) + " " + dy(v)).join(", ") + " dBFS" }; };
      const mt = kayitta && s.live ? s.live.meters : {}, seviyeler = [["Mikrofonun", mt.mic], ["Karşı taraf", mt.system]].filter(([, k]) => k).map(([a, k]) => kanal(a, k));

      const isle = s.mod === "isle", kAdim = isler(st) ? n.stage : 0, burada = [c("Bu bilgisayarda kalıyor"), "#8fe8b4"];
      const sz = dis.find((d) => d[0] === "ses"), ml = dis.find((d) => d[0] === "metin"), hw = st?.hardware, rw = st?.resolved_whisper, off = !!st?.privacy.offline;
      const sekme = { not: "Notlar", kayit: "Kayıtlar", tur: "Türler", takvim: "Takvim", ses: "Ses", yazi: "Yazıya dökme", kasa: "Kasa ve özet", gizli: "Gizlilik", sorun: "Sorunlar" };
      const sab = s.sab, sabTur = sab && kat.find((x) => x.key === sab.key);
      const gun = (k) => new Date(k.mtime * 1000).toLocaleDateString(yerel, { day: "numeric", month: "long", year: "numeric" });
      const suz = (s.kayitlar || []).filter((k) => (baslik(k.title) + " " + k.title + " " + gun(k)).toLocaleLowerCase(yerel).includes(s.ara.trim().toLocaleLowerCase(yerel)));
      // The saved value stays in the list even when this computer no longer offers it.
      const sakli = (liste, v) => (v === undefined || liste.some(([a]) => a === v) ? liste : [...liste, [v, v]]), cev = (l) => l.map(([a, b]) => [a, c(b)]);
      const aygit = (l, v) => sakli([["", c("Sistem varsayılanı")], ...l.map((d) => [d.id, d.label.replace(" [Loopback]", "") + (d.is_default ? c(" (varsayılan)") : "")])], v);
      const ozet = (st?.last_summary_markdown || "").split("\n").map((l) => l.trim()).filter(Boolean).map((l) => { const b = l.startsWith("#"), li = /^[-*] /.test(l); return { ad: (li ? "• " : "") + l.replace(/^#+\s*|^[-*] (\[.\] )?/g, "").replace(/\*\*|\[\[|\]\]/g, ""), stil: { margin: 0, fontWeight: b ? 700 : 400, paddingLeft: li ? "12px" : 0, overflowWrap: "anywhere" } }; });
      const gN = kayitta ? n?.gaps : null, rep = st?.last_report;

      return {
        oda: this.setOda, sahne: this.setSahne, iz: this.setIz, hazir: () => { this.yuklendi = true; }, esyalar: this.esya, uyarilar, sorunlar, sorunYok: !sorunlar.length,
        turler: kat.map((k) => ({ ad: tAd(k.key), alt: k.fixed ? c("Bu tür seçilince not yazılmaz.") : k.about, etiket: c(k.custom ? "Senin eklediğin" : k.changed ? "Değiştirdin" : ""), bolum: k.fixed ? "" : k.sections.length ? k.sections.map((b) => b[0].replace("{self}", s.f.ad || "")).join(" · ") : c("Özgün iş toplantısı düzeni: kararlar ve kişi bazlı yapılacaklar"), duzenle: k.fixed ? [] : [dg("Düzenle", () => this.sabAc(k))] })),
        sabYok: !sab, sabVar: !!sab, sabYeni: () => this.sabAc(null), sabBaslik: sab ? (sab.key ? c("Türü düzenle: ") + tAd(sab.key) : c("Yeni tür")) : "",
        sab: sab ? { ad: sab.name, adYaz: (e) => this.sabYaz("name", e.target.value), tanim: sab.about, tanimYaz: (e) => this.sabYaz("about", e.target.value), kaydet: () => this.sabKaydet(), vazgec: () => set({ sab: null }), ekle: () => this.sabYaz("sections", [...sab.sections, ["", ""]]), ekleKapali: sab.sections.length >= 12,
          bolumler: sab.sections.map((b, i) => ({ no: i + 1, baslik: b[0], govde: b[1], baslikYaz: (e) => this.sabBolum(i, 0, e.target.value), govdeYaz: (e) => this.sabBolum(i, 1, e.target.value), sil: () => this.sabYaz("sections", sab.sections.filter((_, n) => n !== i)) })),
          geri: sabTur && (sabTur.custom || sabTur.changed) ? [dg(sabTur.custom ? "Türü sil" : "İlk hâline döndür", () => this.sabSil())] : [] } : {},
        turKutulari, etiketAd: etk ? (en ? `Confirmed meetings so far: ${etk.total} of ${etk.needed}.` : `Şimdiye kadar onaylanan toplantı: ${etk.total} / ${etk.needed}.`) : "",
        bildirim: s.bildirim, bildirimStil: { position: "absolute", left: "50%", bottom: "16px", transform: "translateX(-50%)", padding: "10px 18px", background: "#ebeaff", color: "#15152f", fontWeight: 700, textAlign: "center", pointerEvents: "none", display: s.bildirim ? "block" : "none" },
        diller: [["TR", "tr", "Türkçe"], ["EN", "en", "English"]].map(([a, d, u]) => ({ ad: a, uzun: u, acik: s.dil === d, sec: () => this.dilSec(d), stil: { ...sec(s.dil === d), padding: "0 12px" } })),
        gizliAc: ac("gizli"), gizliAd: !st ? "" : dis.length ? c("Dışarı giden: ") + dis.map((d) => c(d[0])).join(", ") : c("Her şey bu bilgisayarda"), gizliStil: { background: "transparent", boxShadow: "none", padding: 0, textAlign: "left", textDecoration: "underline", textUnderlineOffset: "4px", fontSize: "14px", color: dis.length ? "#ffc04d" : "#8fe8b4" },
        yollar: [["Ses kaydı", sz ? [sz[1], "#ffc04d"] : burada, sz ? "Yazıya dökülmek için gönderiliyor." : "Konuşma burada yazıya dökülüyor."], ["Konuşma metni", ml ? [ml[1].map((x, i) => (adlar[x] || x) + (i ? c(" (yedek)") : "")).join(", "), "#ffc04d"] : burada, ml ? "Özet yazılsın diye gönderiliyor." : off ? "Özet yazılmıyor, metin taslak olarak saklanıyor." : "Özet burada yazılıyor."], ["Takvim", ["bagli", "bakiliyor"].includes(s.google) ? [c("Google’dan okunuyor"), "#bdbde6"] : [c("Bağlantı yok"), "#8fe8b4"], "Takvime hiçbir şey yazılmıyor."]].map(([a, [b, d], e]) => ({ ad: c(a), yer: b, renk: d, neden: c(e) })),
        g: { ad: c(gd[0]), renk: gd[1], ipucu: c(gd[2]), dugmeler: gdug }, dosyaRef: (el) => { this.dosya = el; }, dosyaSec: (e) => this.dosyaSec(e),
        toplantilar, takvimBos: toplantilar.length ? "" : c(s.google === "bagli" ? "Önümüzdeki 12 saatte toplantı yok." : "Takvim bağlanınca toplantıların burada görünür."),
        seviyeler, seviyeYok: !seviyeler.length,
        hw: { ad: hw ? hw.cpu_cores + c(" çekirdek, ") + (hw.gpu ? hw.gpu.name + ", " + Math.round(hw.gpu.vram_mb / 1024) + " GB" : c("ekran kartı yok")) : "", oneri: hw ? st.profiles.find((p) => p.name === hw.recommended_profile)?.model || hw.recommended_profile : "", simdi: rw ? (rw.backend === "api" ? "API, " + rw.api_model : rw.model + ", " + rw.device + ", " + rw.compute_type) : "" },
        mikler: aygit(s.aygit.microphones, s.f.mik), sisler: aygit(s.aygit.monitors, s.f.sis), kaydediciler: cev([["native", "Zabıt'ın kendisi"], ["obs", "OBS Studio"]]),
        modeller: sakli(cev([["auto", "Donanıma göre seç"], ["cpu-fast", "small, işlemci için"], ["cpu-balanced", "medium, güçlü işlemci için"], ["gpu-fast", "large-v3-turbo, ekran kartı için"], ["gpu-max", "large-v3, en doğru"], ...(s.f.model === "custom" || s.kf?.model === "custom" ? [["custom", "Ayar dosyasındaki özel model"]] : [])]), s.f.model),
        dilSecenek: sakli(cev([["tr", "Türkçe"], ["en", "İngilizce"], ["auto", "Kendisi anlasın"]]), s.f.dil), cihazlar: sakli(cev([["auto", "Modele göre seç"], ["cpu", "İşlemci"], ["cuda", "NVIDIA ekran kartı"]]), s.f.cihaz), hesaplar: sakli(cev([["auto", "Modele göre seç"], ["int8", "int8, az bellek"], ["int8_float16", "int8_float16, 4 ile 6 GB ekran kartı"], ["float16", "float16, 8 GB ve üstü ekran kartı"]]), s.f.hesap),
        ozetler: cev([["claude", "Claude"], ["codex", "Codex"], ["ollama", "Ollama, bu bilgisayarda"], ["openai-api", "Başka bir API"]]), yedekler: sakli(cev([["codex", "Codex"], ["codex,ollama", "Codex, sonra Ollama"], ["ollama", "Yalnız Ollama"], ["claude", "Claude"], ["", "Yedek kullanma"]]), s.f.yedek), obsIpucu: c(st?.config.recorder.has_obs_password ? "Kayıtlı, değiştirmek için yaz" : "Kayıtlı parola yok"),
        ayarda: ["takvim", "ses", "yazi", "kasa"].includes(s.sekme), kirli, kirliAd: c(kirli ? "Kaydedilmemiş değişiklik var" : "Bütün ayarlar kayıtlı"), kirliEn: kirli ? "100%" : "120px", kirliRenk: kirli ? "#ffe27a" : "#bdbde6", kaydet: () => this.kaydet(), vazgec: () => this.setState((q) => ({ f: { ...q.kf, cevrimdisi: q.f.cevrimdisi }, kf: null })), kaydetStil: kirli ? { background: "#ffe27a", color: "#231b02", fontWeight: 700, boxShadow: "inset 0 -4px 0 #c9a63f" } : {},
        ozetVar: !!rep && s.mod !== "kayit" && !isle, notAc: () => this.notAc(""), ozet, notYolu: rep?.note_path || "", gorevAd: rep ? (en ? `Tasks added to your to-do list: ${rep.tasks_added}` : `Yapılacaklar listene ${rep.tasks_added} görev eklendi.`) : "", notDurum: c(s.notDurum),
        isleniyor: isler(st), isAd: c(isle ? "İşlenen toplantı: " : "Önceki toplantı arkada işleniyor: ") + baslik(n?.processing_title || "") + (st?.processing_count > 1 ? c(", sırada bekleyen: ") + (st.processing_count - 1) : ""),
        adimlar: ["Yazıya dökülüyor", "Özetleniyor", "Kasaya kaydediliyor"].map((a, i) => ({ ad: c(a), stil: { padding: "10px 12px", background: i < kAdim ? "#cdb0ff" : i === kAdim ? "#4b3787" : "#2a2a57", color: i < kAdim ? "#1d1038" : "#ebeaff", fontWeight: i === kAdim ? 700 : 500 } })),
        renk: D[1], durumAd: D[0], durumAlt: D[2], kayitta, bosta: !!st && !kayitta, sure: this.sure(s.sn), isaretle: () => this.isaretle(), bitir: () => this.bitir(), iptalYok: !s.iptalSor, iptalSoruluyor: !!s.iptalSor, iptalSor: () => set({ iptalSor: true }), iptalVazgec: () => set({ iptalSor: false }), iptalEt: () => this.iptalEt(), basla: () => this.basla(), baslik: s.baslik, baslikYaz: (e) => set({ baslik: e.target.value }),
        izAlt: s.mod === "bos" ? c("Kayıt başlayınca burada çizilir") : kayitta ? s.isaretler.length + c(" işaret, ") + (gN == null ? c("ses boşluğu ölçülmüyor") : gN.length ? gN.length + c(" ses boşluğu") : c("ses boşluğu yok")) : "",
        sekmeler: Object.keys(sekme).map((k) => ({ ad: c(sekme[k]), acik: s.sekme === k, ac: () => { set({ sekme: k }); if (k === "ses") this.aygitAl(); if (k === "kayit") this.kayitAl(); }, stil: { ...sec(s.sekme === k), fontSize: "14px", lineHeight: 1.2, padding: "0 2px", ...(k === "sorun" && sorunlar.length && s.sekme !== k ? { color: "#ffaaa3", fontWeight: 700 } : {}) } })),
        t: { [s.sekme]: true }, f: s.f, y, notlar: s.notlar, notYaz: (e) => this.notYaz(e.target.value),
        isaretler: (kayitta ? s.isaretler : []).map((i) => ({ ...i, sure: this.sure(i.t), yaz: (e) => this.isaretYaz(i.id, e.target.value), sil: () => this.isaretSil(i.id) })), isaretYok: !kayitta || !s.isaretler.length,
        ara: s.ara, araYaz: (e) => set({ ara: e.target.value }), kayitYok: s.kayitlar !== null && !suz.length, kayitSayi: suz.length + c(" kayıt"), yenile: () => this.kayitAl(true),
        kayitlar: suz.map((k) => ({ ad: baslik(k.title), gun: gun(k), sure: k.seconds === null ? c("süresi bilinmiyor") : uzun(k.seconds), boyut: Math.max(1, Math.round(k.size / 1048576)) + " MB", metin: c(k.busy ? "Şu an kaydediliyor ya da işleniyor" : k.has_transcript ? "Metni hazır, yeniden dinlenmez" : "Metni yok, ses yeniden dinlenir"), ses: k.gaps === null ? c("Ses boşluğu ölçülmemiş") : k.gaps ? k.gaps + c(" yerde ses boşluğu var, sessizlik de olabilir") : c("Ses eksiksiz"), renk: k.gaps === null ? "#bdbde6" : k.gaps ? "#ffaaa3" : "#a9e8d6", dugme: c(s.yenile === k.filename ? "Sıraya alındı" : "Yeniden özetle"),
          // With types on, the button opens the kinds first. None comes ticked: a tick asks for
          // that note to be written (again), and adding one kind must not redo the others.
          ozetle: T?.on ? () => set({ ktur: s.ktur[k.filename] ? {} : { [k.filename]: [] } }) : () => this.yap(async () => { await ask("/api/recordings/reprocess", { filename: k.filename }); this.setState({ yenile: k.filename }); }, "Yeniden özetleniyor"),
          turAd: T?.on && k.types.length ? c("Özetlendiği tür: ") + k.types.map(tAd).join(", ") : "", klasor: k.has_folder ? [dg("Notu aç", () => this.notAc(k.filename))] : [],
          sec: (() => { const secili = s.ktur[k.filename]; return !T?.on || !secili ? [] : [{ turler: cipler(secili, (t) => set({ ktur: { [k.filename]: this.turDegis(secili, t) } })), onayAd: c(!secili.length ? "Türü Zabıt önersin" : secili.length > 1 ? "Bu türlerle özetle" : "Bu türle özetle"), onayStil: sari(true), onay: () => this.turleOzetle(k.filename, secili), kapali: !!k.busy }]; })() })),
        yerler: [["Bu bilgisayarda", "local"], ["API ile", "api"]].map(([a, v]) => ({ ad: c(a), acik: s.f.yer === v, sec: () => yaz("yer", v), stil: sec(s.f.yer === v) })),
        sesDene: () => this.sesDene(), sesDeneKapali: kayitta, sesDeneAd: c(kayitta ? "Kayıt sürerken seviyeler yukarıda" : { dinle: "Dinliyorum, bir şey söyle", var: "Mikrofon duyuluyor, yeniden dene", yok: "Ses gelmedi, yeniden dene" }[s.dene] || "Mikrofonu 2 saniye dene"),
        hopDene: () => this.hopDene(), hopDeneAd: c(kayitta ? "Kayıt sürerken hoparlör denenmez" : { cal: "Ses çalıyorum, dinle", var: "Kayda ses geldi, duyduysan tamam", yok: "Kayda ses gelmedi, yeniden dene" }[s.hop] || "Hoparlörü 2 saniye dene"),
        kopyaAd: c(s.kopya ? "Kopyalandı" : "Ekip için kopyala"), kopyala: () => this.kopyala(),
      };
      function isler(q) { return !!q && q.processing_count > 0; }
    }
  }
  window.zabitNight = new NightPanel();
  window.zabitNight.basla0();
})();
