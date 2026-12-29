"""The game on the idle monitor: a story whose end is its own beginning."""

import json
import shutil
import subprocess
from importlib import resources

import pytest

CHECK = r"""
const calls = [];
const context = (canvas) => new Proxy({}, {
  get: (o, k) => k in o ? o[k] : (...a) => { if (k === "drawImage") calls.push([canvas, ...a]); },
  set: (o, k, v) => { o[k] = v; return true; },
});
global.window = {};
global.document = { createElement: () => { const c = {}; c.getContext = () => (c.g = c.g || context(c)); return c; } };
require(process.argv[1]);
const G = window.NightGame, onRoof = (h) => G.ROOFS.some(([l, r, top]) => h.x >= l && h.x <= r && h.y === top);
const air = [], counts = [];
let last = G.hero(0), leap = 0;
for (let t = 0; t < G.TOTAL; t += 0.02) {
  const h = G.hero(t);
  if (["run", "stand", "pet", "sit"].includes(h.kind) && !onRoof(h)) air.push(t);
  leap = Math.max(leap, Math.hypot(h.x - last.x, h.y - last.y)); last = h;
  if (counts[counts.length - 1] !== G.carried(t)) counts.push(G.carried(t));
}
calls.length = 0;
const out = G.draw(G.TOTAL - 1e-6), [target, first, ...place] = calls[calls.length - 1];
console.log(JSON.stringify({ air, leap, counts, place, onOut: target === out,
  same: first !== out && G.draw(G.TOTAL) === out && G.draw(-1) === out, total: G.TOTAL }));
"""


def test_the_story_closes_on_itself():
    node = shutil.which("node")
    if not node:
        pytest.skip("node yok")
    game = str(resources.files("zabit") / "night" / "game.js")
    run = subprocess.run([node, "-e", CHECK, game], capture_output=True, text=True, encoding="utf-8", check=False)
    assert run.returncode == 0, run.stderr
    got = json.loads(run.stdout)
    assert got["air"] == []  # never walks where there is no roof
    assert got["leap"] < 4  # and never jumps from one place to another
    assert got["counts"] == [0, 1, 2, 3, 4, 5, 4, 3, 2, 1, 0]  # everything gathered is given back
    # The last thing painted is the first picture, filling the screen to the pixel.
    assert got["onOut"] and got["same"] and got["place"] == [0, 0, 162, 100]
