# Logo D: molecule ring + green scan point. Writes the icon SVG variants (header, favicon, Android).
import math, json
G, DK = '#18a363', '#3f4d46'
def hexpts(cx, cy, r):
    return [(cx + r*math.cos(math.radians(a)), cy + r*math.sin(math.radians(a))) for a in (-90, -30, 30, 90, 150, 210)]
def poly(p): return ' '.join(f'{x:.2f},{y:.2f}' for x, y in p)
def inner(pts, c, k=.25, t=.2):
    o = []
    for i in (0, 2, 4):
        p, q = pts[i], pts[(i+1) % 6]
        P = (p[0]+(c[0]-p[0])*k, p[1]+(c[1]-p[1])*k); Q = (q[0]+(c[0]-q[0])*k, q[1]+(c[1]-q[1])*k)
        a = (P[0]+(Q[0]-P[0])*t, P[1]+(Q[1]-P[1])*t); b = (Q[0]-(Q[0]-P[0])*t, Q[1]-(Q[1]-P[1])*t)
        o.append(f'<line x1="{a[0]:.2f}" y1="{a[1]:.2f}" x2="{b[0]:.2f}" y2="{b[1]:.2f}"/>')
    return ''.join(o)

def mark(detail=True, sw=3.0, ring=DK):
    # molecule ring + bond out to a green "scan point" atom; drawn in a 48x48 box, visually centred
    c = (19, 28); h = hexpts(*c, 13)
    body = (f'<g stroke="{ring}" stroke-width="{sw}" stroke-linecap="round" stroke-linejoin="round" fill="none">'
            f'<polygon points="{poly(h)}"/>' + (inner(h, c) if detail else '') +
            f'<line x1="{h[1][0]:.2f}" y1="{h[1][1]:.2f}" x2="37.5" y2="10.5"/></g>'
            f'<circle cx="37.5" cy="10.5" r="6.2" fill="{G}"/><circle cx="37.5" cy="10.5" r="2.3" fill="#fff"/>')
    return f'<g transform="translate(-2 1.5)">{body}</g>'

def svg(body, vb=48, w=None):
    size = f' width="{w}" height="{w}"' if w else ''
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vb} {vb}"{size}>{body}</svg>'

out = {
  # header icon (detailed)
  'logo-icon.svg': svg(mark(True, 3.0)),
  # browser tab icon: simplified, thicker
  'favicon.svg': svg(mark(False, 4.2)),
  # Android adaptive foreground: 108 canvas, keep inside the 66 safe zone
  'fg.svg': svg(f'<g transform="translate(54 54) scale(1.12) translate(-24 -24)">{mark(True, 3.0)}</g>', 108),
  # legacy square + round launcher icons (white tile)
  'legacy.svg': svg(f'<rect x="2" y="2" width="44" height="44" rx="10" fill="#fff"/><g transform="translate(24 24) scale(.78) translate(-24 -24)">{mark(True, 3.2)}</g>'),
  'legacy-round.svg': svg(f'<circle cx="24" cy="24" r="22.5" fill="#fff"/><g transform="translate(24 24) scale(.72) translate(-24 -24)">{mark(True, 3.2)}</g>'),
}
for k, v in out.items(): open(k, 'w').write(v)
print('ok')
