"""Sleek widget skin for ttk: rounded buttons and fields, toggle switches, radio dots. Drawn with Pillow at run time."""
import base64, io, itertools
import tkinter as tk
from PIL import Image, ImageDraw

_n = itertools.count(1)
PALETTE = {}
_KEEP = []         # module-level: Tk drops an image the moment Python forgets it
SS = 4           # supersampling for smooth edges

def _png(img, gap=0):
    if gap:
        wide = Image.new('RGBA', (img.width + gap, img.height), (0, 0, 0, 0)); wide.paste(img, (0, 0)); img = wide
    b = io.BytesIO(); img.save(b, 'PNG'); return tk.PhotoImage(data=base64.b64encode(b.getvalue()))

def _rgba(c, a=255):
    c = c.lstrip('#'); return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4)) + (a,)

def rounded(w, h, r, fill, border=None, bw=1):
    img = Image.new('RGBA', (w * SS, h * SS), (0, 0, 0, 0)); d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, w * SS - 1, h * SS - 1), r * SS, fill=_rgba(border or fill))
    if border: d.rounded_rectangle((bw * SS, bw * SS, w * SS - 1 - bw * SS, h * SS - 1 - bw * SS), max(0, r - bw) * SS, fill=_rgba(fill))
    return _png(img.resize((w, h), Image.LANCZOS))

def switch(w, h, on, track_off, track_on, knob='#ffffff'):
    img = Image.new('RGBA', (w * SS, h * SS), (0, 0, 0, 0)); d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, w * SS - 1, h * SS - 1), h * SS // 2, fill=_rgba(track_on if on else track_off))
    m = int(h * SS * 0.16); kd = h * SS - 2 * m; x = (w * SS - m - kd) if on else m
    d.ellipse((x, m, x + kd, m + kd), fill=_rgba(knob)); return _png(img.resize((w, h), Image.LANCZOS), int(10 * PALETTE.get('K', 1.0)))

def radio(sz, on, ring, accent, fieldbg):
    img = Image.new('RGBA', (sz * SS, sz * SS), (0, 0, 0, 0)); d = ImageDraw.Draw(img)
    d.ellipse((0, 0, sz * SS - 1, sz * SS - 1), fill=_rgba(accent if on else ring))
    p = int(sz * SS * (0.12 if on else 0.10)); d.ellipse((p, p, sz * SS - 1 - p, sz * SS - 1 - p), fill=_rgba(fieldbg))
    if on: q = int(sz * SS * 0.31); d.ellipse((q, q, sz * SS - 1 - q, sz * SS - 1 - q), fill=_rgba(accent))
    return _png(img.resize((sz, sz), Image.LANCZOS), int(8 * PALETTE.get('K', 1.0)))

def apply(st, P, K):
    """P: palette dict (TEAL, TEAL_D, CARD, BG, FIELD, LINE, BTN, BTN_H, CHIP, MUTED, INK). Call after the base style is set."""
    keep = _KEEP
    r = max(6, int(8 * K)); sz = 2 * r + 2
    # flat fields: thin border, teal ring when focused (cheap to draw)
    st.configure('TEntry', padding=(int(10 * K), int(7 * K)), bordercolor=P['LINE'], lightcolor=P['LINE'], darkcolor=P['LINE'], borderwidth=1)
    st.map('TEntry', bordercolor=[('focus', P['TEAL'])], lightcolor=[('focus', P['TEAL'])], darkcolor=[('focus', P['TEAL'])])
    PALETTE.update(P); PALETTE['K'] = K
    # toggle switch for checkbuttons, dot for radiobuttons
    if True:
        w, h = int(38 * K), int(21 * K)
        off, on = switch(w, h, False, P['LINE'], P['TEAL']), switch(w, h, True, P['LINE'], P['TEAL']); keep += [off, on]
        n = next(_n); sw = f'Sleek.sw{n}'; st.element_create(sw, 'image', off, ('selected', on), sticky='w')
        d = int(19 * K); ro, rn = radio(d, False, P['MUTED'], P['TEAL'], P['FIELD']), radio(d, True, P['TEAL'], P['TEAL'], P['FIELD']); keep += [ro, rn]
        rd = f'Sleek.rd{n}'; st.element_create(rd, 'image', ro, ('selected', rn), sticky='w')
        for kind, el, base in (('Card.TCheckbutton', sw, 'Checkbutton'), ('Card.TRadiobutton', rd, 'Radiobutton')):
            st.layout(kind, [(f'{base}.padding', {'sticky': 'nswe', 'children': [(el, {'side': 'left', 'sticky': ''}), (f'{base}.focus', {'side': 'left', 'sticky': '', 'children': [(f'{base}.label', {'sticky': 'nswe'})]})]})])
            st.configure(kind, padding=(0, int(4 * K)))


import tkinter.font as tkfont
_IMG = {}

def _btn_img(w, h, color, r):
    k = (w, h, color, r)
    if k not in _IMG: _IMG[k] = rounded(w, h, r, color)
    return _IMG[k]

class Btn(tk.Canvas):
    """Rounded button drawn from an exact-size picture (fast). Mimics the bits of ttk.Button this app uses."""
    def __init__(self, parent, text='', command=None, style='TButton', **kw):
        P = PALETTE; K = P.get('K', 1.0)
        self.kind = 'accent' if 'Accent' in style else ('chip' if 'Chip' in style else 'normal')
        self.backdrop = P['BG'] if style.startswith('Bg.') else P['SIDE'] if style.startswith('Side.') else P['CARD']
        super().__init__(parent, bg=self.backdrop, highlightthickness=0, bd=0, cursor='hand2')
        self.command, self.text, self.disabled, self._hover, self._down = command, text, False, False, False
        fs = {'accent': (12, 'bold'), 'chip': (9, 'normal'), 'normal': (10, 'normal')}[self.kind]
        self.font = tkfont.Font(family='Segoe UI', size=fs[0], weight=fs[1])
        self.px, self.py = {'accent': (26, 10), 'chip': (10, 4), 'normal': (14, 7)}[self.kind]; self.px = int(self.px * K); self.py = int(self.py * K); self.r = max(6, int(9 * K))
        self._draw()
        self.bind('<Enter>', lambda e: self._set(hover=True)); self.bind('<Leave>', lambda e: self._set(hover=False, down=False))
        self.bind('<Configure>', self._resized); self.bind('<ButtonPress-1>', lambda e: self._set(down=True)); self.bind('<ButtonRelease-1>', self._release)
    def _colors(self):
        P = PALETTE
        if self.kind == 'accent': base, hov, fg = (P['TEAL'], P['TEAL_D'], '#ffffff')
        elif self.kind == 'chip': base, hov, fg = (P['CHIP'], P['BTN_H'], P['TEAL'])
        else: base, hov, fg = (P['BTN'], P['BTN_H'], P['INK'])
        if self.disabled: return (P['LINE'] if self.kind == 'accent' else base, P['MUTED'])
        return (hov if (self._hover or self._down) else base, fg)
    def _draw(self):
        bg, fg = self._colors(); nat = self.font.measure(self.text) + 2 * self.px; h = self.font.metrics('linespace') + 2 * self.py
        w = max(nat, getattr(self, '_fw', 0)); tk.Canvas.configure(self, width=nat, height=h); self.delete('all'); self._img = _btn_img(w, h, bg, self.r)
        self.create_image(0, 0, image=self._img, anchor='nw'); self.create_text(w // 2, h // 2, text=self.text, fill=fg, font=self.font)
    def _set(self, hover=None, down=None):
        if hover is not None: self._hover = hover
        if down is not None: self._down = down
        self._draw()
    def _resized(self, e):
        if e.width != getattr(self, '_fw', 0) and e.width > 1: self._fw = e.width; self._draw()
    def _release(self, e):
        was = self._down; self._set(down=False)
        if was and not self.disabled and 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height() and self.command: self.command()
    def state(self, spec=None):
        for s in (spec or []):
            if s == 'disabled': self.disabled = True
            elif s == '!disabled': self.disabled = False
        self.configure(cursor='arrow' if self.disabled else 'hand2'); self._draw()
    def configure(self, cnf=None, **kw):
        if 'text' in kw: self.text = kw.pop('text'); kw_draw = True
        else: kw_draw = False
        if 'command' in kw: self.command = kw.pop('command')
        r = super().configure(cnf, **kw) if (cnf or kw) else None
        if kw_draw: self._draw()
        return r
    config = configure
