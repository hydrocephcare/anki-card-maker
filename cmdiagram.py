"""CardMaker diagrams (v4). All coordinates are INCHES so text always fits its box.
Transparent background; solid boxes with white text read on light AND dark Anki themes.
  tree(path, spec)   decision algorithm. spec = {'t':'text','kind':'q'|'act'|'end','c':[('yes', {...}), ('no', {...})]}
  flow(path, steps)  snake flow
  table(path, header, rows, colw)
"""
import textwrap, matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Rectangle

HDR = '#0f6b66'; TEAL = '#0f7a72'; Q = '#2f5fa8'; END = '#b8651b'; EDGE = '#e08a2e'; SLATE = '#2b3a42'; SLATE2 = '#34454f'
FS = 11; CW = 0.112; LH = 0.235            # font pt; avg bold char width (in); line height (in)

def _wrap(t, n): return textwrap.wrap(str(t), max(6, n), break_long_words=False) or ['']
def _hbox(lines): return len(lines) * LH + 0.34

def _box(ax, cx, cy, w, h, lines, fc):
    ax.add_patch(FancyBboxPatch((cx - w / 2, cy - h / 2), w, h, boxstyle='round,pad=0,rounding_size=0.1', fc=fc, ec='white', lw=1.2))
    ax.text(cx, cy, '\n'.join(lines), ha='center', va='center', color='white', fontsize=FS, fontweight='bold', linespacing=1.15)

def _line(ax, pts):
    xs, ys = zip(*pts); ax.plot(xs, ys, color=EDGE, lw=2.4, solid_capstyle='round', solid_joinstyle='round')

def _head(ax, tip, frm):
    ax.annotate('', xy=tip, xytext=frm, arrowprops=dict(arrowstyle='-|>', color=EDGE, lw=2.4, mutation_scale=18, shrinkA=0, shrinkB=0))

def _new(w, h):
    fig = plt.figure(figsize=(w, h)); ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(0, w); ax.set_ylim(0, h); ax.axis('off'); return fig, ax

def _save(fig, path):
    fig.savefig(path, transparent=True, dpi=170); plt.close(fig)

# ------------------------------------------------------------------ tree
def tree(path, spec, bw=2.7):
    wrapn = int((bw - 0.3) / CW); gap = 0.35
    def count(n):
        n['_w'] = sum(count(c) for _, c in n['c']) if n.get('c') else 1
        n['_lines'] = _wrap(n['t'], wrapn); n['_h'] = _hbox(n['_lines']); return n['_w']
    count(spec)
    levels = []
    def walk(n, d):
        if len(levels) <= d: levels.append(0)
        levels[d] = max(levels[d], n['_h'])
        for _, c in n.get('c', []): walk(c, d + 1)
    walk(spec, 0)
    vgap = 0.85; ys = []; y = 0.15
    for h in reversed(levels): ys.append(y + h / 2); y += h + vgap
    ys = list(reversed(ys))                              # centre y of each level (top = last computed)
    unit = bw + gap; W = spec['_w'] * unit; H = y - vgap + 0.15
    fig, ax = _new(W, H)
    def place(n, x0, d):
        n['_cx'] = x0 + n['_w'] * unit / 2; n['_cy'] = ys[d]
        x = x0
        for _, c in n.get('c', []): place(c, x, d + 1); x += c['_w'] * unit
    place(spec, 0, 0)
    def draw(n):
        kind = n.get('kind') or ('q' if n.get('c') else 'act')
        _box(ax, n['_cx'], n['_cy'], bw, n['_h'], n['_lines'], {'q': Q, 'act': TEAL, 'end': END}[kind])
        ktop = max((c['_cy'] + c['_h'] / 2 for _, c in n.get('c', [])), default=0)
        for lab, c in n.get('c', []):
            x1, y1 = n['_cx'], n['_cy'] - n['_h'] / 2; x2, y2 = c['_cx'], c['_cy'] + c['_h'] / 2; ym = y1 - (y1 - ktop) * 0.45
            if abs(x1 - x2) < 1e-6:
                _head(ax, (x2, y2), (x1, y1))
                if lab: ax.text(x1 + 0.1, (y1 + y2) / 2, lab, color=EDGE, fontsize=FS, fontweight='bold', va='center')
            else:
                _line(ax, [(x1, y1), (x1, ym), (x2, ym)]); _head(ax, (x2, y2), (x2, ym))
                if lab: ax.text((x1 + x2) / 2, ym + 0.08, lab, color=EDGE, fontsize=FS, fontweight='bold', ha='center', va='bottom')
            draw(c)
    draw(spec); _save(fig, path)

# ------------------------------------------------------------------ flow (snake)
def flow(path, steps, per_row=3, bw=2.9):
    wrapn = int((bw - 0.3) / CW); n = len(steps); rows = (n + per_row - 1) // per_row; gx = 0.6; vgap = 0.7
    L = [_wrap(f'{i + 1}. {s}', wrapn) for i, s in enumerate(steps)]
    rh = [max(_hbox(L[i]) for i in range(r * per_row, min(n, (r + 1) * per_row))) for r in range(rows)]
    W = per_row * bw + (per_row - 1) * gx + 0.2; H = sum(rh) + (rows - 1) * vgap + 0.2
    fig, ax = _new(W, H); pos = []; ytop = H - 0.1
    for i in range(n):
        r, k = divmod(i, per_row)
        if r % 2: k = per_row - 1 - k
        cx = 0.1 + bw / 2 + k * (bw + gx); cy = ytop - sum(rh[:r]) - r * vgap - rh[r] / 2
        _box(ax, cx, cy, bw, rh[r], L[i], HDR if i == 0 else TEAL); pos.append((cx, cy, rh[r]))
    for i in range(n - 1):
        (x1, y1, h1), (x2, y2, h2) = pos[i], pos[i + 1]
        if abs(y1 - y2) < 1e-6:
            d = 1 if x2 > x1 else -1; _head(ax, (x2 - d * bw / 2, y2), (x1 + d * bw / 2, y1))
        else: _head(ax, (x2, y2 + h2 / 2), (x1, y1 - h1 / 2))
    _save(fig, path)

# ------------------------------------------------------------------ table
def table(path, header, rows, colw=None, W=9.0):
    colw = colw or [1] * len(header); tot = sum(colw); cw = [W * c / tot for c in colw]
    wr = lambda t, w: _wrap(t, int((w - 0.25) / (CW * 0.92)))
    hl = [wr(h, cw[i]) for i, h in enumerate(header)]
    rl = [[wr(c, cw[i]) for i, c in enumerate(r)] for r in rows]
    hh = max(len(x) for x in hl) * LH + 0.3; rh = [max(len(x) for x in r) * LH + 0.3 for r in rl]
    H = hh + sum(rh); fig, ax = _new(W, H); y = H; x = 0
    for i, l in enumerate(hl):
        ax.add_patch(Rectangle((x, y - hh), cw[i], hh, fc=HDR, ec='white', lw=1.5))
        ax.text(x + 0.12, y - hh / 2, '\n'.join(l), va='center', ha='left', color='white', fontsize=FS, fontweight='bold', linespacing=1.15); x += cw[i]
    y -= hh
    for ri, (r, h) in enumerate(zip(rl, rh)):
        x = 0
        for i, l in enumerate(r):
            ax.add_patch(Rectangle((x, y - h), cw[i], h, fc=SLATE if ri % 2 == 0 else SLATE2, ec='white', lw=1.0))
            ax.text(x + 0.12, y - h / 2, '\n'.join(l), va='center', ha='left', color='white', fontsize=FS,
                    fontweight='bold' if i == 0 else 'normal', linespacing=1.15); x += cw[i]
        y -= h
    _save(fig, path)

# ------------------------------------------------------------------ safe entry point (used by the engine for AI-written specs)
import hashlib, os
def render(d, outdir):
    """d = {'kind':'table'|'flow'|'tree', ...}. Returns PNG path or '' (never raises: a bad AI spec just means no diagram)."""
    try:
        if not isinstance(d, dict): return ''
        os.makedirs(outdir, exist_ok=True)
        key = hashlib.md5(repr(d).encode()).hexdigest()[:10]; path = os.path.join(outdir, f'cm_{key}.png')
        if os.path.exists(path): return path
        k = d.get('kind')
        if k == 'table':
            hd = [str(x) for x in d['header']][:5]; rows = [[str(c) for c in r][:len(hd)] for r in d['rows']][:9]
            table(path, hd, rows, d.get('colw'))
        elif k == 'tree':
            def norm(n, depth=0):
                if depth > 4 or not isinstance(n, dict): raise ValueError('bad tree')
                out = {'t': str(n['t'])[:90]}
                if n.get('kind') in ('q', 'act', 'end'): out['kind'] = n['kind']
                if n.get('c'):
                    out['c'] = [(str(l)[:12], norm(c, depth + 1)) for l, c in n['c']][:3]
                return out
            tree(path, norm(d['spec']))
        elif k == 'flow':
            flow(path, [str(s)[:70] for s in d['steps']][:8], per_row=int(d.get('per_row', 3)))
        else:
            return ''
        return path if os.path.exists(path) else ''
    except Exception:
        return ''
