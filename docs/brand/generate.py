# Generates the NutriScan molecule-style wordmark, logos and cover (SVG).
# Usage: python docs/brand/generate.py <out_dir>   (PNG: render the SVGs in a browser)
import math, sys
OUT = sys.argv[1]
S3 = math.sqrt(3) / 2  # 0.866

# ---------- wordmark: letters on a hex grid (unit = bond length, y down, baseline 4) ----------
def hexv(cx, cy):  # pointy-top hexagon, side 1
    return [(cx, cy-1), (cx+S3, cy-.5), (cx+S3, cy+.5), (cx, cy+1), (cx-S3, cy+.5), (cx-S3, cy-.5)]

def letter(ch):
    """returns (width, segments, double-bond inner segments, dots)"""
    segs, dbl, dots = [], [], []
    def path(*pts):
        for a, b in zip(pts, pts[1:]): segs.append((a, b))
    if ch == 'N':
        w = 4/math.tan(math.radians(60))
        path((0, 4), (0, 0), (w, 4), (w, 0))
        dbl.append(((0.28, 3.6), (0.28, 0.75)))
        dots += [(0, 4), (w, 0)]
        return w, segs, dbl, dots
    if ch == 'u':
        h = hexv(S3, 3)
        path((0, 2), h[4], h[3], h[2], (2*S3, 2)); path(h[2], (2*S3, 4))
        dots += [(0, 2), (2*S3, 4)]
        return 2*S3, segs, dbl, dots
    if ch == 't':
        path((.5, .6), (.5, 3.5), (.5+S3, 4)); path((0, 2), (.5+S3, 2))
        dots += [(.5, .5), (.5+S3, 4)]
        return .5+S3, segs, dbl, dots
    if ch == 'r':
        path((0, 4), (0, 2)); path((0, 2.9), (S3, 2.4))
        dbl.append(((0.1, 2.52), (S3-.18, 2.06)))   # C=O
        dots += [(S3, 2.4), (0, 4)]
        return S3, segs, dbl, dots
    if ch == 'i':
        path((0, 2), (0, 4))
        dots += [(0, 1.05)]
        return 0, segs, dbl, dots
    if ch == 'S':
        a, b = hexv(S3, 1), hexv(S3, 3)
        path(a[1], a[0], a[5], a[4], a[3], b[1], b[2], b[3], b[4])
        dots += [a[1], b[4]]
        return 2*S3, segs, dbl, dots
    if ch == 'c':
        h = hexv(S3, 3)
        path(h[1], h[0], h[5], h[4], h[3], h[2])
        dots += [h[1], h[2]]
        return 2*S3, segs, dbl, dots
    if ch == 'a':   # benzene ring + stem
        h = hexv(S3, 3)
        path(*h, h[0]); path((2*S3, 2), (2*S3, 4.0))
        c = (S3, 3)
        for i in (0, 2, 4):   # alternating inner double bonds
            p, q = h[i], h[i+1]
            sh = lambda pt: (pt[0] + (c[0]-pt[0])*.22, pt[1] + (c[1]-pt[1])*.22)
            P, Q = sh(p), sh(q)
            m = lambda u, v, t: (u[0]+(v[0]-u[0])*t, u[1]+(v[1]-u[1])*t)
            dbl.append((m(P, Q, .15), m(P, Q, .85)))
        dots += [(2*S3, 4.0)]
        return 2*S3, segs, dbl, dots
    if ch == 'n':
        h = hexv(S3, 3)
        path((0, 4), (0, 2)); path(h[5], h[0], h[1], h[2], (2*S3, 4))
        dots += [(0, 4), (2*S3, 4)]
        return 2*S3, segs, dbl, dots
    raise KeyError(ch)

def wordmark(word, unit, x0, y0, stroke, dot, gap=1.0, accent=None):
    out, x = [], 0.0
    for ch in word:
        w, segs, dbl, dots = letter(ch)
        T = lambda p: (x0 + (x+p[0])*unit, y0 + p[1]*unit)
        for a, b in segs + dbl:
            A, B = T(a), T(b)
            out.append(f'<line x1="{A[0]:.1f}" y1="{A[1]:.1f}" x2="{B[0]:.1f}" y2="{B[1]:.1f}"/>')
        for d in dots:
            D = T(d)
            out.append(f'<circle cx="{D[0]:.1f}" cy="{D[1]:.1f}" r="{unit*.17:.1f}" class="atom"/>')
        x += w + gap
    width = (x-gap) * unit
    return out, width

def wm_width(word, gap=1.0):
    return sum(letter(c)[0] for c in word) + gap*(len(word)-1)

# ---------- molecules via a 2D turtle ----------
class Mol:
    def __init__(s, L): s.L, s.lines, s.atoms = L, [], []
    def bond(s, a, deg, order=1, inner=None):
        r = math.radians(deg); b = (a[0]+s.L*math.cos(r), a[1]-s.L*math.sin(r))
        s.lines.append((a, b))
        if order == 2:
            # second line offset toward 'inner' side (+1 left / -1 right of direction), shortened
            side = inner or 1; off = s.L*.16
            nx, ny = -math.sin(r)*side, -math.cos(r)*side
            t = .12 if inner else 0
            ax, ay = a[0]+(b[0]-a[0])*t+nx*off, a[1]+(b[1]-a[1])*t+ny*off
            bx, by = b[0]-(b[0]-a[0])*t+nx*off, b[1]-(b[1]-a[1])*t+ny*off
            s.lines.append(((ax, ay), (bx, by)))
        return b
    def atom(s, p): s.atoms.append(p)
    def svg(s):
        o = [f'<line x1="{a[0]:.1f}" y1="{a[1]:.1f}" x2="{b[0]:.1f}" y2="{b[1]:.1f}"/>' for a, b in s.lines]
        o += [f'<circle cx="{p[0]:.1f}" cy="{p[1]:.1f}" r="{s.L*.15:.1f}" class="atom"/>' for p in s.atoms]
        return o

def glucose(x, y, L):           # beta-D-glucopyranose (skeletal)
    m = Mol(L)
    ring = [(x+L*math.cos(math.radians(a)), y-L*math.sin(math.radians(a))) for a in (30, -30, -90, -150, 150, 90)]
    # ring[0]=O5, ring[1]=C1, ring[2]=C2, ring[3]=C3, ring[4]=C4, ring[5]=C5
    for i in range(6): m.lines.append((ring[i], ring[(i+1) % 6]))
    m.atom(ring[0])
    for i, ang in ((1, -30), (2, -90), (3, -150), (4, 150)):
        m.atom(m.bond(ring[i], ang))
    c6 = m.bond(ring[5], 90); m.atom(m.bond(c6, 30))
    return m

def leucine(x, y, L):
    m = Mol(L)
    p0 = (x, y); p1 = m.bond(p0, 30); m.bond(p1, 90)          # isopropyl
    p2 = m.bond(p1, -30); p3 = m.bond(p2, 30)                # CH2, C-alpha
    m.atom(m.bond(p3, 90))                                   # NH2
    p4 = m.bond(p3, -30)                                     # carboxyl C
    m.atom(m.bond(p4, -90, 2, inner=-1))                     # =O
    m.atom(m.bond(p4, 30))                                   # OH
    return m

def oleic(x, y, L):             # C18, cis double bond C9=C10
    m = Mol(L)
    c1 = (x, y)
    m.atom(m.bond(c1, 150, 2, inner=1)); m.atom(m.bond(c1, -150))   # COOH
    p, ang, sign = c1, -30, 1   # mirrored so the cis kink bends downward
    for k in range(2, 19):
        order = 2 if k == 10 else 1
        q = m.bond(p, ang, order, inner=(1 if order == 2 else None))
        p = q
        if k == 9:            # cis double bond: same turn twice -> 60 deg kink
            ang += 60*sign
        else:
            ang += 60*sign; sign = -sign
    return m

def glutamate(x, y, L):
    m = Mol(L)
    c = (x, y)
    m.atom(m.bond(c, 150, 2, inner=-1)); m.atom(m.bond(c, -150))   # gamma COOH
    p1 = m.bond(c, -30 + 60); p2 = m.bond(p1, -30); p3 = m.bond(p2, 30)
    m.atom(m.bond(p3, 90))                                         # NH2
    p4 = m.bond(p3, -30)
    m.atom(m.bond(p4, -90, 2, inner=-1)); m.atom(m.bond(p4, 30))   # alpha COOH
    return m

STYLE = lambda stroke, dot, sw: f'''<style>
  line {{ stroke:{stroke}; stroke-width:{sw}; stroke-linecap:round; }}
  .atom {{ fill:{dot}; }}
  text {{ font-family:'WenQuanYi Zen Hei','Noto Sans KR',sans-serif; fill:#a4a4a4; }}
</style>'''

def logo_svg(bg, stroke, dot, tag):
    unit = 46; word = 'NutriScan'
    W = wm_width(word)*unit + 2*90; H = 4.6*unit + 2*70
    els, _ = wordmark(word, unit, 90, 70 + .3*unit, stroke, dot)
    rect = f'<rect width="100%" height="100%" fill="{bg}"/>' if bg else ''
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{H:.0f}" viewBox="0 0 {W:.0f} {H:.0f}">{STYLE(stroke, dot, 5)}{rect}<g>{"".join(els)}</g></svg>'

def cover_svg(stroke, dot):
    W, H = 1600, 900
    unit = 34; word = 'NutriScan'
    ww = wm_width(word)*unit
    els, _ = wordmark(word, unit, (W-ww)/2, 330, stroke, dot)
    mols = []
    L = 36
    for m, label, lx, ly in (
        (glucose(230, 170, L*1.05), 'Glucose · 탄수화물', 230, 290),
        (leucine(1250, 140, L*1.1), 'Leucine · 단백질', 1355, 290),
        (oleic(110, 640, L*.8), 'Oleic acid · 지방', 560, 860),
        (glutamate(1200, 700, L*1.1), 'Glutamic acid · 감칠맛', 1320, 790),
    ):
        mols += m.svg()
        mols.append(f'<text x="{lx}" y="{ly}" font-size="22" text-anchor="middle">{label}</text>')
    sub = f'<text x="{W/2}" y="560" font-size="30" text-anchor="middle" style="fill:#8f8f8f;letter-spacing:6px">사진 한 장으로 읽는 영양 정보</text>'
    sub2 = f'<text x="{W/2}" y="600" font-size="20" text-anchor="middle" style="fill:#b0b0b0;letter-spacing:3px">AI FOOD ANALYSIS · AWS SERVERLESS</text>'
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">{STYLE(stroke, dot, 3.2)}<rect width="100%" height="100%" fill="#efefef"/><g>{"".join(mols)}</g><g style="--u:1">{"".join(els).replace("<line", "<line style=\"stroke-width:4.5\"")}</g>{sub}{sub2}</svg>'

open(f'{OUT}/logo-gray.svg', 'w').write(logo_svg('#efefef', '#8c8c8c', '#8c8c8c', 'gray'))
open(f'{OUT}/logo-green.svg', 'w').write(logo_svg(None, '#4b5a52', '#18a363', 'green'))
open(f'{OUT}/cover.svg', 'w').write(cover_svg('#9a9a9a', '#9a9a9a'))
print('ok')

# header logo: tight box, thicker strokes so it stays crisp at ~40 px tall
def header_svg():
    unit = 46; word = 'NutriScan'; pad = 14
    W = wm_width(word)*unit + 2*pad; H = 4*unit + 2*pad + unit*.2
    els, _ = wordmark(word, unit, pad, pad + unit*.1, '#4b5a52', '#18a363')
    body = ''.join(els).replace(f'r="{unit*.17:.1f}"', f'r="{unit*.26:.1f}"')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.0f} {H:.0f}" role="img" aria-label="NutriScan">'
            f'<style>line{{stroke:#4b5a52;stroke-width:11;stroke-linecap:round;stroke-linejoin:round}}.atom{{fill:#18a363}}</style>'
            f'{body}</svg>')
open(f'{OUT}/logo-header.svg', 'w').write(header_svg())
