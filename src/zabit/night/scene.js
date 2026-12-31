// The room: one 1536x864 pixel drawing (room.png, an atlas of night, light and
// screen-mask layers) with live light, screens and outlines painted over it.
// `alan` holds the outline of every clickable object, in pixels of the drawing.
"use strict";
window.NightScene = class extends TemplatePanel {
  constructor() {
    super();
    this.yildiz = [[46,13],[16,14],[51,15],[56,15],[62,17],[70,17],[16,18],[48,18],[43,19],[23,20],[56,20],[27,22],[66,24],[68,25],[42,26],[71,26],[59,27],[45,30],[49,32],[47,33],[50,35],[52,37],[56,38],[60,39],[58,40],[56,41],[58,42],[60,42],[25,43],[60,44],[58,47],[62,47],[39,51],[64,51],[80,57]];
    this.sehir = [[67,64],[70,64],[25,69],[25,71],[70,72],[68,77],[68,79],[70,79],[83,82],[33,83],[38,83],[40,83],[59,83],[64,83],[34,84],[36,84],[38,84],[40,84],[41,84],[43,84],[44,84],[45,84],[47,84],[50,84],[52,84],[38,86],[47,86],[38,87],[66,88],[68,88],[70,88],[72,88],[78,88],[79,88],[83,88],[58,89],[64,89],[78,89],[64,91],[64,92],[58,93],[64,93],[39,96],[41,96],[13,97],[30,97],[32,97],[39,97],[41,97],[80,97],[15,98],[30,98],[32,98],[39,98],[41,98],[80,98],[69,101],[69,102],[83,102],[39,103],[41,103],[79,103],[39,104],[41,104],[79,104],[39,105],[41,105],[79,105]];
    this.alan = {"tur":[[[966,78],[1008,70],[1050,72],[1090,84],[1090,170],[966,172]]],"sandik":[[[1348,742],[1398,720],[1536,722],[1576,730],[1592,740],[1592,834],[1548,864],[1420,864],[1348,850]]],"takvim":[[[47,12],[347,62],[347,428],[230,434],[117,440],[117,427],[120,408],[47,408]]],"kayit":[[[1212,163],[1212,104],[1211,103],[1206,97],[1203,90],[1201,82],[1200,74],[1201,66],[1204,58],[1208,51],[1213,45],[1219,40],[1227,36],[1234,34],[1242,34],[1250,34],[1258,37],[1265,41],[1271,46],[1281,62],[1290,62],[1289,62],[1292,53],[1297,44],[1303,37],[1312,32],[1321,28],[1330,27],[1340,27],[1350,30],[1358,35],[1365,42],[1371,50],[1374,59],[1375,69],[1375,79],[1371,88],[1366,97],[1368,100],[1368,157]]],"ses":[[[1014,372],[1018,352],[1024,342],[1038,340],[1040,327],[1047,318],[1051,306],[1059,299],[1068,299],[1080,308],[1100,320],[1127,332],[1127,363],[1100,347],[1082,336],[1061,326],[1057,343],[1061,356],[1056,376],[1049,385],[1030,384],[1020,378]],[[1240,283],[1262,282],[1272,292],[1288,320],[1302,345],[1320,362],[1320,385],[1317,400],[1318,452],[1335,460],[1336,471],[1300,474],[1298,456],[1304,452],[1306,420],[1298,395],[1290,378],[1262,325],[1250,312],[1240,311]]],"not":[[[1286,211],[1332,211],[1330,235],[1327,274],[1282,273],[1284,250]],[[1351,216],[1398,219],[1396,250],[1395,278],[1387,280],[1388,326],[1333,324],[1333,308],[1336,306],[1336,260],[1347,260],[1350,235]]],"yazi":[[[1023,556],[1070,543],[1122,537],[1121,768],[1096,774],[1022,762]]],"kasa":[[[1124,509],[1322,518],[1321,824],[1306,823],[1305,806],[1140,780],[1140,792],[1123,791]]],"google":[[[878,121],[889,121],[889,118],[937,118],[940,202],[879,203]]],"sorun":[[[884,42],[932,42],[932,100],[884,100]]],"dil":[[[1120,122],[1120,115],[1126,113],[1125,110],[1120,108],[1116,105],[1113,101],[1111,96],[1110,92],[1109,87],[1109,82],[1111,77],[1113,72],[1116,68],[1119,65],[1124,62],[1128,60],[1133,59],[1138,59],[1143,60],[1147,57],[1151,59],[1155,61],[1158,64],[1161,68],[1163,72],[1165,76],[1166,80],[1167,85],[1167,89],[1166,94],[1165,98],[1163,102],[1160,106],[1157,109],[1153,112],[1149,114],[1152,115],[1152,122]]],"gizli":[[[286,512],[298,512],[298,478],[306,478],[306,512],[370,512],[370,478],[378,478],[378,512],[390,512],[390,540],[286,540]]],"disket":[[[1196,422],[1240,422],[1240,466],[1196,466]]],"seviye":[[[1128,211],[1238,203],[1238,422],[1196,422],[1196,436],[1128,428]]]};
    this.trail = []; this.kare = 0; this.kayan = -1; this.tuval = {}; this.ust = null;
    this.setOda = (el) => { this.img = el; if (el.complete && el.naturalWidth) this.yuklendi = true; };
    this.setSahne = (el) => { this.cv = el; }; this.setIz = (el) => { this.izcv = el; };
  }
  ara2(ad, w, h) { if (!this.tuval[ad]) { const c = document.createElement('canvas'); c.width = w; c.height = h; this.tuval[ad] = c; } const g = this.tuval[ad].getContext('2d'); g.globalCompositeOperation = 'source-over'; g.globalAlpha = 1; g.clearRect(0, 0, w, h); g.imageSmoothingEnabled = false; return g; }
  // oyunun saati: sekme gizliyken ya da kayit surerken durur, kaldigi yerden surer
  oyunSn() {
    if (this.mq && this.mq.matches) return window.NightGame.STILL; const n = performance.now(), d = n - (this.oyunAn || n); this.oyunAn = n; this.oyunT = ((this.oyunT || 0) + Math.min(d, 250) / 1000) % window.NightGame.TOTAL; return this.oyunT;
  }
  // iki tam cizim arasinda yalniz ekranlar yenilenir, odanin geri kalani ayni kalir
  oyunKare() {
    if ((this.state.mod !== 'bos' && !this.state.koptu) || this.kayan >= 0 || !this.cv || !this.yuklendi || (this.mq && this.mq.matches)) return; const g = this.cv.getContext('2d');
    g.save(); g.setTransform(1, 0, 0, 1, 0, 0); g.beginPath(); g.rect(776, 200, 456, 244); g.clip(); this.odaCiz(g); g.restore();
  }
  ciz() {
    const sakin = this.mq && this.mq.matches; if (!sakin) this.kare += this.state.mod === 'bos' || this.state.mod === 'bitti' ? 2 : 1;
    const iz = [this.izcv, this.trail, this.trail.length, this.state.mod, this.state.isaretler, this.state.bosluk, this.state.kesikBas]; if (!this.izOnce || iz.some((v, i) => v !== this.izOnce[i])) { this.izOnce = iz; this.cizIz(); }
    if (!this.cv || !this.yuklendi) return;
    this.odaCiz(this.cv.getContext('2d')); this.yanCiz();
  }
  // Oda cizimi 1536 pikselden genis de olabilir (room-wide.png: ortasi bu odanin aynisi,
  // iki yani odanin devami). Karakter hep ayni boyda kalir; pencere ne kadar genisse
  // odanin o kadari gorunur. Dosya yoksa yanlar bos kalir, oda aynalanmaz.
  yanCiz() {
    const kap = this.cv.closest('.sahnekap'); if (!kap) return;
    if (this.genis === undefined) { this.genis = null; const r = new Image(); r.onload = () => { if (r.naturalHeight === 864 && r.naturalWidth > 1536) this.genis = r; }; r.src = '/night/room-wide.png'; }
    if (!this.genis) return;
    if (!this.yancv) {
      const c = this.yancv = document.createElement('canvas'); c.className = 'yan'; c.setAttribute('aria-hidden', 'true'); c.width = this.genis.naturalWidth; c.height = 864;
      c.getContext('2d').drawImage(this.genis, 0, 0); kap.insertBefore(c, kap.firstChild); kap.style.setProperty('--oran', 1536 / c.width);
    }
    // Ortadaki 1536 pikselden tasan esyanin (sandik) konturu: tasan parca yan cizimin ustune cizilir
    if (!this.yanust) {
      const u = this.yanust = document.createElement('canvas'), w = this.yancv.width, off = (w - 1536) / 2, t = document.createElement('canvas'); u.className = 'yan'; u.setAttribute('aria-hidden', 'true'); u.width = w; u.height = 864; u.style.pointerEvents = 'none';
      t.width = w / 2; t.height = 432; const g = t.getContext('2d'); g.beginPath();
      Object.values(this.alan).forEach((a) => a.forEach((q) => { if (!q.some(([x]) => x > 1536 || x < 0)) return; q.forEach(([x, y], i) => (i ? g.lineTo((x + off) / 2, y / 2) : g.moveTo((x + off) / 2, y / 2))); g.closePath(); }));
      g.strokeStyle = '#ffe27a'; g.lineWidth = 2; g.stroke(); const v = g.getImageData(0, 0, t.width, 432); for (let i = 3; i < v.data.length; i += 4) { const d = v.data[i] > 110; v.data[i - 3] = 255; v.data[i - 2] = 226; v.data[i - 1] = 122; v.data[i] = d ? 255 : 0; } g.putImageData(v, 0, 0);
      g.clearRect(off / 2, 0, 768, 432); const ug = u.getContext('2d'); ug.imageSmoothingEnabled = false; ug.drawImage(t, 0, 0, w, 864); this.yancv.after(u);
      // ustune gelinince ortadaki dolgunun devami: her tasan esya icin bir katman
      this.yanDolgu = {};
      Object.entries(this.alan).forEach(([ad, a]) => { if (!a.some((q) => q.some(([x]) => x > 1536 || x < 0))) return; const d = document.createElement('canvas'), dg = d.getContext('2d'); d.className = 'yan'; d.setAttribute('aria-hidden', 'true'); d.width = w; d.height = 864; d.style.pointerEvents = 'none'; d.style.display = 'none';
        dg.fillStyle = 'rgba(255,226,122,.2)'; dg.beginPath(); a.forEach((q) => { q.forEach(([x, y], i) => (i ? dg.lineTo(x + off, y) : dg.moveTo(x + off, y))); dg.closePath(); }); dg.fill(); dg.clearRect(off, 0, 1536, 864); u.after(d); this.yanDolgu[ad] = d; });
    }
    const h = this.cv.clientHeight; if (h !== this.yanBoy) { this.yanBoy = h; [this.yancv, this.yanust, ...Object.values(this.yanDolgu)].forEach((c) => { c.style.height = h + 'px'; c.style.width = Math.round(h * c.width / 864) + 'px'; }); }
  }
  odaCiz(g) {
    // Zabit yanit vermiyorsa son ekran donup kalmaz: oda bostaki haline doner, oyun oynar
    const sakin = this.mq && this.mq.matches, s0 = this.state, s = s0.koptu ? { ...s0, mod: 'bos', kesikBas: null, kuyruk: null } : s0, k = this.kare, W = 1536, H = 864;
    const kesik = s.kesikBas !== null, yaz = s.mod === 'kayit' && !kesik;
    const kr = sakin ? 0 : yaz ? [0, 1, 0, 1, 1, 0, 2, 2, 0, 1, 0, 0, 1, 2][Math.floor(k * .6) % 14] : (Math.floor(k / 16) % 2 ? 3 : 0);
    const son = this.trail[this.trail.length - 1] || [0, 0], ses = Math.max(son[0], son[1]);
    const [renk, guc] = kesik ? ['#ff6258', sakin || k % 12 < 8 ? 1 : .72] : s.mod === 'kayit' ? ['#4fd6f7', ses > .5 ? .98 : .9] : s.mod === 'isle' ? ['#b88cff', k % 20 < 10 ? .96 : .88] : s.mod === 'bitti' ? ['#ffe9b8', 1] : ['#7f9dff', .5];
    g.setTransform(1, 0, 0, 1, 0, 0); g.globalCompositeOperation = 'source-over'; g.globalAlpha = 1; g.drawImage(this.hazirKare(kr, renk, guc, W, H), 0, 0); g.setTransform(4, 0, 0, 4, 0, 0);
    if (!sakin) {
      this.yildiz.forEach(([x, y], i) => { const b = Math.sin(k / (5 + i % 7) + i * 2); if (b > .55) { g.fillStyle = `rgba(215,240,255,${(b - .55) * 1.6})`; g.fillRect(x, y, 1, 1); } else if (b < -.4) { g.fillStyle = `rgba(16,50,120,${(-b - .4) * 1.1})`; g.fillRect(x, y, 1, 1); } });
      this.sehir.forEach(([x, y], i) => { const b = Math.sin(k / (17 + i % 11) + i * 3.7); if (b > .8) { g.fillStyle = 'rgba(10,16,44,.6)'; g.fillRect(x, y, 1, 1); } });
    }
    if (s.mod === 'kayit' || s.mod === 'isle') { const m = sakin ? 0 : Math.floor(k / (s.mod === 'isle' ? 1 : 3)) % 12; g.drawImage(this.img, m * 96, 4 * H + 262, 96, 96, 298.25, 6.5, 24, 24); g.drawImage(this.img, m * 96, 4 * H + 359, 96, 96, 320.75, 5.5, 24, 24); }
    if (this.kayan >= 0) { const q = this.ara2('kay', 384, 216), n = this.kayan++; for (let j = 0; j < 16; j++) { q.fillStyle = `rgba(255,244,200,${1 - j / 16})`; q.fillRect(84 - n * 5 + j * 2, 10 + n * 3 - j, 2, 1); } q.globalCompositeOperation = 'destination-in'; q.drawImage(this.img, 0, 2 * H, W, H, 0, 0, 384, 216); g.drawImage(this.tuval.kay, 0, 0); if (n > 16 || sakin) this.kayan = -1; }
    this.ekran(s, kesik, k); const e = this.tuval.ekran.getContext('2d'); e.setTransform(1, 0, 0, 1, 0, 0); e.globalCompositeOperation = 'destination-in'; e.drawImage(this.maske(kr, H), 0, 0);
    g.setTransform(1, 0, 0, 1, 0, 0); g.drawImage(this.tuval.ekran, 776, 200); g.setTransform(4, 0, 0, 4, 0, 0);
    if (s.mod === 'kayit' && (sakin || k % 14 < 9)) { g.fillStyle = '#ff5a5f'; g.fillRect(259, 89, 2, 2); g.fillStyle = 'rgba(255,90,95,.35)'; g.fillRect(258, 88, 4, 4); }
    g.setTransform(1, 0, 0, 1, 0, 0); this.esyaIsik(g, s, k, sakin); this.vurgu(g, k, sakin);
  }
  // esyalarin canli isiklari, 1536x864 pikselde
  esyaIsik(g, s, k, sakin) {
    const b = (c, x, y, w, h) => { g.fillStyle = c; g.fillRect(x, y, w, h); }, yan = sakin || k % 12 < 7;
    // takvim: sag alttaki muhur baglantiyi gosterir
    const c = s.google === 'bagli' ? '#6fe0a0' : s.google === 'bekliyor' ? '#ffd166' : '#ff6b6b'; b('#0a0b16', 918, 182, 20, 20); b(c, 920, 184, 16, 16);
    if (s.google === 'bagli') [[923, 191], [925, 193], [927, 191], [929, 189], [931, 187]].forEach(([x, y]) => b('#0a2016', x, y, 2, 4)); else if (s.google === 'bekliyor') { if (yan) [923, 927, 931].forEach((x) => b('#2a1c04', x, 191, 2, 2)); } else for (let i = 0; i < 5; i++) { b('#2a060c', 923 + i * 2, 187 + i * 2, 2, 2); b('#2a060c', 931 - i * 2, 187 + i * 2, 2, 2); }
    // lamba
    if (this.sorunSay(s)) { if (yan) [[52, .07], [38, .1], [26, .14]].forEach(([q, a]) => { g.fillStyle = `rgba(255,70,70,${a})`; g.beginPath(); g.arc(908, 72, q, 0, 7); g.fill(); }); for (let y = 56; y < 82; y += 2) { const d = (82 - y) / 26, w = Math.round(7 * Math.sqrt(Math.max(0, 1 - d * d))) * 2; b(yan ? '#ff4b4b' : '#c42f38', 908 - w, y, w * 2, 2); if (w > 6) b('#ff9a8a', 908 - w + 2, y, 6, 2); } b(yan ? '#fff0d8' : '#ff8f80', 904, 68, 8, 10); }
    // yonlendirici: yesil hicbir sey cikmiyor, sari disari veri gidiyor
    const dis = this.disari(s).length, r = dis ? '#ffc04d' : '#6fe0a0'; for (let i = 0; i < 4; i++) b(!dis || sakin || Math.sin(k * .9 + i * 2.1) > -.2 ? r : '#3a3324', 296 + i * 10, 525, 6, 4); if (dis && (sakin || k % 8 < 5)) { b(r, 300, 478, 4, 4); b(r, 372, 478, 4, 4); }
    // kasa isigi: is suruyorsa asagi yukari gezer, yuzde soylemez
    if (s.mod === 'isle' || s.kuyruk !== null) { b('#1b1233', 1035, 654, 8, 94); const y = 690 + Math.round(17 * Math.sin(k / 7)) * 2; b('#b88cff', 1037, y, 4, 22); b('#f0e4ff', 1037, y + 9, 4, 4); }
    // disket: kaydedilmemis ayar varsa parlar
    if (this.kirli(s) && yan) { g.strokeStyle = '#ffe27a'; g.lineWidth = 4; g.strokeRect(1194, 420, 48, 48); b('#ffe27a', 1204, 444, 28, 4); }
  }
  // atlastan bir satir ve o hareket karesinin yamasi. sira 0 gece, 1 isik, 2 ekran maskesi
  yamali(g, kr, sira, H, dx, dy) {
    const y = {"1":[864,408,56,40,0],"2":[864,408,56,40,168],"3":[568,168,272,240,336]}[kr]; g.drawImage(this.img, 0, (sira === 2 ? 3 : sira) * H, 1536, H, -dx, -dy, 1536, H);
    if (y) { g.clearRect(y[0] - dx, y[1] - dy, y[2], y[3]); g.drawImage(this.img, y[4] + sira * y[2], 4 * H, y[2], y[3], y[0] - dx, y[1] - dy, y[2], y[3]); }
  }
  // gece + renkli isik bir kez birlestirilir, ayni renk surdukce tekrar kullanilir
  hazirKare(kr, renk, guc, W, H) {
    if (this.hzRenk !== renk) { this.hzRenk = renk; this.hz = {}; } const a = kr + '|' + guc; if (this.hz[a]) return this.hz[a];
    const l = this.ara2('isik', W, H); this.yamali(l, kr, 1, H, 0, 0); l.globalCompositeOperation = 'multiply'; l.fillStyle = renk; l.fillRect(0, 0, W, H);
    const no = 'hz' + Object.keys(this.hz).length, g = this.ara2(no, W, H); this.yamali(g, kr, 0, H, 0, 0); g.globalCompositeOperation = 'lighter'; g.globalAlpha = guc; g.drawImage(this.tuval.isik, 0, 0);
    return (this.hz[a] = this.tuval[no]);
  }
  maske(kr, H) { const a = kr === 3 ? 'm3' : 'm0'; if (!this.tuval[a]) this.yamali(this.ara2(a, 456, 244), kr, 2, H, 776, 200); return this.tuval[a]; }
  // basilabilir esyalarin konturu: 2 piksellik izgarada, yumusatmasiz
  kontur(ad) {
    const t = this.tuval['kt' + ad]; if (t) return t; const g = this.ara2('kt' + ad, 768, 432), yol = () => { g.beginPath(); this.alan[ad].forEach((q) => { q.forEach(([x, y], i) => (i ? g.lineTo(x / 2, y / 2) : g.moveTo(x / 2, y / 2))); g.closePath(); }); };
    yol(); g.strokeStyle = '#ffe27a'; g.lineWidth = 2; g.stroke(); const v = g.getImageData(0, 0, 768, 432); if (v) { for (let i = 3; i < v.data.length; i += 4) { const d = v.data[i] > 110; v.data[i - 3] = 255; v.data[i - 2] = 226; v.data[i - 1] = 122; v.data[i] = d ? 255 : 0; } g.putImageData(v, 0, 0); }
    return this.tuval['kt' + ad];
  }
  vurgu(g, k, sakin) {
    g.setTransform(1, 0, 0, 1, 0, 0); g.imageSmoothingEnabled = false; const n = sakin ? .7 : .6 + .22 * Math.sin(k / 9);
    if (!this.tuval.hepsi) { const h = this.ara2('hepsi', 768, 432); Object.keys(this.alan).forEach((a) => h.drawImage(this.kontur(a), 0, 0)); }
    g.globalAlpha = n; g.drawImage(this.tuval.hepsi, 0, 0, 1536, 864); g.globalAlpha = 1; if (this.yanust) { const d = this.yanDolgu[this.ust]; this.yanust.style.opacity = d ? 1 : n; Object.entries(this.yanDolgu).forEach(([ad, c]) => { const g2 = ad === this.ust ? '' : 'none'; if (c.style.display !== g2) c.style.display = g2; }); }
    if (this.ust) { g.fillStyle = 'rgba(255,226,122,.2)'; g.beginPath(); this.alan[this.ust].forEach((q) => { q.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y))); g.closePath(); }); g.fill(); g.drawImage(this.kontur(this.ust), 0, 0, 1536, 864); }
    g.setTransform(4, 0, 0, 4, 0, 0);
  }
  ekran(s, kesik, k) {
    // buyuk ekran (195,54) 81x50: solu karakter, sag alti mikrofon kapatir, asil icerik ortada. kucuk ekran (282,51) 25x59
    const q = this.ara2('ekran', 456, 244), yv = (v) => Math.round(v * 2) / 2, kutu = (ox, oy) => (c, x, y, w, h) => { q.fillStyle = c; q.fillRect(yv(ox + x), yv(oy + y), Math.max(.5, yv(w)), Math.max(.5, yv(h))); }; q.setTransform(4, 0, 0, 4, -776, -200);
    const f = kutu(195, 54), m = kutu(282, 51), n = this.trail.length, son = this.trail[n - 1] || [0, 0], al = (i) => this.trail[n - 48 + i] || [0, 0];
    const zemin = (a, b) => { f(a, 0, 0, 81, 50); f(b, 0, 0, 81, 5); m(a, 0, 0, 25, 59); m(b, 0, 0, 25, 5); };
    if (kesik) {
      zemin('#4a1024', '#7a1f3a'); for (let i = 0; i < 34; i++) f('#ffb4a6', 38 - i / 4, 9 + i / 2, i / 2 + 1, .5); f('#4a1024', 37, 14, 2, 6); f('#4a1024', 37, 22, 2, 2);
      for (let i = 0; i < 48; i++) { const h = .5 + al(i)[0] * 9; f('#ff8f80', 6 + i * 1.5, 35 - h / 2, .5, h); }
      m('#ff8f80', 5, 51 - son[0] * 38, 5, 1 + son[0] * 38); m('#7d2440', 14, 12, 5, 39); m('#ffb4a6', 14, 51, 5, 1);
    } else if (s.mod === 'kayit') {
      zemin('#0b3546', '#15647c'); f('#ff7d7d', 10, 2, 2, 2); f('#1c6379', 5, 27, 74, 1);
      for (let i = 0; i < 48; i++) { const v = al(i), a = .5 + v[0] * 17, b = .5 + v[1] * 17; f(i > 41 ? '#e6fdff' : '#7fdcff', 6 + i * 1.5, 17 - a / 2, 1, a); f(i > 41 ? '#ffe6f0' : '#ffb3d1', 6 + i * 1.5, 38 - b / 2, 1, b); }
      for (let i = 0; i < 13; i++) { m(son[0] * (s.zayif ? .3 : 1) * 13 > i ? (s.zayif ? '#ffc04d' : '#7fdcff') : '#15485c', 4, 50 - i * 3, 7, 2); m(son[1] * 13 > i ? '#ffb3d1' : '#15485c', 13, 50 - i * 3, 7, 2); }
    } else if (s.mod === 'isle') {
      zemin('#2b1c55', '#49338a'); const t = Math.floor(k / 2) % 14;
      for (let i = 0; i < 10; i++) { const w = 18 + (i * 17) % 24, d = t - i; f(d === 0 ? '#ffffff' : d === 1 ? '#d9c4ff' : d === 2 ? '#8a6fd0' : '#5a4399', 19, 9 + i * 4, w, 1); }
      for (let i = 0; i < 3; i++) { const a = Math.floor(s.adim / 3); m(i < a ? '#d9c4ff' : '#46327f', 4, 9 + i * 15, 16, 11); if (i === a) m('#ffffff', 10 + 6 * Math.sin(k / 5), 9 + i * 15, 4, 11); }
    } else if (s.mod === 'bitti') {
      zemin('#6a4c2c', '#8f6a40'); f('#fff6dc', 20, 9, 32, 41); f('#c9a770', 24, 13, 17, 2); for (let i = 0; i < 4; i++) f('#d8c398', 24, 18 + i * 3, 24 - (i % 2) * 7, 1);
      for (let i = 0; i < 8; i++) f('#2b8f7c', 29 + i / 2, 36 + i / 2, 1.5, 2.5); for (let i = 0; i < 18; i++) f('#2b8f7c', 33 + i / 2, 39.5 - i / 2, 1.5, 2.5);
      for (let i = 0; i < 3; i++) { m('#fff6dc', 4, 9 + i * 15, 16, 11); m('#c9a770', 6, 12 + i * 15, 9, 1); m('#d8c398', 6, 15 + i * 15, 12, 1); }
    } else {
      // bosta: buyuk ekranda dongulu oyun, kucuk ekranda o an tasinan sesler
      const o = window.NightGame, t = this.oyunSn(); q.setTransform(1, 0, 0, 1, 0, 0); q.drawImage(o.draw(t), 4, 16, o.W * 2, o.H * 2); q.setTransform(4, 0, 0, 4, -776, -200);
      m('#141b4a', 0, 0, 25, 59); m('#24307a', 0, 0, 25, 5); const tasinan = o.carried(t);
      for (let i = 0; i < 5; i++) { const y = 47 - i * 9, dolu = i < tasinan; m('#0d1236', 4, y - 4, 16, 8); for (let j = 0; j < 4; j++) { const h = dolu ? 3 + 2 * Math.sin(t * 7 + j * 1.9 + i) : 1; m(dolu ? '#ffe9a8' : '#33408c', 6 + j * 3.5, y - h / 2, 2, h); } }
    }
  }
  cizIz() {
    const c = this.izcv; if (!c) return; const g = c.getContext('2d'), W = 360, H = 44, n = this.trail.length, s = this.state; g.clearRect(0, 0, W, H);
    if (s.mod === 'bos' || !n) { g.fillStyle = '#3a3a70'; for (let x = 0; x < W; x += 4) g.fillRect(x, 21, 2, 1); return; }
    const top = Math.max(n, 120), px = (t) => Math.round(t / top * W);
    [...s.bosluk, ...(s.kesikBas !== null ? [[s.kesikBas, s.sn - s.kesikBas]] : [])].forEach(([t, d]) => { g.fillStyle = '#8c2f45'; g.fillRect(px(t), 22, Math.max(3, px(d)), 22); });
    for (let x = 0; x < W; x += 2) { const i = Math.floor(x / W * top); if (i >= n) break; let a = 0, b = 0, m = Math.max(1, Math.floor(top / W * 2)); for (let j = 0; j < m; j++) { const v = this.trail[i + j]; if (v) { a = Math.max(a, v[0]); b = Math.max(b, v[1]); } } g.fillStyle = '#7fdcff'; g.fillRect(x, 21 - Math.round(a * 18), 1, Math.round(a * 18) + 1); g.fillStyle = '#ffb3d1'; g.fillRect(x, 23, 1, Math.round(b * 18)); }
    s.isaretler.forEach((i) => { g.fillStyle = '#ffe27a'; const x = px(i.t); g.fillRect(x, 0, 1, H); g.fillRect(x - 2, 0, 5, 3); });
  }
  sure(n) { const p = (v) => String(v).padStart(2, '0'); return (n >= 3600 ? Math.floor(n / 3600) + ':' : '') + p(Math.floor(n / 60) % 60) + ':' + p(n % 60); }
};
