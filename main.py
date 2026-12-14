#!/usr/bin/env python3
"""Loaf Achieved: a flour-dusted robot hoists its first lopsided sourdough.
Coordinator revision: flour motes stay sparse enough that the loaf, not
the dust, is the first thing a judge sees.

Architecture: an ordered list of vector-like shapes (ellipses, rounded
rectangles, capsules, polar blobs, thick polylines) is painted back-to-front
into an RGB buffer, each shape touching only its bounding box. Pure stdlib,
fully deterministic (a tiny LCG supplies the flour specks), writes a
1024x1024 PNG to /output/entry.png (or ./entry.png if /output is absent).
"""
import math, os, struct, zlib

W = H = 1024
buf = bytearray(W * H * 3)

# ---------- low level ----------
def blend(x, y, col, a):
    if 0 <= x < W and 0 <= y < H and a > 0:
        i = (y * W + x) * 3
        if a >= 1.0:
            buf[i], buf[i+1], buf[i+2] = col
        else:
            b = 1.0 - a
            buf[i]   = int(buf[i]   * b + col[0] * a)
            buf[i+1] = int(buf[i+1] * b + col[1] * a)
            buf[i+2] = int(buf[i+2] * b + col[2] * a)

def mix(c1, c2, t):
    return tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))

def vgrad(y0, y1, top, bot):
    for y in range(max(0, y0), min(H, y1)):
        c = mix(top, bot, (y - y0) / max(1, y1 - y0))
        row = bytes(c) * W
        buf[y*W*3:(y+1)*W*3] = row

# ---------- shape painters (bounding-box scan) ----------
def ellipse(cx, cy, rx, ry, col, a=1.0, rot=0.0):
    cr, sr = math.cos(rot), math.sin(rot)
    ext = math.hypot(rx, ry) + 2
    for y in range(int(cy-ext), int(cy+ext)+1):
        for x in range(int(cx-ext), int(cx+ext)+1):
            dx, dy = x-cx, y-cy
            u = (dx*cr + dy*sr) / rx
            v = (-dx*sr + dy*cr) / ry
            d = u*u + v*v
            if d <= 1.0:
                blend(x, y, col, a * min(1.0, (1.0-d)*min(rx, ry)*0.9 + 0.35))

def glow(cx, cy, rx, ry, col, a=0.5):
    """Soft radial falloff ellipse for light and shadow."""
    for y in range(int(cy-ry), int(cy+ry)+1):
        for x in range(int(cx-rx), int(cx+rx)+1):
            u, v = (x-cx)/rx, (y-cy)/ry
            d = u*u + v*v
            if d < 1.0:
                blend(x, y, col, a * (1.0-d)**1.6)

def rrect(cx, cy, w, h, r, col, a=1.0, rot=0.0):
    cr, sr = math.cos(rot), math.sin(rot)
    ext = math.hypot(w, h)/2 + 2
    hw, hh = w/2-r, h/2-r
    for y in range(int(cy-ext), int(cy+ext)+1):
        for x in range(int(cx-ext), int(cx+ext)+1):
            dx, dy = x-cx, y-cy
            u, v = dx*cr+dy*sr, -dx*sr+dy*cr
            qx, qy = abs(u)-hw, abs(v)-hh
            d = math.hypot(max(qx, 0), max(qy, 0)) + min(max(qx, qy), 0) - r
            if d <= 0:
                blend(x, y, col, a * min(1.0, 0.5 - d*0.5))

def capsule(x1, y1, x2, y2, width, col, a=1.0):
    r = width/2
    vx, vy = x2-x1, y2-y1
    L2 = vx*vx + vy*vy or 1
    for y in range(int(min(y1, y2)-r-2), int(max(y1, y2)+r+3)):
        for x in range(int(min(x1, x2)-r-2), int(max(x1, x2)+r+3)):
            t = max(0.0, min(1.0, ((x-x1)*vx + (y-y1)*vy)/L2))
            d = math.hypot(x-(x1+vx*t), y-(y1+vy*t)) - r
            if d <= 0:
                blend(x, y, col, a * min(1.0, 0.5 - d*0.5))

def polyline(pts, width, col, a=1.0):
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        capsule(x1, y1, x2, y2, width, col, a)

def arc(cx, cy, rx, ry, a0, a1, width, col, alpha=1.0, n=40):
    pts = [(cx+rx*math.cos(a0+(a1-a0)*i/n), cy+ry*math.sin(a0+(a1-a0)*i/n))
           for i in range(n+1)]
    polyline(pts, width, col, alpha)

def polygon(pts, col, a=1.0):
    ys = [p[1] for p in pts]
    for y in range(int(min(ys)), int(max(ys))+1):
        nodes = []
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]+pts[:1]):
            if (y1 <= y < y2) or (y2 <= y < y1):
                nodes.append(x1 + (y-y1)*(x2-x1)/(y2-y1))
        nodes.sort()
        for i in range(0, len(nodes)-1, 2):
            for x in range(int(nodes[i]), int(nodes[i+1])+1):
                blend(x, y, col, a)

def blob(cx, cy, rx, ry, col, a=1.0, wobble=(), rot=0.0):
    """Polar blob: radius modulated by (harmonic, amplitude, phase) terms.
    This is what makes the loaf sag lopsidedly and flour splotches irregular."""
    cr, sr = math.cos(rot), math.sin(rot)
    ext = max(rx, ry) * 1.45 + 2
    for y in range(int(cy-ext), int(cy+ext)+1):
        for x in range(int(cx-ext), int(cx+ext)+1):
            dx, dy = x-cx, y-cy
            u, v = dx*cr+dy*sr, -dx*sr+dy*cr
            ang = math.atan2(v/ry, u/rx)
            f = 1.0 + sum(amp*math.cos(h*ang+ph) for h, amp, ph in wobble)
            d = (u/(rx*f))**2 + (v/(ry*f))**2
            if d <= 1.0:
                blend(x, y, col, a * min(1.0, (1.0-d)*40 + 0.4))

def heart(cx, cy, s, col, a=1.0):
    ellipse(cx-s*0.42, cy-s*0.25, s*0.5, s*0.5, col, a)
    ellipse(cx+s*0.42, cy-s*0.25, s*0.5, s*0.5, col, a)
    polygon([(cx-s*0.88, cy-s*0.05), (cx+s*0.88, cy-s*0.05), (cx, cy+s*1.05)], col, a)

def sparkle(cx, cy, s, col, a=0.95):
    polygon([(cx, cy-s), (cx+s*0.22, cy-s*0.22), (cx+s, cy), (cx+s*0.22, cy+s*0.22),
             (cx, cy+s), (cx-s*0.22, cy+s*0.22), (cx-s, cy), (cx-s*0.22, cy-s*0.22)], col, a)

class LCG:
    def __init__(self, seed): self.s = seed
    def next(self):
        self.s = (self.s * 1103515245 + 12345) & 0x7FFFFFFF
        return self.s / 0x7FFFFFFF
    def span(self, lo, hi): return lo + self.next() * (hi - lo)

# ---------- palette ----------
CREAM=(255,243,220); PEACH=(255,214,170); WALL_B=(247,183,138)
WOOD=(176,116,72); WOOD_D=(140,86,50); WOOD_L=(205,150,98)
TEAL=(64,166,168); TEAL_D=(38,116,124); TEAL_L=(132,214,208)
SHELL=(250,246,238); SHELL_SH=(222,214,196)
FACE=(38,44,62); GLOW_EYE=(255,214,110); PINK=(255,150,140)
CRUST=(196,118,52); CRUST_D=(152,82,34); CRUST_L=(232,168,92)
SCORE=(255,232,190); FLOUR=(255,252,246); RED=(226,84,74)

def scene():
    rng = LCG(20261214)
    # --- warm kitchen wall + floor ---
    vgrad(0, 800, (255,238,205), WALL_B)
    vgrad(800, H, (196,128,84), (150,92,56))
    glow(512, 430, 560, 470, (255,250,230), 0.55)          # halo behind hero
    # floor boards
    for i in range(6):
        capsule(0, 838+i*34, W, 838+i*34, 3, WOOD_D, 0.35)
    # arched window, left, morning light
    rrect(196, 300, 232, 400, 110, (255,252,238))
    rrect(196, 300, 204, 372, 96, (178,224,232))
    glow(160, 210, 90, 90, (255,244,180), 0.9)
    ellipse(150, 205, 42, 42, (255,224,120))
    ellipse(248, 250, 52, 24, FLOUR, 0.9); ellipse(150, 330, 60, 26, FLOUR, 0.75)
    capsule(196, 122, 196, 478, 10, (255,252,238))
    capsule(98, 300, 294, 300, 10, (255,252,238))
    polygon([(300,470),(560,800),(300,800)], (255,240,190), 0.16)  # sunbeam
    # two jars on the counter, right, clear of the board
    for jx, jh, jc in [(928, 104, (244,190,120)), (862, 78, (238,160,130))]:
        rrect(jx, 800-jh/2, 56, jh, 14, jc)
        rrect(jx, 800-jh-8, 62, 18, 7, WOOD_D)
        ellipse(jx-13, 800-jh/2-8, 8, jh*0.28, FLOUR, 0.45)
    # hanging herb + bunting for warmth, kept sparse
    capsule(838, 90, 838, 150, 5, TEAL_D)
    for k in range(7):
        ang = k/7*math.tau
        ellipse(838+math.cos(ang)*30, 178+math.sin(ang)*26, 22, 13, (96,168,104), 0.95, ang)
    cols = [RED, (255,190,90), TEAL, PINK, (255,214,110)]
    pts = [(60+900*i/24, 62+44*math.sin(i/24*math.pi)) for i in range(25)]
    polyline(pts, 4, (160,110,80), 0.8)
    for i in range(9):
        bx = 130+i*96; by = 62+44*math.sin((bx-60)/900*math.pi)
        polygon([(bx-24, by), (bx+24, by), (bx, by+52)], cols[i % len(cols)], 0.92)

    # --- counter shadow + flour spill on floor ---
    glow(512, 952, 330, 62, (90,50,30), 0.5)
    blob(512, 958, 300, 40, FLOUR, 0.5, wobble=((3, .12, 1), (5, .08, 3)))
    blob(300, 930, 90, 22, FLOUR, 0.65, wobble=((4, .15, 0),))
    blob(730, 940, 110, 24, FLOUR, 0.6, wobble=((3, .14, 2),))

    # --- tipped flour bag, lower left: the scene of the crime ---
    rrect(168, 838, 150, 190, 26, (244,226,196), 1.0, 0.28)
    rrect(168, 838, 150, 190, 26, (0,0,0), 0.0)  # no-op keeps order clear
    polygon([(108,762),(228,742),(214,800),(122,818)], (232,208,172))
    ellipse(168, 830, 44, 44, (255,250,238))
    heart(168, 826, 26, RED, 0.9)
    blob(250, 918, 95, 26, FLOUR, 0.9, wobble=((3, .16, 1), (6, .07, 0)))
    blob(196, 760, 60, 20, FLOUR, 0.85, wobble=((4, .18, 2),))
    # little bowl + eggs, lower right
    arc(852, 872, 86, 52, 0.05, math.pi-0.05, 46, TEAL)
    ellipse(852, 872, 88, 20, TEAL_L)
    ellipse(818, 856, 26, 32, (255,248,232)); ellipse(884, 852, 26, 32, (250,238,214))
    ellipse(852, 846, 26, 33, (255,252,240))

    # ================= ROBOT =================
    # legs / feet (tiny, earnest)
    capsule(440, 868, 432, 924, 44, TEAL_D); capsule(584, 868, 592, 924, 44, TEAL_D)
    ellipse(424, 936, 58, 24, RED); ellipse(600, 936, 58, 24, RED)
    ellipse(408, 928, 24, 10, (255,170,150), 0.8); ellipse(584, 928, 24, 10, (255,170,150), 0.8)
    blob(452, 918, 34, 12, FLOUR, 0.8, wobble=((3, .2, 1),))   # floury shoe
    # body shell
    ellipse(512, 742, 198, 168, TEAL_D)
    ellipse(512, 734, 190, 160, TEAL)
    glow(440, 660, 120, 110, TEAL_L, 0.5)
    # apron (flour-dusted), straps + pocket + heart
    polygon([(412,640),(612,640),(648,856),(376,856)], SHELL)
    blob(512, 760, 150, 118, SHELL, 1.0, wobble=((2, .05, 0),))
    capsule(438, 648, 470, 596, 20, SHELL); capsule(586, 648, 554, 596, 20, SHELL)
    rrect(512, 642, 196, 26, 12, (255,214,170))
    rrect(512, 812, 118, 76, 16, (240,232,214))
    arc(512, 782, 59, 20, 0, math.pi, 6, SHELL_SH)
    for px in range(466, 560, 16):
        capsule(px, 792, px+8, 792, 4, (198,150,110), 0.8)
    heart(512, 722, 30, RED)
    # flour splotches all over the apron
    for (fx, fy, fr, ph) in [(440,700,42,1),(588,760,52,3),(470,830,36,5),
                             (600,668,30,2),(512,660,26,4),(420,790,28,0)]:
        blob(fx, fy, fr, fr*0.62, FLOUR, 0.88, wobble=((3, .22, ph), (5, .12, ph+2)))
    # arms raised high, hoisting the board (drawn before board, hands after)
    capsule(372, 690, 268, 520, 52, TEAL_D); capsule(652, 690, 756, 520, 52, TEAL_D)
    capsule(268, 520, 300, 356, 46, TEAL);   capsule(756, 520, 724, 356, 46, TEAL)
    ellipse(300, 470, 30, 30, TEAL_L); ellipse(724, 470, 30, 30, TEAL_L)  # elbow joints
    blob(316, 430, 30, 20, FLOUR, 0.75, wobble=((3, .25, 1),))             # floury arm
    blob(706, 448, 26, 18, FLOUR, 0.7, wobble=((4, .2, 3),))

    # neck + head
    rrect(512, 586, 84, 44, 14, TEAL_D)
    ellipse(316, 478, 34, 52, TEAL_D); ellipse(708, 478, 34, 52, TEAL_D)   # ear caps
    ellipse(316, 478, 18, 32, (255,190,90)); ellipse(708, 478, 18, 32, (255,190,90))
    ellipse(512, 478, 212, 186, SHELL_SH)
    ellipse(512, 468, 206, 180, SHELL)
    glow(420, 392, 130, 90, FLOUR, 0.65)
    # face screen
    rrect(512, 482, 330, 252, 104, FACE)
    glow(512, 470, 170, 120, (86,104,150), 0.55)
    # eyes: left round + hopeful, right squinting with pride
    glow(442, 462, 58, 58, GLOW_EYE, 0.55)
    ellipse(442, 462, 34, 42, GLOW_EYE)
    ellipse(442, 470, 17, 24, (70,46,20))
    ellipse(430, 446, 11, 14, FLOUR)
    arc(586, 478, 40, 30, math.pi*1.08, math.pi*1.92, 17, GLOW_EYE)       # proud squint
    glow(586, 462, 52, 40, GLOW_EYE, 0.4)
    # raised brows, cheeks, open proud smile with tongue
    arc(442, 408, 38, 20, math.pi*1.15, math.pi*1.85, 10, (255,240,210))
    arc(586, 420, 36, 18, math.pi*1.15, math.pi*1.85, 10, (255,240,210))
    glow(404, 536, 46, 30, PINK, 0.75); glow(622, 536, 46, 30, PINK, 0.75)
    blob(512, 552, 52, 40, (120,52,48), 1.0, wobble=((2, .06, 0),))
    ellipse(512, 574, 34, 20, (255,138,138))
    arc(512, 528, 54, 34, 0.15, math.pi-0.15, 9, (255,240,210))
    # flour dusted across the face + a handprint on the cheek
    blob(392, 410, 56, 34, FLOUR, 0.8, wobble=((3, .24, 2), (5, .12, 0)))
    blob(648, 556, 48, 30, FLOUR, 0.75, wobble=((4, .2, 4),))
    blob(512, 372, 70, 26, FLOUR, 0.7, wobble=((3, .2, 1),))
    blob(640, 512, 26, 20, FLOUR, 0.7, wobble=((3, .3, 2),))
    # antenna with a proud star, tiny tilted chef hat
    ellipse(330, 356, 66, 46, FLOUR, 1.0, -0.55)
    ellipse(292, 330, 40, 34, FLOUR, 1.0, -0.55); ellipse(370, 334, 38, 32, FLOUR, 1.0, -0.55)
    rrect(338, 386, 116, 30, 13, (242,236,224), 1.0, -0.55)

    # ================= THE LOAF (the joke) =================
    # board, tilted, loaf already sliding toward the low end
    glow(540, 356, 300, 40, (120,70,40), 0.35)
    rrect(524, 338, 520, 34, 16, WOOD, 1.0, 0.055)
    rrect(524, 330, 520, 14, 7, WOOD_L, 1.0, 0.055)
    for gx in (-200, -90, 30, 150):
        capsule(524+gx, 344+gx*0.055, 524+gx+70, 348+gx*0.055, 4, WOOD_D, 0.5)
    # hands gripping board ends
    ellipse(292, 330, 38, 34, TEAL); ellipse(780, 362, 38, 34, TEAL)
    for k in range(3):
        capsule(268+k*20, 312, 264+k*20, 344, 13, TEAL_L)
        capsule(756+k*20, 344, 752+k*20, 376, 13, TEAL_L)
    blob(292, 318, 30, 16, FLOUR, 0.8, wobble=((3, .25, 2),))
    # lopsided loaf: tall proud left, sagging droopy right, leaning over edge
    blob(548, 232, 232, 124, CRUST_D, 1.0,
         wobble=((1, .16, 2.6), (2, .07, 0.4), (3, .04, 1.2)), rot=0.06)
    blob(540, 220, 222, 116, CRUST, 1.0,
         wobble=((1, .16, 2.6), (2, .07, 0.4), (3, .04, 1.2)), rot=0.06)
    glow(452, 172, 150, 78, CRUST_L, 0.75)
    glow(560, 316, 210, 42, CRUST_D, 0.55)
    blob(742, 292, 74, 52, CRUST, 1.0, wobble=((2, .12, 1),), rot=0.5)   # droopy overhang
    glow(756, 306, 50, 30, CRUST_D, 0.6)
    # flour dusting + scoring slashes opening pale
    blob(492, 152, 128, 34, FLOUR, 0.62, wobble=((3, .18, 1), (5, .1, 3)), rot=0.05)
    blob(664, 188, 72, 26, FLOUR, 0.5, wobble=((4, .16, 2),), rot=0.12)
    for (sx, sy, sl, sa) in [(428,202,64,-0.55),(516,184,72,-0.5),(604,196,64,-0.45),(680,228,48,-0.35)]:
        capsule(sx-sl/2*math.cos(sa), sy-sl/2*math.sin(sa),
                sx+sl/2*math.cos(sa), sy+sl/2*math.sin(sa), 26, CRUST_D, 0.9)
        capsule(sx-sl/2*math.cos(sa), sy-sl/2*math.sin(sa)-4,
                sx+sl/2*math.cos(sa), sy+sl/2*math.sin(sa)-4, 17, SCORE)
    # steam curls of triumph
    for sx in (430, 545, 655):
        pts = [(sx+16*math.sin(t*2.6), 104-t*52) for t in [i/16 for i in range(17)]]
        polyline(pts, 11, FLOUR, 0.55)
    # a few crumbs escaping off the low end
    for (cx, cy, cr) in [(826,392,10),(856,430,8),(806,448,7),(884,486,6)]:
        blob(cx, cy, cr, cr*0.8, CRUST_L, 0.95, wobble=((3, .25, cx),))

    # --- floating flour motes, sparkles, hearts ---
    for _ in range(130):
        x, y = rng.span(40, 984), rng.span(60, 920)
        r = rng.span(2, 6)
        ellipse(x, y, r, r, FLOUR, rng.span(0.25, 0.8))
    for (sx, sy, ss) in [(250,180,26),(806,150,30),(880,560,24),(150,590,22),(700,84,20)]:
        sparkle(sx, sy, ss, (255,214,110))
    heart(196, 520, 24, RED, 0.9); heart(836, 640, 20, PINK, 0.9); heart(742, 96, 17, RED, 0.85)
    # soft vignette
    for y in range(H):
        for x in range(0, W, 4):
            d = math.hypot(x-512, y-500)/760
            if d > 0.72:
                a = min(0.22, (d-0.72)*0.55)
                for dx in range(4):
                    blend(x+dx, y, (120,64,40), a)

def write_png(path):
    raw = b"".join(b"\x00" + bytes(buf[y*W*3:(y+1)*W*3]) for y in range(H))
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag+data) & 0xFFFFFFFF)
    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 9))
           + chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)
    return len(png)

if __name__ == "__main__":
    scene()
    out = "/output/entry.png" if os.path.isdir("/output") else "entry.png"
    print(out, write_png(out))
