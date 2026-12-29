// The game that plays on the monitor while Zabıt waits. A small hooded figure
// crosses the rooftops, gathers five lost sounds and carries them home. They
// light the screen on the desk, the same night starts on it, and the camera
// goes in: the last picture is the first one, so the story never ends.
//
// Every picture depends on the time alone. Nothing is remembered between two
// frames, which is what lets the end meet the beginning exactly.
"use strict";
window.NightGame = (() => {
  const W = 162, H = 100, PACE = 50, HOME = 846, SEAT = HOME + 47, SCREEN = [63, 27, 47, 29];
  const made = {};
  const sheet = (name, w, h, paint) => {
    if (!made[name]) { const c = document.createElement("canvas"); c.width = w; c.height = h; const g = c.getContext("2d"); paint((color, x, y, a, b) => { g.fillStyle = color; g.fillRect(x, y, a, b); }, g); made[name] = c; }
    return made[name];
  };
  const noise = (n) => { const v = Math.sin(n * 127.1 + 11.7) * 43758.5453; return v - Math.floor(v); };
  const ease = (p) => (p <= 0 ? 0 : p >= 1 ? 1 : p * p * (3 - 2 * p));

  // roofs: left, right, top
  const ROOFS = [[-90, 146, 74], [172, 300, 66], [326, 462, 76], [562, 690, 56], [708, 764, 66], [782, 1040, 74]];
  const LIFT = [474, 536, 76, 56];

  // the walk, written as steps; each one knows when it starts
  const steps = []; let clock = 0, px = 46, py = 74;
  const step = (kind, x, y, time, more) => { steps.push({ kind, x0: px, y0: py, x1: x, y1: y, at: clock, time, ...more }); clock += time; px = x; py = y; return clock; };
  const run = (x) => step("run", x, py, Math.abs(x - px) / PACE), wait = (time, kind = "stand") => step(kind, px, py, time);
  const jump = (x, y, high) => step("jump", x, y, Math.max(.5, Math.abs(x - px) / (PACE * 1.25)), { high });
  wait(1.1); run(140); const j1 = jump(180, 66, 17); run(222); jump(254, 66, 19); run(294);
  jump(334, 76, 13); run(370); const stomp = jump(398, 69, 20); const j3 = jump(424, 76, 12); run(456);
  jump(LIFT[0] + 8, LIFT[2], 11); const liftAt = clock; step("ride", LIFT[1] + 8, LIFT[3], 3); const liftEnd = clock;
  jump(572, 56, 12); run(626); wait(1.3, "pet"); run(684); const j5 = jump(716, 66, 12); run(758); jump(790, 74, 11); run(SEAT);
  wait(.35); const sitAt = clock; wait(.5, "sit"); const giveAt = clock; wait(2.2, "sit"); const nightAt = clock; wait(1.3, "sit"); const zoomAt = clock; wait(2.4, "sit");
  const TOTAL = clock;

  const hero = (t) => {
    const s = steps.find((q) => t < q.at + q.time) || steps[steps.length - 1], p = Math.min(1, Math.max(0, (t - s.at) / s.time));
    let y = s.y0 + (s.y1 - s.y0) * p; if (s.kind === "jump") y -= 4 * s.high * p * (1 - p);
    return { x: s.x0 + (s.x1 - s.x0) * p, y, kind: s.kind, p };
  };
  // the sounds hang where the walk passes, so none can be missed
  const SOUNDS = [j1 - .4, stomp, liftAt + 1.7, j5 - .3, clock].map((at, i) => { if (i === 4) at = steps.find((s) => s.x1 === 254).at + .32; const h = hero(at); return { at, x: Math.round(h.x), y: Math.round(h.y) - 9 }; }).sort((a, b) => a.at - b.at);

  const COLORS = { r: "#7f9bff", h: "#30366e", k: "#12132a", s: "#f0bd98", e: "#1a1020", c: "#7ff0ff", p: "#46539f", w: "#f2f4ff" };
  const sprite = (name, rows) => sheet("s" + name, rows[0].length, rows.length, (b) => rows.forEach((row, y) => [...row].forEach((q, x) => { if (COLORS[q]) b(COLORS[q], x, y, 1, 1); })));
  const BODY = ["....rrrr....", "...rhkkkk...", "..rhkkkkss..", "..rhkcckse..", "..rhkcckss..", "..rhhkkkss..", "...rhkkkk...", "...rhkkkk...", "..rhkkkkkk..", "..rhkkkkkk..", "..rhkkkkkk..", "...hkkkkk..."];
  const LEGS = {
    stand: ["...ppppp....", "...pp.pp....", "...pp.pp....", "...pp.pp....", "...www.www.."],
    run0: ["...pppppp...", "..ppp..ppp..", ".ppp....ppp.", ".pp......pp.", "ww.......www"],
    run1: ["...ppppp....", "...ppppp....", "..ppp.pp....", ".wpp..pp....", ".w....www..."],
    run2: ["...ppppp....", "...pppp.....", "..wpppp.....", "..w.pp......", "....www....."],
    run3: ["...ppppp....", "..pppppp....", ".wpp..ppp...", ".w.....pp...", ".......www.."],
    jump: ["...pppppp...", "..ppp.pppp..", ".ppp....pww.", ".pw......w..", ".w.........."],
  };
  const BACK = ["....rrrrrr....", "...rkkkkkkr...", "..rkkkkkkkkr..", ".ccrkkkkkkrcc.", ".ccrkkkkkkrcc.", "..rkkkkkkkkr..", "...rkkkkkkr...", "..rkkkkkkkkr..", ".rkkkkkkkkkkr.", ".rkkhkkkkhkkr.", ".rkkhkkkkhkkr.", ".rkkkkkkkkkkr.", "..kkkkkkkkkk.."];

  function figure(g, t, h, cam) {
    const x = Math.round(h.x - cam), y = Math.round(h.y);
    if (h.kind === "sit") {
      const up = t < sitAt + .25 ? 2 : 0; g.fillStyle = "#1c1836"; g.fillRect(x - 1, y - 7, 2, 5); g.fillRect(x - 6, y - 2, 12, 2);
      g.drawImage(sprite("back", BACK), x - 7, y - 20 - up); g.fillStyle = "#3c3468"; g.fillRect(x - 7, y - 11, 14, 5); g.fillStyle = "#574c92"; g.fillRect(x - 7, y - 11, 14, 1); return;
    }
    const n = Math.floor(t * 10) % 4, legs = h.kind === "run" ? "run" + n : h.kind === "jump" ? "jump" : "stand", bob = h.kind === "run" && n % 2 ? 1 : h.kind === "stand" && Math.floor(t * 1.6) % 2 ? 1 : 0;
    g.drawImage(sprite(legs, LEGS[legs]), x - 6, y - 5); g.drawImage(sprite("body", BODY), x - 6, y - 17 + bob);
    const arm = (a, b, c, d) => { g.fillStyle = "#4a539c"; g.fillRect(x + a, y - 9 + bob + b, c, d); g.fillStyle = COLORS.s; g.fillRect(x + a + (h.kind === "run" && n < 2 ? 2 : c - 1), y - 9 + bob + b + d, 1, 1); };
    if (h.kind === "pet") { g.fillStyle = "#4a539c"; g.fillRect(x + 1, y - 9, 6, 2); g.fillStyle = COLORS.s; g.fillRect(x + 7, y - 9 + Math.floor(t * 5) % 2, 2, 2); } else if (h.kind === "jump") arm(1, -3, 2, 3); else if (h.kind === "run") arm(n < 2 ? 1 : -3, 0, 3, 2); else arm(-1, 0, 2, 4);
  }
  function sound(g, x, y, t, i) {
    for (let b = 0; b < 3; b++) { const v = 2 + Math.round(1.5 + 1.5 * Math.sin(t * 7 + b * 1.9 + i)); g.fillStyle = "#ffe9a8"; g.fillRect(x - 3 + b * 3, y - v, 2, v * 2); g.fillStyle = "#ffb84d"; g.fillRect(x - 3 + b * 3, y + v - 1, 2, 1); }
  }
  function spark(g, x, y, age, color, seed) {
    if (age < 0 || age > .5) return; g.fillStyle = color;
    for (let i = 0; i < 8; i++) { const a = i * .785 + seed, d = 4 + age * 30; if (i % 2 || age < .3) g.fillRect(Math.round(x + Math.cos(a) * d), Math.round(y + Math.sin(a) * d * .8), 1, 1); }
  }

  const sky = () => sheet("sky", W, H, (b) => {
    ["#121a4d", "#172159", "#1e2a68", "#273478", "#343f8a", "#47499a", "#5d53a6"].forEach((c, i) => b(c, 0, i * 12, W, 28));
    for (let i = 1; i < 7; i++) for (let x = i % 2; x < W; x += 2) b(["#121a4d", "#172159", "#1e2a68", "#273478", "#343f8a", "#47499a"][i - 1], x, i * 12, 1, 1);
    for (let i = 0; i < 46; i++) b(i % 5 ? "#8fa6ff" : "#eef3ff", Math.floor(noise(i) * W), 4 + Math.floor(noise(i + 60) * 44), 1, 1);
    for (let y = -7; y <= 7; y++) { const w = Math.round(Math.sqrt(56 - y * y)); b("#f4efcf", 100 - w, 20 + y, w * 2, 1); } b("#d9d1ac", 96, 16, 3, 2); b("#d9d1ac", 101, 22, 4, 2); b("#d9d1ac", 97, 24, 2, 1);
  });
  const city = (name, wide, base, color, edge, light, seed) => sheet(name, wide, H, (b) => {
    for (let x = 0, i = seed; x < wide; i++) {
      const w = Math.min(wide - x, 12 + Math.floor(noise(i) * 16)), top = base - Math.floor(noise(i + 40) * 26); b(color, x, top, w, H - top); b(edge, x, top, w, 1); if (noise(i + 9) > .6) b(color, x + 4, top - 6, 1, 6);
      for (let y = top + 4; y < H; y += 5) for (let q = x + 2; q < x + w - 2; q += 4) if (noise(q * 3 + y * 7 + seed) > .72) b(light, q, y, 2, 2); x += w;
    }
  });
  const world = () => sheet("world", 1040, H, (b, g) => {
    ROOFS.forEach(([l, r, top], n) => {
      b("#1b1c42", l, top, r - l, H - top); b("#8fa5f5", l - 2, top, r - l + 4, 1); b("#4c5aa8", l - 2, top + 1, r - l + 4, 2); b("#11122e", l, top + 3, r - l, 1);
      for (let y = top + 7; y < H; y += 9) for (let x = Math.max(l, 0) + 5; x < r - 6; x += 11) { const lit = noise(x + y * 3 + n) > .62; b(lit ? "#ffc56b" : "#2a2d62", x, y, 5, 5); if (lit) b("#fff0c0", x, y, 2, 2); }
    });
    const tank = (x, y) => { b("#2a2550", x + 2, y - 8, 1, 8); b("#2a2550", x + 13, y - 8, 1, 8); b("#4a3f7c", x, y - 22, 16, 14); b("#6a5ba6", x, y - 22, 3, 14); b("#352c60", x, y - 17, 16, 1); b("#352c60", x, y - 12, 16, 1); for (let i = 0; i < 5; i++) b("#5a4d94", x + i * 1.5 | 0, y - 23 - i, 16 - i * 3, 1); };
    const chimney = (x, y, h) => { b("#6a4a78", x, y - h, 8, h); b("#8f6a9c", x - 1, y - h, 10, 2); b("#523a62", x, y - h + 5, 8, 1); };
    const mast = (x, y, h) => { b("#5a68b8", x, y - h, 1, h); b("#5a68b8", x - 4, y - h + 3, 9, 1); b("#5a68b8", x - 2, y - h + 7, 5, 1); };
    tank(12, 74); mast(98, 74, 26); chimney(234, 66, 11); mast(284, 66, 22); tank(436, 76); mast(346, 76, 24);
    b("#5a68b8", 580, 36, 1, 20); b("#5a68b8", 616, 36, 1, 20); for (let x = 581; x < 616; x++) b("#9fb0f5", x, 37 + Math.round(2 * Math.sin((x - 581) / 35 * 3.14)), 1, 1);
    b("#7ff0ff", 586, 39, 8, 9); b("#4fb8d8", 586, 46, 8, 2); b("#ff9ebc", 599, 39, 9, 7); b("#d86f96", 599, 44, 9, 2); b("#6a4a78", 634, 48, 14, 8); b("#8f6a9c", 633, 48, 16, 2); mast(672, 56, 22);
    chimney(740, 66, 8);
    // home: the front wall is left out, so the room is seen from the street
    const L = HOME, R = HOME + W + 10; b("#241c48", L - 6, 8, R - L + 6, 66); b("#8fa5f5", L - 9, 6, R - L + 9, 1); b("#4c5aa8", L - 9, 7, R - L + 9, 3); b("#3b2f66", L, 12, R - L, 62);
    for (let x = L + 6; x < R; x += 12) b("#41346e", x, 12, 1, 62); b("#3b2f66", L - 6, 52, 6, 22); b("#ffc56b", L - 6, 50, 6, 1); b("#241c48", L, 12, R - L, 2); b("#6a4a58", L - 6, 74, R - L + 6, 3); b("#4a3348", L - 6, 77, R - L + 6, H - 77); for (let x = L; x < R; x += 18) b("#3a283a", x, 78, 1, 22);
    b("#19245e", L + 24, 22, 22, 20); b("#7a6ab8", L + 23, 21, 24, 1); b("#7a6ab8", L + 23, 42, 24, 2); b("#7a6ab8", L + 23, 21, 1, 22); b("#7a6ab8", L + 46, 21, 1, 22); b("#7a6ab8", L + 35, 22, 1, 20); [[28, 26], [33, 34], [40, 29], [43, 37], [30, 38]].forEach(([x, y]) => b("#eef3ff", L + x, y, 1, 1));
    b("#7a5470", L + 118, 26, 28, 2); [[119, 8, "#ff9ebc"], [123, 6, "#7ff0ff"], [127, 9, "#ffc56b"], [131, 7, "#8fa5f5"], [138, 5, "#7fe0a8"]].forEach(([x, h, c]) => b(c, L + x, 26 - h, 3, h));
    g.globalAlpha = .045; for (let r = 34; r > 6; r -= 4) { g.fillStyle = "#ffcf7a"; g.beginPath(); g.arc(L + 121, 46, r, 0, 7); g.fill(); } g.globalAlpha = 1;
    b("#8a5f6e", L + 56, 61, 72, 2); b("#5d3f52", L + 56, 63, 72, 1); b("#5d3f52", L + 59, 64, 3, 10); b("#5d3f52", L + 122, 64, 3, 10); b("#12132a", L + 83, 58, 7, 3); b("#12132a", L + 60, 24, 53, 35); b("#2c3160", L + 60, 24, 53, 1); b("#aab4e8", L + 66, 60, 18, 1);
    b("#5d3f52", L + 121, 48, 1, 13); b("#ffcf7a", L + 117, 43, 9, 5); b("#fff0c0", L + 119, 47, 5, 1);
  });

  // the game without the way into the screen
  function scene(g, t) {
    const h = hero(t), cam = Math.round(Math.min(HOME, h.x - 58 + (HOME + 58 - SEAT) * ease((h.x - 700) / 150))), far = Math.round(cam * .12) + 20, near = Math.round(cam * .35) + 40; g.drawImage(sky(), 0, 0);
    for (let i = 0; i < 5; i++) if (Math.sin(t * 2 + i * 2.4) > .3) { g.fillStyle = "#ffffff"; g.fillRect([22, 47, 71, 124, 146][i], [18, 9, 27, 12, 30][i], 1, 1); }
    g.drawImage(city("far", 320, 62, "#2c3680", "#3f4b9c", "#6f7fd8", 3), -far, 0); g.drawImage(city("near", 560, 74, "#1f2660", "#35408c", "#d9a45c", 71), -near, 0); g.drawImage(world(), 0, 0, 1040, H, -cam, 0, 1040, H);
    if (cam < 0) { g.fillStyle = "#1b1c42"; g.fillRect(0, 74, -cam, 26); g.fillStyle = "#8fa5f5"; g.fillRect(0, 74, -cam, 1); g.fillStyle = "#4c5aa8"; g.fillRect(0, 75, -cam, 2); }
    // the lift waits, carries, and stays up
    const q = ease((t - liftAt) / (liftEnd - liftAt)), raw = Math.min(1, Math.max(0, (t - liftAt) / (liftEnd - liftAt))), lx = Math.round(LIFT[0] + (LIFT[1] - LIFT[0]) * raw - cam), ly = Math.round(LIFT[2] + (LIFT[3] - LIFT[2]) * raw);
    g.fillStyle = "#5a68b8"; g.fillRect(lx + 8, 0, 1, ly); g.fillStyle = "#ffc56b"; g.fillRect(lx - 4, ly, 26, 2); g.fillStyle = "#a8693c"; g.fillRect(lx - 4, ly + 2, 26, 2); g.fillStyle = q > 0 && q < 1 && Math.floor(t * 6) % 2 ? "#ff6b6b" : "#7fe0a8"; g.fillRect(lx + 7, ly - 2, 3, 2);
    // a cat on the ledge, awake only while it is stroked
    const pet = h.kind === "pet", kx = 636 - cam; g.fillStyle = "#12132a"; g.fillRect(kx, 44, 9, 4); g.fillRect(kx - 1, pet ? 40 : 43, 5, 4); g.fillRect(kx - 1, pet ? 39 : 42, 1, 1); g.fillRect(kx + 3, pet ? 39 : 42, 1, 1); g.fillStyle = "#7f9bff"; g.fillRect(kx + 4, 43, 5, 1);
    g.fillStyle = "#12132a"; g.fillRect(kx + 9, Math.floor(t * (pet ? 5 : 1.2)) % 2 ? 42 : 45, 3, 1); if (pet) { g.fillStyle = "#ffe27a"; g.fillRect(kx, 42, 1, 1); g.fillRect(kx + 2, 42, 1, 1); const r = Math.floor(h.p * 8); g.fillStyle = "#ff9ebc"; g.fillRect(kx + 2, 35 - r, 1, 1); g.fillRect(kx + 4, 35 - r, 1, 1); g.fillRect(kx + 2, 36 - r, 3, 1); g.fillRect(kx + 3, 37 - r, 1, 1); }
    // static, the noise that swallowed a sound
    const ex = 398 - cam + (t < stomp - .7 ? Math.round(5 * Math.sin(t * 2.2)) * Math.min(1, Math.floor((stomp - .7 - t) * 4) / 4) | 0 : 0), dead = t - stomp;
    if (dead < 0) { for (let i = 0; i < 5; i++) { const v = 5 + Math.floor(noise(i + Math.floor(t * 9)) * 4); g.fillStyle = i % 2 ? "#ff6b9a" : "#c94f86"; g.fillRect(ex - 5 + i * 2, 76 - v, 2, v); } g.fillStyle = "#ffffff"; g.fillRect(ex - 3, 71, 2, 2); g.fillRect(ex + 1, 71, 2, 2); g.fillStyle = "#12132a"; g.fillRect(ex - 3, 72, 1, 1); g.fillRect(ex + 1, 72, 1, 1); } else if (dead < .35) { g.fillStyle = "#ff6b9a"; g.fillRect(ex - 7, 74, 14, 2); } spark(g, ex, 72, dead, "#ff9ebc", .3);
    SOUNDS.forEach((s, i) => { if (t < s.at && s.at !== stomp) sound(g, s.x - cam, s.y + Math.round(Math.sin(t * 3 + i)), t, i); spark(g, s.x - cam, s.y, t - s.at, "#ffe9a8", i); });
    // the sounds go into the screen one by one
    const [sx, sy, sw, sh] = SCREEN, given = Math.floor((t - giveAt) / .4); if (cam === HOME) { g.fillStyle = "#0b0c1e"; g.fillRect(sx, sy, sw, sh); }
    if (t >= giveAt) for (let i = 0; i < 5; i++) { const p = (t - giveAt - i * .4) / .4, bx = sx + 5 + i * 8; if (p > 0 && p < 1) sound(g, Math.round(50 + (bx + 2 - 50) * p), Math.round(50 + (sy + 14 - 50) * p - 26 * p * (1 - p)), t, i); if (given > i) { const v = 5 + Math.round(3 * Math.sin(t * 6 + i * 1.7)); g.fillStyle = "#ffe9a8"; g.fillRect(bx, sy + 14 - v, 5, v * 2); } }
    figure(g, t, h, cam);
  }
  let plain = null;
  const page = (name) => sheet(name, W, H, () => {}).getContext("2d");
  function draw(t) {
    t = ((t % TOTAL) + TOTAL) % TOTAL; const out = page("out"); out.imageSmoothingEnabled = false; out.setTransform(1, 0, 0, 1, 0, 0);
    if (t < nightAt) { scene(out, t); return made.out; }
    if (!plain) { plain = page("first"); scene(plain, 0); } const room = page("room"); scene(room, t);
    const [sx, sy, sw, sh] = SCREEN, big = W / sw, k = Math.pow(big, ease((t - zoomAt) / (TOTAL - zoomAt - .1))), tall = H / sh, kv = Math.pow(tall, Math.log(k) / Math.log(big)), fx = sx * big / (big - 1), fy = sy * tall / (tall - 1), X = Math.round(fx - (fx - sx) * k), Y = Math.round(fy - (fy - sy) * kv);
    out.drawImage(made.room, 0, 0, W, H, fx - fx * k, fy - fy * kv, W * k, H * kv); const open = ease((t - nightAt) / .4), w = Math.round(sw * k), v = Math.round(sh * kv), half = Math.round(v * open / 2) * 2 || 1;
    out.fillStyle = "#0b0c1e"; out.fillRect(X, Y, w, v); if (open < 1) { out.fillStyle = "#ffffff"; out.fillRect(X, Y + Math.round((v - half) / 2), w, half); } else out.drawImage(made.first, X, Y, w, v);
    return made.out;
  }
  // how many of the five sounds are being carried
  const carried = (t) => { t = ((t % TOTAL) + TOTAL) % TOTAL; return SOUNDS.filter((s) => t >= s.at).length - Math.max(0, Math.min(5, Math.floor((t - giveAt) / .4) + (t >= giveAt ? 1 : 0))); };
  return { W, H, TOTAL, STILL: SOUNDS[0].at - .12, draw, carried, hero, SOUNDS, ROOFS };
})();
