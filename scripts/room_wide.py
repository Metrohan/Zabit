"""Odanin iki yanina yeni alan cizer: 2496x864, cekirdek x=480'de aynen durur."""
import math
import random
import sys

from PIL import Image, ImageDraw

random.seed(7)
core = Image.open(sys.argv[1]).convert("RGB")  # 1536x864
S = 3
W, H = 2496 // S, 864 // S
im = Image.new("RGB", (W, H), (20, 24, 43))
d = ImageDraw.Draw(im)


def X(x):
    return int(round((x + 480) / S))


def Y(y):
    return int(round(y / S))


def rect(x0, y0, x1, y1, c):
    a, b, e, f = X(x0), Y(y0), X(x1) - 1, Y(y1) - 1
    if e < a or f < b:
        return
    d.rectangle([a, b, e, f], fill=c)


def poly(pts, c):
    d.polygon([(X(x), Y(y)) for x, y in pts], fill=c)


def line(pts, c, w=1):
    d.line([(X(x), Y(y)) for x, y in pts], fill=c, width=w)


def ell(cx, cy, rx, ry, c, outline=None):
    d.ellipse([X(cx - rx), Y(cy - ry), X(cx + rx), Y(cy + ry)], fill=c, outline=outline)


def mul(c, k):
    return tuple(max(0, min(255, int(v * k))) for v in c)


OUT = (4, 6, 14)
WALL = (20, 24, 43)
WALL_D = (13, 16, 32)

# ---------------------------------------------------------------- SAG YAN
# duvar, hafif lekeli
rect(1536, 0, 2016, 864, WALL)
for _ in range(260):
    x = random.randrange(1536, 2016)
    y = random.randrange(0, 700)
    rect(x, y, x + random.choice([4, 8, 12]), y + random.choice([4, 4, 8, 16]), mul(WALL, random.choice([0.88, 0.93, 1.06, 1.1])))

# supurgelik ve zemin
FLOOR_Y = 716
rect(1536, 696, 2016, FLOOR_Y, (10, 12, 24))
rect(1536, 696, 2016, 700, (26, 30, 52))
for y in range(FLOOR_Y, 864, 4):
    k = 0.8 + 0.5 * (y - FLOOR_Y) / 150
    run = 0
    for x in range(1536, 2016, 4):
        if run <= 0:
            tone = random.choice([0.94, 1.0, 1.0, 1.05])
            run = random.randrange(6, 20)
        run -= 1
        rect(x, y, x + 4, y + 4, mul((27, 17, 15), k * tone))
    if (y - FLOOR_Y) % 28 == 0:
        rect(1536, y, 2016, y + 4, (15, 10, 11))
for row in range(0, 6):
    x = random.randrange(1700, 2000)
    y = FLOOR_Y + row * 28
    rect(x, y, x + 4, y + 28, (15, 10, 11))

# kapi (en sagda)
DOOR_X = 1868
rect(DOOR_X - 16, 60, 2016, 712, (28, 32, 54))        # kasa
rect(DOOR_X - 16, 60, DOOR_X - 12, 712, (40, 46, 74))
rect(DOOR_X, 76, 2016, 712, (15, 18, 34))             # kanat
rect(DOOR_X, 76, DOOR_X + 4, 712, OUT)
rect(DOOR_X - 16, 56, 2016, 60, OUT)
for (py0, py1) in ((110, 360), (400, 670)):
    rect(DOOR_X + 28, py0, 2016, py1, (11, 13, 27))
    rect(DOOR_X + 28, py0, 2016, py0 + 4, OUT)
    rect(DOOR_X + 28, py0, DOOR_X + 32, py1, OUT)
    rect(DOOR_X + 32, py1 - 4, 2016, py1, (24, 28, 48))
# kol
rect(DOOR_X + 8, 452, DOOR_X + 20, 484, (52, 56, 78))
rect(DOOR_X + 8, 464, DOOR_X + 40, 472, (70, 74, 100))
rect(DOOR_X + 8, 472, DOOR_X + 40, 476, OUT)
# kapi altindan sizan koridor isigi
rect(DOOR_X + 4, 708, 2016, 712, (120, 84, 40))
rect(DOOR_X + 4, 712, 2016, 716, (70, 46, 24))
for i, x in enumerate(range(DOOR_X - 40, 2016, 4)):
    for j, y in enumerate(range(716, 760, 4)):
        px = im.getpixel((X(x), Y(y)))
        g = max(0.0, 1 - j / 11) * (0.5 if x < DOOR_X else 1.0)
        im.putpixel((X(x), Y(y)), tuple(int(p + (q - p) * 0.35 * g) for p, q in zip(px, (120, 80, 40))))

# raflar (cekirdekten devam edip biter)
SHELF = (58, 38, 31)
def lerp(a, b, t):
    t = max(0.0, min(1.0, t))
    return tuple(int(p + (q - p) * t) for p, q in zip(a, b))
for (sy, ex) in ((20, 1660), (156, 1660)):
    for x in range(1536, ex, 4):
        t = (x - 1536) / 90.0
        rect(x, sy, x + 4, sy + 16, lerp((15, 13, 22), mul(SHELF, 0.85), t))
        rect(x, sy, x + 4, sy + 4, lerp((16, 14, 24), SHELF, t))
        rect(x, sy + 16, x + 4, sy + 22, lerp((8, 9, 18), (22, 16, 18), t))
    rect(1536, sy - 4, ex, sy, OUT)
    rect(1536, sy + 22, ex, sy + 26, OUT)
    rect(ex, sy - 4, ex + 4, sy + 26, OUT)
    rect(1616, sy + 26, 1622, sy + 60, OUT)
    line([(1622, sy + 56), (1650, sy + 26)], OUT, 1)
# alt rafta kitaplar
bx = 1548
for (bw, bh, col) in ((14, 84, (30, 40, 72)), (10, 72, (60, 30, 36)), (16, 92, (24, 50, 54)), (12, 78, (70, 56, 40)), (10, 66, (36, 34, 60))):
    rect(bx, 156 - bh, bx + bw, 156, col)
    rect(bx, 156 - bh, bx + 4, 156, mul(col, 0.6))
    rect(bx, 156 - bh + 12, bx + bw, 156 - bh + 16, mul(col, 1.5))
    bx += bw + 2
# egik son kitap
poly([(bx + 2, 156), (bx + 34, 92), (bx + 46, 98), (bx + 16, 156)], (34, 44, 66))
# ust rafta kutu
rect(1564, 0, 1630, 16, (16, 18, 33))
rect(1564, 6, 1630, 10, (30, 34, 54))

# cerceveli poster: hilal ve tepeler
PX0, PY0, PX1, PY1 = 1692, 196, 1828, 392
rect(PX0 - 8, PY0 - 8, PX1 + 8, PY1 + 8, OUT)
rect(PX0 - 4, PY0 - 4, PX1 + 4, PY1 + 4, (44, 40, 52))
rect(PX0, PY0, PX1, PY1, (16, 22, 48))
for y in range(PY0, PY1, 4):
    k = (y - PY0) / (PY1 - PY0)
    rect(PX0, y, PX1, y + 4, (int(14 + 14 * k), int(20 + 16 * k), int(46 + 26 * k)))
for _ in range(16):
    x = random.randrange(PX0 + 4, PX1 - 8)
    y = random.randrange(PY0 + 4, PY0 + 110)
    rect(x, y, x + 4, y + 4, (90, 110, 160))
ell(1790, 244, 22, 22, (150, 150, 170))
ell(1800, 238, 20, 20, (18, 25, 54))
poly([(PX0, PY1), (PX0, 330), (1730, 296), (1766, 336), (1796, 312), (PX1, 344), (PX1, PY1)], (10, 13, 30))
poly([(PX0, PY1), (PX0, 356), (1740, 340), (1790, 368), (PX1, 360), (PX1, PY1)], (6, 8, 20))

# sandigin devami (one yakin olan)

# amfi
AX0, AY0, AX1, AY1 = 1704, 556, 1852, 772
rect(AX0 - 4, AY0 - 4, AX1 + 4, AY1 + 4, OUT)
rect(AX0, AY0, AX1, AY1, (20, 22, 38))
rect(AX0, AY0, AX1, AY0 + 4, (44, 48, 72))
rect(AX0 + 8, AY0 + 12, AX1 - 8, AY0 + 40, (34, 30, 34))    # kumanda paneli
for i in range(5):
    cx = AX0 + 24 + i * 24
    rect(cx - 4, AY0 + 20, cx + 4, AY0 + 32, (86, 84, 96))
    rect(cx - 4, AY0 + 28, cx + 4, AY0 + 32, (40, 40, 52))
rect(AX1 - 20, AY0 + 22, AX1 - 16, AY0 + 26, (220, 50, 46))  # led
rect(AX0 + 8, AY0 + 52, AX1 - 8, AY1 - 12, (11, 13, 25))    # izgara
for y in range(AY0 + 52, AY1 - 12, 4):
    for x in range(AX0 + 8, AX1 - 8, 4):
        if ((x // 4) + (y // 4)) % 2 == 0:
            rect(x, y, x + 4, y + 4, (17, 20, 36))
ell((AX0 + AX1) / 2, AY0 + 124, 50, 50, None, outline=(24, 28, 48))
rect(AX0 + 16, AY0 + 60, AX0 + 52, AY0 + 68, (70, 66, 60))  # marka plakasi
rect(AX0 + 40, AY0 - 16, AX1 - 40, AY0 - 12, (40, 44, 66))  # tutamak
rect(AX0 + 40, AY0 - 16, AX0 + 44, AY0 - 4, (40, 44, 66))
rect(AX1 - 44, AY0 - 16, AX1 - 40, AY0 - 4, (40, 44, 66))
rect(AX0, AY1 + 4, AX1 + 20, AY1 + 12, (10, 7, 9))          # zemin golgesi
# kablo
line([(AX0 + 4, AY1 - 4), (1690, 790), (1676, 812), (1700, 832), (1760, 838), (1800, 826)], (6, 7, 14), 1)

# ---------------------------------------------------------------- SOL YAN
rect(-480, 0, 0, 864, WALL_D)
for _ in range(260):
    x = random.randrange(-480, 0)
    y = random.randrange(0, 560)
    rect(x, y, x + random.choice([4, 8, 12]), y + random.choice([4, 4, 8, 16]), mul(WALL_D, random.choice([0.85, 0.92, 1.1, 1.18])))

# duvarda poster: plak kapagi gibi halkalar
QX0, QY0, QX1, QY1 = -438, 70, -292, 262
rect(QX0 - 8, QY0 - 8, QX1 + 8, QY1 + 8, OUT)
rect(QX0 - 4, QY0 - 4, QX1 + 4, QY1 + 4, (34, 34, 52))
rect(QX0, QY0, QX1, QY1, (12, 14, 30))
cxq, cyq = (QX0 + QX1) / 2, (QY0 + QY1) / 2 - 8
for r, c in ((60, (26, 30, 58)), (48, (14, 17, 36)), (36, (30, 36, 68)), (24, (14, 17, 36)), (12, (60, 56, 84))):
    ell(cxq, cyq, r, r, c)
for i in range(4):
    rect(QX0 + 16, QY1 - 28 + i * 6, QX0 + 60 + (i % 2) * 30, QY1 - 26 + i * 6, (40, 44, 70))

# duvar rafi ve ustundekiler
rect(-452, 328, -268, 344, (40, 28, 26))
rect(-452, 328, -268, 332, (58, 40, 34))
rect(-452, 344, -268, 348, OUT)
rect(-436, 348, -430, 372, OUT)
rect(-292, 348, -286, 372, OUT)
bx = -444
for (bw, bh, col) in ((12, 56, (24, 32, 60)), (14, 66, (48, 26, 32)), (10, 50, (20, 40, 44)), (14, 60, (40, 38, 62))):
    rect(bx, 328 - bh, bx + bw, 328, col)
    rect(bx, 328 - bh, bx + 4, 328, mul(col, 0.6))
    rect(bx, 328 - bh + 10, bx + bw, 328 - bh + 14, mul(col, 1.5))
    bx += bw + 2
# kucuk hoparlor
rect(-372, 276, -328, 328, OUT)
rect(-368, 280, -332, 328, (22, 24, 40))
ell(-350, 296, 8, 8, (10, 11, 22), outline=(44, 48, 74))
ell(-350, 316, 6, 6, (10, 11, 22), outline=(44, 48, 74))
# kucuk saksi
rect(-312, 304, -288, 328, (84, 50, 38))
rect(-316, 300, -284, 308, (100, 60, 44))
for (dx, dy) in ((-12, -20), (-4, -32), (4, -24), (12, -16), (0, -14), (-8, -8), (8, -6)):
    rect(-300 + dx - 4, 300 + dy, -300 + dx + 4, 300 + dy + 12, random.choice([(22, 60, 44), (30, 78, 52), (16, 44, 36)]))

# perde (pencerenin soluna toplanmis)
CU0, CU1, CUB = -228, -62, 508
for x in range(CU0, CU1, 4):
    ph = (x - CU0) / 26.0
    v = math.sin(ph * 2 * math.pi)
    k = 0.75 + 0.55 * max(0.0, v) + 0.12 * (x - CU0) / (CU1 - CU0)
    c = mul((20, 24, 52), k)
    if v < -0.7:
        c = (6, 8, 20)
    bot = CUB + int(6 * math.sin(ph * 2 * math.pi + 1.0))
    rect(x, 0, x + 4, bot, c)
    rect(x, bot, x + 4, bot + 4, OUT)
rect(CU0 - 4, 0, CU0, CUB, OUT)
rect(CU1, 0, CU1 + 4, 440, OUT)
# perde bagi
rect(CU0, 300, CU1, 312, (40, 34, 50))
rect(CU0, 312, CU1, 316, OUT)

# pencere kanadi (iceri acilmis, sola dogru buyur)
def py(y0, x):
    return y0 + (330 - y0) * x / 770.0

LX0 = -58
for x in range(LX0, 0, 4):
    for y in range(0, int(py(440, x)), 4):
        k = 0.8 + 0.4 * (((x // 4) * 7 + (y // 28)) % 3) / 2
        rect(x, y, x + 4, y + 4, mul((10, 28, 70), k))
for y0, th in ((68, 8), (218, 8), (337, 8), (432, 14)):
    for x in range(LX0, 0, 4):
        yy = py(y0, x)
        rect(x, yy, x + 4, yy + th, (7, 11, 26))
        rect(x, yy, x + 4, yy + 2, (30, 52, 104))
rect(LX0 - 16, 0, LX0, py(446, LX0), (14, 22, 48))
rect(LX0 - 16, 0, LX0 - 12, py(446, LX0), (34, 56, 108))
rect(LX0 - 20, 0, LX0 - 16, py(446, LX0), OUT)
rect(LX0 - 4, 0, LX0, py(440, LX0), OUT)

# pervaz
rect(-70, 444, 0, 470, (3, 5, 14))
rect(-70, 440, 0, 444, (24, 38, 84))
rect(-74, 440, -70, 474, OUT)
rect(-66, 470, 0, 476, (16, 20, 38))
# pervazdaki kitap yigininin devami
rect(-26, 446, 0, 468, (10, 14, 30))
rect(-26, 446, 0, 450, (30, 44, 90))
rect(-22, 456, 0, 460, (24, 34, 70))
# radyatorun devami
for x in range(-56, 0, 4):
    c = (15, 18, 34) if ((x // 4) % 5) else (6, 8, 18)
    rect(x, 516, x + 4, 580, c)
rect(-60, 512, 0, 516, (26, 30, 52))
rect(-60, 512, -56, 580, OUT)

# yatak
def bed_top(x):
    # cekirdekteki yatagin ust kenari olculdu: x=0'da 544, her pikselde 0.165 asagi
    return 544 + 0.165 * x

# baslik (sol dipte)
rect(-480, 392, -436, 864, (26, 18, 22))
rect(-440, 392, -436, 864, (52, 36, 36))
rect(-480, 388, -436, 392, OUT)
rect(-436, 400, -432, 864, OUT)

for y in range(440, 864, 4):
    run = 0
    n = 0.5
    for x in range(-436, 0, 4):
        top = bed_top(x)
        if y < int(top):
            continue
        if run <= 0:
            n = random.random()
            run = random.randrange(3, 12)
        run -= 1
        moon = max(0.0, min(1.0, (x + 300) / 240.0))
        dy = y - top
        if dy < 8:
            c = mul((46, 64, 134), 0.3 + 0.7 * moon)
        elif dy < 56:
            base = (40, 58, 126) if n < 0.3 else ((24, 34, 80) if n < 0.7 else (13, 19, 46))
            c = mul(base, 0.35 + 0.65 * moon)
        elif dy < 110 + 30 * math.sin(x / 60.0):
            c = (9, 15, 33) if n < 0.7 else (13, 20, 42)
        else:
            c = (22, 26, 46) if n < 0.6 else ((28, 31, 53) if n < 0.9 else (18, 21, 39))
        rect(x, y, x + 4, y + 4, c)
for x in range(-436, 0, 4):
    top = bed_top(x)
    rect(x, top - 4, x + 4, top, OUT)
# battaniye kivrimlari
for (x0, yb, amp) in ((-400, 690, 26), (-280, 720, 34), (-150, 700, 30)):
    pts = [(x0 + i * 12, yb + amp * math.sin(i / 5.0) + i * 6) for i in range(0, 16)]
    line(pts, (6, 9, 22), 1)
    line([(a + 4, b + 4) for a, b in pts], (40, 44, 72), 1)
# carsafin on kivrimi: cekirdekteki buyuk yayi surdur
line([(0, 668), (-40, 660), (-100, 664), (-180, 684), (-260, 716), (-340, 760), (-420, 820)], (5, 7, 18), 2)
line([(0, 676), (-40, 668), (-100, 672), (-180, 692), (-260, 724), (-340, 768), (-420, 828)], (52, 54, 84), 1)
# yastik
PCX, PCY = -326, bed_top(-326) - 2
d.rounded_rectangle([X(PCX - 100), Y(PCY - 34), X(PCX + 100), Y(PCY + 46)], radius=7, fill=OUT)
d.rounded_rectangle([X(PCX - 96), Y(PCY - 30), X(PCX + 96), Y(PCY + 40)], radius=6, fill=(30, 35, 62))
d.rounded_rectangle([X(PCX - 92), Y(PCY - 30), X(PCX + 96), Y(PCY + 14)], radius=6, fill=(42, 49, 84))
d.rounded_rectangle([X(PCX - 40), Y(PCY - 30), X(PCX + 92), Y(PCY - 14)], radius=3, fill=(58, 70, 118))
line([(PCX - 70, PCY + 6), (PCX - 20, PCY - 4), (PCX + 40, PCY + 2)], (26, 30, 56), 1)
line([(PCX + 60, PCY + 20), (PCX + 86, PCY + 4)], (22, 26, 50), 1)

# ---------------------------------------------------------------- BIRLESTIR
big = im.resize((W * S, H * S), Image.NEAREST)
bp = big.load()
cp = core.load()

# dikiste cekirdegin kenar rengini kisa mesafede tasir (yatay yapilar kesilmesin)
def smear(side):
    for y in range(864):
        if side < 0:
            edge = [cp[i, y] for i in range(0, 6)]
        else:
            edge = [cp[1535 - i, y] for i in range(0, 6)]
        e = tuple(sum(c[k] for c in edge) // len(edge) for k in range(3))
        for dd in range(0, 44):
            x = 479 - dd if side < 0 else 2016 + dd
            w = math.exp(-dd / 11.0)
            p = bp[x, y]
            bp[x, y] = tuple(int(p[k] + (e[k] - p[k]) * w) for k in range(3))

smear(-1)

# Yatagin devami cekirdekteki battaniyenin kendi dokusundan kurulur: duz gurultu
# onun yaninda yama gibi duruyordu. Doku "yatak koordinatinda" tasinir (ust kenardan
# derinlik korunur), boylece kivrimlar ust kenara paralel kalir. Ayna degil kaydirma:
# aynalanan kivrimlar dikiste V cizer.
BP, BB, BF = 200, 30, 30          # doku periyodu, kaynak baslangici, gecis genisligi
def src_top(u):
    return 544 + 0.165 * u
def blanket(u, v):
    """Cekirdekte, ust kenardan v piksel asagidaki battaniye rengi."""
    lim = 331 - 0.53 * u          # altinda battaniye biter, karyola ve zemin baslar
    if v > lim:
        r = lim / 2.0
        m = (v - lim) % (2 * r)
        v = lim - m if m < r else lim - (2 * r - m)
    y = int(src_top(u) + v)
    return cp[int(u), max(0, min(863, y))]
def mix(a, b, w):
    return tuple(int(a[k] + (b[k] - a[k]) * w) for k in range(3))
PILLOW = (int(PCX - 100), int(PCY - 34), int(PCX + 100), int(PCY + 46))
saved = {}
for x in range(PILLOW[0], PILLOW[2] + 1):
    for y in range(PILLOW[1], PILLOW[3] + 1):
        saved[(x, y)] = bp[x + 480, y]
for x in range(-436, 0):
    e = -x                         # dikisten uzaklik
    t = (-e) % BP
    for y in range(max(0, int(bed_top(x))), 864):
        v = y - bed_top(x)
        c = blanket(BB + t, v)
        if t >= BP - BF:           # periyot sonu bir sonrakinin basina erir
            c = mix(c, blanket(t - (BP - BF), v), (t - (BP - BF)) / float(BF))
        if e <= BF:                # dikisin dibinde cekirdegin ilk sutunlarina erir
            c = mix(blanket(e, v), c, e / float(BF))
        k = 1.0 - 0.30 * min(1.0, e / 436.0)
        bp[x + 480, y] = (int(c[0] * k), int(c[1] * k), int(c[2] * k))
for (x, y), c in saved.items():
    inside = 6 <= x - PILLOW[0] <= PILLOW[2] - PILLOW[0] - 6 or 6 <= y - PILLOW[1] <= PILLOW[3] - PILLOW[1] - 6
    if inside:
        bp[x + 480, y] = c

# sagda yalniz raf satirlari tasinir; nesneler asagida cekirdegin kendi pikselinden kurulur
def put(x, y, c):
    bp[x + 480, y] = c

def brown(c):
    return c[0] > c[2] + 8 and c[0] > 30

# sandik: cekirdekte yakin kosesi tam kenarda kesiliyor. Devami aynalanmaz (ayna kapagi
# ve yan yuzu perspektifin tersine cevirir). Olculer cekirdekten: kapagin on kenari 0.153
# egimle saga iner, arka kenari dikiste y=729'dadir ve hafifce iner; yan yuz yakin koseden
# arka koseye cikar. Her sey 2 piksellik izgarada cizilir, cekirdegin dokusu gibi.
CX0, CY0 = 1540, 771              # yakin ust kose
CX1, CY1 = 1588, 738              # arka sag kose
CSL = (CY1 - CY0) / float(CX1 - CX0)
CSRC = 1470                       # on yuzun duz bir sutunu: govde dokusu buradan
def q2(v):
    return int(v) // 2 * 2
def c_back(x):                    # kapagin arka kenari; koseye yaklasirken pah kirar
    y = 729 + 0.07 * (x - 1535)
    return y if x < CX1 - 10 else y + (x - (CX1 - 10)) * 0.6
def c_edge(x):                    # kapagin one/yana bakan kenari
    return CY0 + 0.153 * (x - CX0) if x < CX0 else CY0 + CSL * (x - CX0)
def c_bottom(x):                  # yan yuzun alt kenari (yakin kose ekranin altinda)
    return 867 + CSL * (x - CX0)
SRC_EDGE = int(CY0 + 0.153 * (CSRC - CX0))
for x in range(1536, CX1 + 2):
    xq = q2(x)
    back, edge, bottom = q2(c_back(xq)), q2(c_edge(xq)), q2(c_bottom(xq))
    side = xq >= CX0
    for y in range(back - 2, min(864, bottom)):
        yq = q2(y)
        d = edge - yq                                       # kapak kenarindan yukari uzaklik
        if yq < back:
            c = (2, 3, 8)                                   # arka kenarin cizgisi
        elif yq < edge:
            # kapak: disinda acik bir cerceve seridi, icinde koyu bir cizgi, ortasi duz degil
            if side and d <= 6:
                c = (30, 36, 64)                            # yana bakan kenar pahi (isik alan)
            elif side and d <= 8:
                c = (5, 7, 16)
            elif yq - back <= 4:
                c = (22, 27, 49)                            # arka cerceve seridi
            elif yq - back <= 6:
                c = (6, 8, 18)
            else:
                n = ((xq * 7 + yq * 13) // 2) % 23
                c = (11, 14, 27) if n == 0 else ((17, 22, 40) if n in (5, 6) else (14, 18, 33))
        elif yq < edge + 4:
            c = (48, 54, 92) if side else (62, 68, 112)     # kapak kenarinin isigi
        else:
            c = cp[CSRC, min(863, y - edge + SRC_EDGE)]
            if side:
                c = tuple(int(v * 0.72) for v in c)
        put(x, y, c)
# yakin kose kayisi ve arka kose: koyu cizgi, acik kayis, koyu cizgi
for x0, w in ((1536, 10), (CX1 - 4, 6)):
    for i in range(w):
        x = x0 + i
        edge, bottom = q2(c_edge(q2(x))), q2(c_bottom(q2(x)))
        for y in range(edge, min(864, bottom)):
            dark = i < 2 or i >= w - 2
            c = (3, 4, 10) if dark else ((34, 38, 68) if x0 == 1536 else (24, 28, 50))
            if not dark and (y - edge < 12 or (bottom - y < 14 and bottom <= 864)):
                c = (70, 78, 128) if x0 == 1536 else (48, 54, 92)   # kose koruyucusu
            put(x, y, c)
# yere dusen golge
for x in range(CX0, CX1 + 2):
    b0 = q2(c_bottom(q2(x)))
    for y in range(b0, min(864, b0 + 6)):
        put(x, y, (4, 4, 9))

# gitar: simetrik bir nesne, sol yarisi kendi ekseninde sag yarisina yansir
def axis(y):
    return 1514 + (720 - y) * 0.053

for y in range(366, 724):
    ax = axis(y)
    if y >= 580:                                   # govde
        xl = None
        for x in range(1425, 1500):
            if brown(cp[x, y]):
                xl = x - 3
                break
        if xl is None:
            continue
        reach = ax - xl
    elif y >= 436:                                 # sap
        reach = 19
    else:                                          # kafa ve burgular
        reach = 40
    for x in range(1536, int(ax + reach) + 1):
        src = int(round(2 * ax - x))
        if src < 0 or src >= 1536:
            continue
        c = cp[src, y]
        if y < 580:
            wallish = abs(c[0] - 14) + abs(c[1] - 18) + abs(c[2] - 34) < 30 and not brown(c)
            if wallish and (x - ax) > (14 if y >= 436 else 22):
                continue
        put(x, y, c)

# dis kenarlara dogru hafif kararma
for x in list(range(0, 480)) + list(range(2016, 2496)):
    dist = (480 - x) if x < 480 else (x - 2015)
    k = 1.0 - 0.38 * (dist / 480.0) ** 1.6
    for y in range(864):
        p = bp[x, y]
        bp[x, y] = (int(p[0] * k), int(p[1] * k), int(p[2] * k))

big.paste(core, (480, 0))
big.save(sys.argv[2])
print(big.size)
