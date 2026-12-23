"""Anki Card Maker - desktop window. Double-click CardMaker.pyw / AnkiCardMaker.exe to open."""
import re, json, os, queue, sys, threading, webbrowser
try:                                                   # crisp text on scaled screens: without this Windows stretches the window like a picture
    import ctypes
    try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception: ctypes.windll.user32.SetProcessDPIAware()
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('AnkiCardMaker.App')      # taskbar shows our icon, not Python's
except Exception: pass
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
import cardmaker as cm
import batch
import sleek
from sleek import Btn
import updater
from version import APP_VERSION

SETTINGS = cm.HERE / 'settings.json'
KEYLINKS = {
    'groq': ('Groq', 'Very fast. Generous free plan. Start here.', 'https://console.groq.com/keys'),
    'gemini': ('Google Gemini', 'Free, large daily allowance.', 'https://aistudio.google.com/app/apikey'),
    'nvidia': ('NVIDIA', 'Free credits, many models.', 'https://build.nvidia.com/settings/api-keys'),
    'openrouter': ('OpenRouter', 'One key, many free models.', 'https://openrouter.ai/keys'),
    'zai': ('Z.ai (GLM)', 'Free flash model.', 'https://z.ai/manage-apikey/apikey-list'),
}
TYPES = [('Notes (PDF, PowerPoint, Word, text)', '*.pdf *.pptx *.docx *.txt *.md'), ('All files', '*.*')]
SIDETXT = '#cfe3e1'
THEMES = {
    'light': dict(TEAL='#0f6b66', TEAL_D='#0b4f4b', SIDE='#10282a', INK='#1b2b2b', MUTED='#6b7a7a', BG='#f3f6f6', CARD='#ffffff', LINE='#dfe7e7', FIELD='#ffffff',
                  BTN='#e8eeee', BTN_H='#d5e0e0', CHIP='#e6f1f0', TROUGH='#d5e3e2', LOGBG='#13222b', LOGFG='#d6e2ea', OK='#1e7a4a', BAD='#b0402f', WARN='#b8860b', TEXTBG='#f7fafa'),
    'dark':  dict(TEAL='#14a590', TEAL_D='#0f8a79', SIDE='#0b1416', INK='#e6edef', MUTED='#8ea3a8', BG='#12181b', CARD='#1b2428', LINE='#2a363b', FIELD='#12181b',
                  BTN='#27343a', BTN_H='#33444b', CHIP='#223a3d', TROUGH='#2a363b', LOGBG='#0a1013', LOGFG='#cfe0e6', OK='#5fd08f', BAD='#ff8f7f', WARN='#e6b84a', TEXTBG='#12181b'),
}
def set_theme(name):
    globals().update(THEMES.get(name, THEMES['dark'])); globals()['THEME'] = name if name in THEMES else 'dark'
set_theme('dark')
FONT = 'Segoe UI'
K = 1.0            # screen scale, set when the window opens

PRESETS = {
    'Bigger text': '.card{font-size:28px}.q{font-size:30px}.ans{font-size:28px}',
    'Compact': '.card{font-size:17px;line-height:1.3}.q{font-size:18px}',
    'Left aligned': '.card{text-align:left}',
    'Centred': '.card{text-align:center}',
    'Serif font': '.card{font-family:Georgia,serif}',
    'Orange blanks': '.cloze{color:#e08a1e}',
}
IDEAS = ['Add a memory trick (mnemonic) to every card', 'Use British spelling', 'Keep questions short, one fact each',
         'Focus on management and drug doses', 'Write questions like Kenyan MBChB exams']

HELP = """QUICK START (3 steps)
 1. AI and keys page: paste your free keys (Groq, Gemini, NVIDIA) - one per line.
 2. Anki connection page: open Anki, it should say "Anki connected".
 3. Make cards page: pick a file, press Generate cards.

MAKE CARDS PAGE, button by button
 One file          one lecture file (PDF, PowerPoint, Word, text)
 A whole folder    every file inside, done one by one, smallest first.
                   A failed file never stops the rest. Re-run and finished
                   files are skipped (resume).
 Paste text        no file: paste text, fast, no scanning needed. Use it when
                   a file is huge (15-20 MB) or scanned and reading fails.
 Estimated time    shown before you start; it learns your speed.
 Deck              Automatic puts cards in the right unit deck; or type a name.
 Extras            tags and a note for the AI, for this run only.
 Keep awake        PC will not sleep while working (leave it plugged in).
 Sync/close Anki   saves to AnkiWeb and closes Anki at the end.
 Shut down         PC shuts down 90 seconds after the end.
                   Press Cancel shutdown to stop it.
 Stop              stops after the current file.

OVERNIGHT: choose the folder, tick Keep awake and Shut down, press Generate.

KEYS AND FALLBACKS
 Many keys per provider are fine. If a key is limited or fails, the app tries
 the next key, then the next provider, then retries the file. "fast" mode
 needs no AI at all.

CUSTOMIZE PAGE: your own instructions, tags, tag rules, card kinds, style.
ANKI CONNECTION PAGE: checks and fixes the link. If Anki is closed, cards are
saved as a file and opened for you, so nothing is lost.

The AI can make mistakes (doses, numbers). Skim new cards before trusting them."""


def save_key(env_name, value, path=None):
    """Write/replace KEY=value in .env (the key never leaves this machine)."""
    path = Path(path or cm.HERE / '.env')
    lines = path.read_text(encoding='utf-8').splitlines() if path.exists() else []
    out, done = [], False
    for ln in lines:
        if ln.split('=', 1)[0].strip() == env_name:
            out.append(f'{env_name}={value}'); done = True
        else:
            out.append(ln)
    if not done:
        out.append(f'{env_name}={value}')
    path.write_text('\n'.join(out) + '\n', encoding='utf-8')


class Scroll(ttk.Frame):
    """A vertically scrollable area: put widgets in .body"""
    def __init__(self, parent):
        super().__init__(parent)
        self.cv = tk.Canvas(self, bg=BG, highlightthickness=0); sb = ttk.Scrollbar(self, orient='vertical', command=self.cv.yview)
        self.body = ttk.Frame(self.cv); self.win = self.cv.create_window((0, 0), window=self.body, anchor='nw')
        self.cv.configure(yscrollcommand=sb.set); self.cv.pack(side='left', fill='both', expand=True); sb.pack(side='right', fill='y')
        self.body.bind('<Configure>', lambda e: self.cv.configure(scrollregion=self.cv.bbox('all')))
        self.cv.bind('<Configure>', lambda e: self.cv.itemconfigure(self.win, width=e.width))
        self.cv.bind('<Enter>', lambda e: self.cv.bind_all('<MouseWheel>', lambda ev: self.cv.yview_scroll(int(-ev.delta / 120), 'units')))
        self.cv.bind('<Leave>', lambda e: self.cv.unbind_all('<MouseWheel>'))


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('Anki Card Maker')
        try:
            self._logo = tk.PhotoImage(file=str(cm.RES / 'assets' / 'logo_256.png')); self.iconphoto(True, self._logo)
            self._logo_s = tk.PhotoImage(file=str(cm.RES / 'assets' / 'logo_96.png'))
        except Exception:
            self._logo_s = None
        global K
        K = max(1.0, self.winfo_fpixels('1i') / 96); self.tk.call('tk', 'scaling', K * 96 / 72)
        w, h = min(int(1180 * K), self.winfo_screenwidth() - 80), min(int(800 * K), self.winfo_screenheight() - 110)
        self.geometry('%dx%d+%d+%d' % (w, h, (self.winfo_screenwidth() - w) // 2, max(10, (self.winfo_screenheight() - h) // 2 - 20))); self.minsize(int(860 * K), int(520 * K)); self.configure(bg=BG)
        self.q = queue.Queue(); self.busy = False
        s = json.loads(SETTINGS.read_text(encoding='utf-8')) if SETTINGS.exists() else {}
        cm.load_env(); cm.load_config(); set_theme(cm.CONFIG.get('theme', 'dark')); self.theme = tk.StringVar(value=THEME); self.configure(bg=BG)
        self.file = tk.StringVar(); self.deck_mode = tk.StringVar(value='auto'); self.new_name = tk.StringVar()
        self.provider = tk.StringVar(value=s.get('provider', 'auto (use all my keys)')); self.model = tk.StringVar(value=s.get('model', ''))
        self.src_mode = tk.StringVar(value='file'); self.folder = tk.StringVar(); self.text_title = tk.StringVar(); self.run_note = tk.StringVar()
        self.keep_awake = tk.BooleanVar(value=True); self.sync_close = tk.BooleanVar(value=False); self.shutdown = tk.BooleanVar(value=False)
        self.stop_flag = False
        self.slides = tk.BooleanVar(value=True); self.diagrams = tk.BooleanVar(value=True); self.preview = tk.BooleanVar(value=False); self.redo = tk.BooleanVar(value=False)
        C = cm.CONFIG
        self.density = tk.StringVar(value=C['density']); self.local_ai = tk.BooleanVar(value=C.get('local_ai', False))
        self.l_concept = tk.BooleanVar(value=C['concept']); self.l_cloze = tk.BooleanVar(value=C['cloze']); self.l_recall = tk.BooleanVar(value=C['recall'])
        self.tags_always = tk.StringVar(value=C['extra_tags']); self.anki_url = tk.StringVar(value=C['anki_url'])
        self.auto_start = tk.BooleanVar(value=C['auto_start_anki']); self.open_apkg = tk.BooleanVar(value=C['open_apkg'])
        self._titlebar(); self._style(); self._build(); self.after(150, self._pump)
        self._refresh_key_hint(); self._check_anki(); self._show('make' if any(cm.provider_keys(p) for p in cm.PROVIDERS if p != 'ollama') else 'ai')

    # ---------------------------------------------------------------- look
    def _titlebar(self):
        """Windows 11: title bar in the app's dark colour with white text, instead of a plain white strip."""
        try:
            import ctypes
            self.update_idletasks(); hwnd = ctypes.windll.user32.GetParent(self.winfo_id()); dwm = ctypes.windll.dwmapi
            def put(attr, val): v = ctypes.c_int(val); dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), 4)
            put(20, 1)                                   # dark mode title bar
            put(35, int(SIDE[5:7] + SIDE[3:5] + SIDE[1:3], 16))   # caption colour = sidebar colour
            put(36, 0x00FFFFFF)                          # caption text colour
        except Exception: pass

    def _style(self):
        st = ttk.Style(self); st.theme_use('clam')
        st.configure('.', background=BG, foreground=INK, font=(FONT, 10), fieldbackground=FIELD)
        self.configure(bg=BG)
        st.configure('TFrame', background=BG)
        st.configure('Card.TFrame', background=CARD)
        st.configure('Card.TLabel', background=CARD, foreground=INK, font=(FONT, 10))
        st.configure('H.TLabel', background=CARD, foreground=INK, font=(FONT, 12, 'bold'))
        st.configure('Muted.TLabel', background=CARD, foreground=MUTED, font=(FONT, 9))
        ind = int(17 * K)
        st.configure('Card.TCheckbutton', background=CARD, font=(FONT, 10), indicatorsize=ind, padding=(2, 3)); st.configure('Card.TRadiobutton', background=CARD, font=(FONT, 10), indicatorsize=ind, padding=(2, 3))
        st.configure('Card.TCheckbutton', indicatorbackground=FIELD, indicatorforeground=TEAL); st.configure('Card.TRadiobutton', indicatorbackground=FIELD, indicatorforeground=TEAL)
        st.map('Card.TCheckbutton', background=[('active', CARD)]); st.map('Card.TRadiobutton', background=[('active', CARD)])
        st.configure('Accent.TButton', background=TEAL, foreground='white', font=(FONT, 12, 'bold'), padding=(28, 11), borderwidth=0)
        st.map('Accent.TButton', background=[('active', TEAL_D), ('disabled', '#9bb')])
        st.configure('TButton', padding=(12, 6), font=(FONT, 10), background=BTN, foreground=INK, borderwidth=0)
        st.map('TButton', background=[('active', BTN_H)])
        st.configure('Chip.TButton', padding=(8, 3), font=(FONT, 9), background=CHIP, foreground=TEAL)
        st.configure('TEntry', padding=6, fieldbackground=FIELD, foreground=INK, insertcolor=INK); st.configure('TCombobox', padding=5, fieldbackground=FIELD, foreground=INK, background=BTN, arrowcolor=INK)
        st.map('TCombobox', fieldbackground=[('readonly', FIELD)], foreground=[('readonly', INK)])
        self.option_add('*TCombobox*Listbox.background', FIELD); self.option_add('*TCombobox*Listbox.foreground', INK)
        for w in ('TEntry', 'TCombobox'): st.configure(w, bordercolor=LINE, lightcolor=LINE, darkcolor=LINE)
        st.configure('TNotebook', background=BG, borderwidth=0, bordercolor=LINE, lightcolor=BG, darkcolor=BG, tabmargins=(0, 0, 0, 0)); st.configure('TNotebook.Tab', padding=(16, 8), font=(FONT, 10), background=BTN, foreground=INK, borderwidth=0, bordercolor=BG, lightcolor=BG, darkcolor=BG)
        st.map('TNotebook.Tab', background=[('selected', CARD)], foreground=[('selected', TEAL)])
        st.configure('TScrollbar', background=BTN, troughcolor=BG, bordercolor=BG, arrowcolor=INK, relief='flat')
        st.configure('Horizontal.TProgressbar', background=TEAL, troughcolor=TROUGH, borderwidth=0, thickness=int(8 * K))
        try: (None if os.environ.get('NO_SLEEK') else sleek.apply(st, THEMES[THEME], K))
        except Exception as e: print('sleek skin skipped:', e)
        st.configure('Card.TCheckbutton', background=CARD, font=(FONT, 10)); st.configure('Card.TRadiobutton', background=CARD, font=(FONT, 10))

    def _card(self, parent, title, hint=None):
        f = tk.Frame(parent, bg=CARD, highlightbackground=LINE, highlightthickness=1); f.pack(fill='x', pady=(0, 12))
        inner = ttk.Frame(f, style='Card.TFrame', padding=(18, 14)); inner.pack(fill='x')
        ttk.Label(inner, text=title, style='H.TLabel').pack(anchor='w')
        if hint: ttk.Label(inner, text=hint, style='Muted.TLabel', wraplength=int(720 * K), justify='left').pack(anchor='w', pady=(1, 8))
        return inner

    def _text(self, parent, height, value=''):
        t = tk.Text(parent, height=height, wrap='word', font=(FONT, 10), relief='flat', bg=TEXTBG, fg=INK, insertbackground=INK, highlightbackground=LINE, highlightthickness=1, padx=8, pady=6)
        t.insert('1.0', value); return t

    # ---------------------------------------------------------------- layout
    def _build(self):
        side = tk.Frame(self, bg=SIDE, width=int(220 * K)); side.pack(side='left', fill='y'); side.pack_propagate(False)
        if self._logo_s: tk.Label(side, image=self._logo_s, bg=SIDE).pack(anchor='w', padx=20, pady=(20, 0))
        tk.Label(side, text='Anki\nCard Maker', bg=SIDE, fg='white', font=(FONT, 17, 'bold'), justify='left').pack(anchor='w', padx=20, pady=(8, 2))
        tk.Label(side, text='notes in, cards out', bg=SIDE, fg='#7fb5b0', font=(FONT, 9)).pack(anchor='w', padx=20, pady=(0, 24))
        self.nav = {}
        for key, label in (('make', '  Make cards'), ('ai', '  AI and keys'), ('set', '  Settings')):
            b = tk.Label(side, text=label, bg=SIDE, fg=SIDETXT, font=(FONT, 11), anchor='w', padx=14, pady=10, cursor='hand2')
            b.pack(fill='x'); b.bind('<Button-1>', lambda e, k=key: self._show(k)); self.nav[key] = b
        self.anki_lbl = tk.Label(side, text='', bg=SIDE, fg='#9be39b', font=(FONT, 9, 'bold'), anchor='w', wraplength=int(180 * K), justify='left')
        self.anki_lbl.pack(side='bottom', anchor='w', padx=20, pady=18)
        Btn(side, text='How it works', style='Side.TButton', command=lambda: messagebox.showinfo('How it works', HELP)).pack(side='bottom', padx=18, pady=2, fill='x')
        self.main = ttk.Frame(self, padding=(26, 22)); self.main.pack(side='left', fill='both', expand=True)
        self.pages = {k: ttk.Frame(self.main) for k in self.nav}
        self._page_make(self.pages['make']); sc = Scroll(self.pages['ai']); sc.pack(fill='both', expand=True); self._page_ai(sc.body); self._page_settings(self.pages['set'])

    def _show(self, key):
        for p in self.pages.values(): p.pack_forget()
        self.pages[key].pack(fill='both', expand=True)
        for k, b in self.nav.items(): b.configure(bg=TEAL if k == key else SIDE, fg='white' if k == key else SIDETXT)

    # ---- settings (tabs)
    def _page_settings(self, p):
        ttk.Label(p, text='Settings', font=(FONT, 18, 'bold')).pack(anchor='w', pady=(0, 8))
        self.nb = ttk.Notebook(p); self.nb.pack(fill='both', expand=True)
        tabs = {}
        for key, label in (('look', 'Appearance'), ('cards', 'Cards and style'), ('anki', 'Anki'), ('upd', 'Updates')):
            sc = Scroll(self.nb); self.nb.add(sc, text=label); tabs[key] = sc.body
        self._page_look(tabs['look']); self._page_custom(tabs['cards']); self._page_anki(tabs['anki']); self._page_upd(tabs['upd'])
        self.nb.bind('<<NotebookTabChanged>>', self._tab_changed)

    def _tab_changed(self, e=None):
        t = self.nb.tab(self.nb.select(), 'text')
        if t == 'Anki': self._anki_page_refresh()
        if t == 'Updates' and not getattr(self, '_upd_checked', False): self._upd_check()

    def _page_look(self, p):
        c = self._card(p, 'Theme', 'Dark is easier on the eyes at night. The change is instant.')
        r = ttk.Frame(c, style='Card.TFrame'); r.pack(fill='x')
        for v, l in (('dark', 'Dark'), ('light', 'Light')): ttk.Radiobutton(r, text=l, variable=self.theme, value=v, style='Card.TRadiobutton', command=self._apply_theme).pack(side='left', padx=(0, 22))
        c = self._card(p, 'About')
        ttk.Label(c, text=f'Anki Card Maker {APP_VERSION}', style='Card.TLabel', font=(FONT, 11, 'bold')).pack(anchor='w')
        ttk.Label(c, text='Turns lecture notes into comprehensive Anki cards. Your keys, settings and cards stay on this computer.', style='Muted.TLabel', wraplength=int(700 * K), justify='left').pack(anchor='w', pady=(2, 8))
        Btn(c, text='Take the tour (How it works)', command=lambda: messagebox.showinfo('How it works', HELP)).pack(anchor='w')

    def _apply_theme(self):
        if self.busy: messagebox.showinfo('Theme', 'Change the theme when the cards are finished.'); self.theme.set(THEME); return
        try: self._save_custom()
        except Exception: pass
        cm.CONFIG['theme'] = self.theme.get(); cm.save_config()
        set_theme(self.theme.get()); cur = next((k for k, pg in self.pages.items() if pg.winfo_ismapped()), 'make')
        for w in self.winfo_children(): w.destroy()
        self._titlebar(); self._style(); self._build(); self._refresh_key_hint(); self._check_anki(); self._show('set')
        self.nb.select(0)

    # ---- updates
    def _page_upd(self, p):
        
        c = self._card(p, 'Anki Card Maker  ' + APP_VERSION, 'New versions come straight from the developer. Your keys, settings and cards are never touched.')
        self.upd_msg = ttk.Label(c, text='', style='Card.TLabel', wraplength=int(700 * K), justify='left', font=(FONT, 11)); self.upd_msg.pack(anchor='w', pady=(0, 8))
        self.upd_notes = ttk.Label(c, text='', style='Muted.TLabel', wraplength=int(700 * K), justify='left'); self.upd_notes.pack(anchor='w', pady=(0, 8))
        self.upd_bar = ttk.Progressbar(c, mode='determinate', maximum=100)
        r = ttk.Frame(c, style='Card.TFrame'); r.pack(fill='x', pady=(6, 0))
        Btn(r, text='Check for updates', command=lambda: self._upd_check(True)).pack(side='left')
        self.upd_go = Btn(r, text='Update now and restart', style='Accent.TButton', command=self._upd_install)
        self._upd_info = None
        self.after(2500, lambda: self._upd_check(False, quiet=True))          # quiet check a moment after start

    def _upd_check(self, manual=False, quiet=False):
        self._upd_checked = True
        if not quiet: self.upd_msg.configure(text='Checking for updates...')
        def work():
            try: info = updater.check()
            except Exception as e: info, err = None, e
            else: err = None
            self.after(0, lambda: self._upd_show(info, err, quiet))
        threading.Thread(target=work, daemon=True).start()

    def _upd_show(self, info, err, quiet):
        self._upd_info = info
        if err is not None:
            if not quiet: self.upd_msg.configure(text='Could not reach the update server. Check your internet and try again.')
            return
        if info is None:
            if not quiet: self.upd_msg.configure(text='You have the newest version (' + APP_VERSION + ').'); self.upd_notes.configure(text=''); self.upd_go.pack_forget()
            return
        self.nav['set'].configure(text='  Settings  \u25cf'); self.tab_upd_dot = True
        self.upd_msg.configure(text=f"Version {info['version']} is ready ({info['size'] / 1e6:.0f} MB). You have {APP_VERSION}.")
        self.upd_notes.configure(text=info['notes'][:600])
        if updater.can_self_update(): self.upd_go.pack(side='left', padx=10)
        else: self.upd_notes.configure(text='(Running from source: update with git pull.)  ' + info['notes'][:400])

    def _upd_install(self):
        info = self._upd_info
        if not info: return
        if self.busy and not messagebox.askyesno('Update', 'Cards are being made. Update anyway? The work in progress will stop.'): return
        self.upd_go.state(['disabled']); self.upd_bar.pack(fill='x', pady=(8, 0)); self.upd_msg.configure(text='Downloading the update...')
        def work():
            try:
                import tempfile
                z = Path(tempfile.gettempdir()) / 'AnkiCardMaker-update.zip'
                updater.download(info['url'], z, lambda g, t: self.after(0, lambda: self.upd_bar.configure(value=(g * 100 / t) if t else 0)))
                self.after(0, lambda: self.upd_msg.configure(text='Installing...'))
                src = updater.stage(z)
                self.after(0, lambda: self.upd_msg.configure(text='Restarting...'))
                try: cm.ollama_stop()
                except Exception: pass
                updater.apply_and_restart(src)
                self.after(600, self.destroy)
            except Exception as e:
                self.after(0, lambda: (self.upd_msg.configure(text='The update failed: ' + str(e)[:120] + '. Your current version still works.'), self.upd_go.state(['!disabled'])))
        threading.Thread(target=work, daemon=True).start()

    # ---- page 1
    def _page_make(self, p):
        ttk.Label(p, text='Make cards', font=(FONT, 18, 'bold')).pack(anchor='w', pady=(0, 8))
        bottom = ttk.Frame(p); bottom.pack(side='bottom', fill='x')
        sc = Scroll(p); sc.pack(fill='both', expand=True); b = sc.body
        c1 = self._card(b, '1   What should become cards?', 'One file, a whole folder (it works file by file), or text you paste yourself.')
        r = ttk.Frame(c1, style='Card.TFrame'); r.pack(fill='x', pady=(0, 6))
        for v, l in (('file', 'One file'), ('folder', 'A whole folder'), ('text', 'Paste text')):
            ttk.Radiobutton(r, text=l, variable=self.src_mode, value=v, style='Card.TRadiobutton', command=self._mode_changed).pack(side='left', padx=(0, 18))
        self.src_row = ttk.Frame(c1, style='Card.TFrame'); self.src_row.pack(fill='x'); self.src_row.columnconfigure(0, weight=1)
        self.src_entry = ttk.Entry(self.src_row, textvariable=self.file); self.src_entry.grid(row=0, column=0, sticky='ew')
        Btn(self.src_row, text='Browse...', command=self._browse).grid(row=0, column=1, padx=(8, 0))
        self.text_box = ttk.Frame(c1, style='Card.TFrame')
        tr = ttk.Frame(self.text_box, style='Card.TFrame'); tr.pack(fill='x', pady=(0, 4))
        ttk.Label(tr, text='Title', style='Card.TLabel').pack(side='left'); ttk.Entry(tr, textvariable=self.text_title, width=36).pack(side='left', padx=8)
        ttk.Label(tr, text='Use this when a file is huge or its text will not scan: copy the text from anywhere and paste it here. No scanning, so it is fast.', style='Muted.TLabel', wraplength=int(420 * K)).pack(side='left')
        self.t_paste = self._text(self.text_box, 6); self.t_paste.pack(fill='x'); self.t_paste.bind('<KeyRelease>', lambda e: self._update_estimate())
        self.est = ttk.Label(c1, text='', style='Muted.TLabel'); self.est.pack(anchor='w', pady=(6, 0))
        c2 = self._card(b, '2   Deck', 'The app files the cards in the right unit deck by itself.')
        self.auto_rb = ttk.Radiobutton(c2, text='Automatic (recommended)', variable=self.deck_mode, value='auto', style='Card.TRadiobutton'); self.auto_rb.pack(anchor='w')
        rn = ttk.Frame(c2, style='Card.TFrame'); rn.pack(fill='x', pady=(6, 0))
        ttk.Radiobutton(rn, text='New deck named:', variable=self.deck_mode, value='new', style='Card.TRadiobutton').pack(side='left')
        e = ttk.Entry(rn, textvariable=self.new_name); e.pack(side='left', fill='x', expand=True, padx=(8, 0)); e.bind('<KeyRelease>', lambda _e: self.deck_mode.set('new'))
        c3 = self._card(b, '3   Extras for this run')
        ttk.Checkbutton(c3, text='Show the original slide picture on the back (PDF)', variable=self.slides, style='Card.TCheckbutton').pack(anchor='w')
        ttk.Checkbutton(c3, text='Make diagram-labelling cards (PDF)', variable=self.diagrams, style='Card.TCheckbutton').pack(anchor='w')
        ttk.Checkbutton(c3, text='Preview only: save to a file, do not send to Anki', variable=self.preview, style='Card.TCheckbutton').pack(anchor='w')
        ttk.Checkbutton(c3, text='Make cards again even if this file was done before', variable=self.redo, style='Card.TCheckbutton').pack(anchor='w')
        ttk.Label(c3, text='Chat with the AI: tell it how you want these cards (this run only)', style='Card.TLabel').pack(anchor='w', pady=(10, 2))
        self.t_note = self._text(c3, 3); self.t_note.pack(fill='x')
        ch = ttk.Frame(c3, style='Card.TFrame'); ch.pack(fill='x', pady=(4, 0))
        for i in ('Make them harder', 'Add mnemonics', 'Focus on management', 'Add Kenyan guideline specifics', 'Short cards, one fact each'):
            Btn(ch, text=i, style='Chip.TButton', command=lambda t=i: self.t_note.insert('end', ('\n' if self.t_note.get('1.0', 'end').strip() else '') + t + '.')).pack(side='left', padx=(0, 5), pady=2)
        c4 = self._card(b, '4   While it works and when it is done', 'Start it, go to sleep. It tells you how long it will take.')
        ttk.Checkbutton(c4, text='Keep the computer awake while working (works best on power)', variable=self.keep_awake, style='Card.TCheckbutton').pack(anchor='w')
        ttk.Checkbutton(c4, text='When finished: sync and close Anki', variable=self.sync_close, style='Card.TCheckbutton').pack(anchor='w')
        ttk.Checkbutton(c4, text='When finished: shut down the computer (you get a 90 second warning and can cancel)', variable=self.shutdown, style='Card.TCheckbutton').pack(anchor='w')
        act = ttk.Frame(bottom); act.pack(fill='x', pady=(8, 6))
        self.go = Btn(act, text='Generate cards', style='Bg.Accent.TButton', command=self._start); self.go.pack(side='left')
        self.stop_btn = Btn(act, text='Stop', style='Bg.TButton', command=self._stop); self.stop_btn.pack(side='left', padx=8); self.stop_btn.state(['disabled'])
        self.cancel_btn = Btn(act, text='Cancel shutdown', style='Bg.TButton', command=lambda: (batch.cancel_shutdown(), self._say('Shutdown cancelled.')))
        self.status = ttk.Label(act, text='Ready', foreground=MUTED); self.status.pack(side='left', padx=12)
        self.bar = ttk.Progressbar(bottom, mode='indeterminate'); self.bar.pack(fill='x', pady=(0, 6))
        self.log = tk.Text(bottom, height=7, wrap='word', state='disabled', font=('Consolas', 10), bg=LOGBG, fg=LOGFG, relief='flat', padx=12, pady=10)
        self.log.pack(fill='x')
        self._mode_changed()

    def _mode_changed(self):
        m = self.src_mode.get()
        self.text_box.pack_forget(); self.src_row.pack_forget()
        if m == 'text': self.text_box.pack(fill='x', before=self.est)
        else: self.src_row.pack(fill='x', before=self.est)
        self.file.set(''); self._update_estimate()

    def _targets(self):
        """(list of files, error text)"""
        m = self.src_mode.get(); s = self.file.get().strip()
        if m == 'file':
            return ([Path(s)], '') if s and Path(s).is_file() else ([], 'Choose a notes file first.')
        if m == 'folder':
            if not s or not Path(s).is_dir(): return [], 'Choose a folder first.'
            fs = batch.list_files(s)
            return (fs, '') if fs else ([], 'No PDF, PowerPoint, Word or text files in that folder.')
        return [], ''

    def _mode_str(self):
        return 'fast' if (self._fast() or (self._auto() and not any(cm.provider_keys(p) for p in cm.PROVIDERS if p != 'ollama'))) else 'ai'

    def _update_estimate(self):
        try:
            m = self.src_mode.get(); mode = self._mode_str()
            if m == 'text':
                n = len(self.t_paste.get('1.0', 'end').strip()); self.est.configure(text=(f'{n:,} characters pasted. Estimated time: ' + batch.human(batch.estimate_seconds_text(n, mode))) if n else '')
                return
            fs, err = self._targets()
            if not fs: self.est.configure(text=err if self.file.get().strip() else ''); return
            tot = sum(batch.estimate_seconds(f, mode) for f in fs)
            big = [f.name for f in fs if batch.too_big(f)]
            msg = f'{len(fs)} file(s). Estimated time: {batch.human(tot)} ({"fast mode" if mode == "fast" else "AI mode, depends on your providers"}).'
            if big: msg += f'  {len(big)} very big file(s) will ask you for pasted text instead.'
            self.est.configure(text=msg)
        except Exception as e:
            self.est.configure(text='')

    # ---- page 2
    def _page_custom(self, p):
        
        c = self._card(p, 'Your own instructions to the AI', 'Anything you type is added to every request. Tap an idea to add it.')
        self.t_prompt = self._text(c, 3, cm.CONFIG['extra_prompt']); self.t_prompt.pack(fill='x')
        row = ttk.Frame(c, style='Card.TFrame'); row.pack(fill='x', pady=(6, 0))
        for i in IDEAS[:3]: Btn(row, text=i, style='Chip.TButton', command=lambda t=i: self._add_idea(t)).pack(side='left', padx=(0, 5), pady=2)
        row = ttk.Frame(c, style='Card.TFrame'); row.pack(fill='x')
        for i in IDEAS[3:]: Btn(row, text=i, style='Chip.TButton', command=lambda t=i: self._add_idea(t)).pack(side='left', padx=(0, 5), pady=2)
        c = self._card(p, 'Load a design or skill file', 'Use a style guide, a Claude-style skill file (.md or .txt) or a .css file. Its design rules are added to the instructions, or its CSS to the card style. Passwords and tokens inside are removed automatically.')
        r = ttk.Frame(c, style='Card.TFrame'); r.pack(fill='x')
        Btn(r, text='Load a file...', command=self._load_style).pack(side='left'); self.style_msg = ttk.Label(r, text='', style='Muted.TLabel'); self.style_msg.pack(side='left', padx=10)
        c = self._card(p, 'How many cards, and which kinds')
        r = ttk.Frame(c, style='Card.TFrame'); r.pack(fill='x')
        for v, l in (('few', 'Fewer, denser'), ('normal', 'Normal'), ('many', 'More, smaller')): ttk.Radiobutton(r, text=l, variable=self.density, value=v, style='Card.TRadiobutton').pack(side='left', padx=(0, 16))
        r = ttk.Frame(c, style='Card.TFrame'); r.pack(fill='x', pady=(6, 0))
        for var, l in ((self.l_concept, 'Worksheet cards'), (self.l_cloze, 'Fill-in-the-blank cards'), (self.l_recall, 'Type-in and two-way cards')): ttk.Checkbutton(r, text=l, variable=var, style='Card.TCheckbutton').pack(side='left', padx=(0, 16))
        ttk.Checkbutton(c, text='Auto mode may use the local AI (Ollama) as a last resort. Works offline, but is slow and weak on a normal PC.', variable=self.local_ai, style='Card.TCheckbutton').pack(anchor='w', pady=(8, 0))
        c = self._card(p, 'Tags and categories', 'Always-on tags (comma separated), then rules, one per line: "word = Tag" tags every card that mentions the word.')
        ttk.Entry(c, textvariable=self.tags_always).pack(fill='x', pady=(0, 6))
        self.t_rules = self._text(c, 2, cm.CONFIG['tag_rules']); self.t_rules.pack(fill='x')
        c = self._card(p, 'Card style (CSS)', 'Tap a preset, or write your own CSS. It is applied to the card design in Anki and in exported files.')
        row = ttk.Frame(c, style='Card.TFrame'); row.pack(fill='x', pady=(0, 6))
        for n in PRESETS: Btn(row, text=n, style='Chip.TButton', command=lambda k=n: self._add_css(k)).pack(side='left', padx=(0, 5))
        self.t_css = self._text(c, 2, cm.CONFIG['custom_css']); self.t_css.pack(fill='x')
        act = ttk.Frame(p); act.pack(fill='x', pady=4)
        Btn(act, text='Save', style='Bg.Accent.TButton', command=self._save_custom).pack(side='left')
        Btn(act, text='Reset all to default', style='Bg.TButton', command=self._reset_custom).pack(side='left', padx=10)
        self.cs_msg = ttk.Label(act, text='', foreground=TEAL); self.cs_msg.pack(side='left', padx=8)

    # ---- page 3
    def _page_ai(self, p):
        ttk.Label(p, text='AI and keys', font=(FONT, 18, 'bold')).pack(anchor='w', pady=(0, 12))
        c = self._card(p, 'Provider', '"auto" uses every key you add (any mix of Gemini, Groq, NVIDIA, OpenRouter, OpenAI) and switches when one runs out. "fast" needs no AI and no internet.')
        r = ttk.Frame(c, style='Card.TFrame'); r.pack(fill='x')
        cb = ttk.Combobox(r, textvariable=self.provider, values=['auto (use all my keys)', 'fast (no AI, instant)'] + list(cm.PROVIDERS), state='readonly', width=26); cb.pack(side='left')
        cb.bind('<<ComboboxSelected>>', lambda e: (self._refresh_key_hint(), self._save_settings()))
        ttk.Label(r, text='Model (blank = default)', style='Card.TLabel').pack(side='left', padx=(16, 6)); ttk.Entry(r, textvariable=self.model, width=30).pack(side='left')
        c = self._card(p, 'Get free keys', 'Each takes about a minute. Press Open page, sign in, create a key and copy it, then press Paste and test. More keys means faster work and fewer limits.')
        for pv, (nm, note, url) in KEYLINKS.items():
            r = ttk.Frame(c, style='Card.TFrame'); r.pack(fill='x', pady=3)
            ttk.Label(r, text=nm, style='H.TLabel', width=16).pack(side='left'); ttk.Label(r, text=note, style='Muted.TLabel', width=44).pack(side='left')
            Btn(r, text='Open page', command=lambda u=url: webbrowser.open(u)).pack(side='left', padx=(0, 6))
            Btn(r, text='Paste and test', style='Chip.TButton', command=lambda: self._paste_clip()).pack(side='left')
        c = self._card(p, 'Your keys', 'Paste as many as you like, one per line. Gemini, Groq, NVIDIA, OpenRouter and OpenAI keys are recognised by themselves. Keys stay on this computer.')
        self.t_keys = self._text(c, 4); self.t_keys.pack(fill='x')
        r = ttk.Frame(c, style='Card.TFrame'); r.pack(fill='x', pady=(8, 0))
        Btn(r, text='Add keys', style='Accent.TButton', command=self._save_key).pack(side='left')
        Btn(r, text='Test every key', command=self._test).pack(side='left', padx=8)
        Btn(r, text='Remove all keys of the chosen provider', command=self._clear_keys).pack(side='left')
        self.hint = ttk.Label(c, text='', style='Card.TLabel'); self.hint.pack(anchor='w', pady=(8, 0))
        self.ai_log = tk.Text(p, height=6, wrap='word', state='disabled', font=('Consolas', 10), bg=LOGBG, fg=LOGFG, relief='flat', padx=12, pady=10)
        self.ai_log.pack(fill='x', pady=(0, 10))

    # ---- page 4
    def _page_anki(self, p):
        
        c = self._card(p, 'Status')
        self.anki_big = ttk.Label(c, text='', style='Card.TLabel', wraplength=int(720 * K), justify='left', font=(FONT, 11)); self.anki_big.pack(anchor='w')
        r = ttk.Frame(c, style='Card.TFrame'); r.pack(fill='x', pady=(10, 0))
        Btn(r, text='Check again', style='Accent.TButton', command=self._anki_page_refresh).pack(side='left')
        Btn(r, text='Start Anki', command=self._start_anki).pack(side='left', padx=8)
        Btn(r, text='Copy add-on code 2055492159', command=self._copy_code).pack(side='left')
        c = self._card(p, 'How the link works', 'The app talks to Anki through the free AnkiConnect add-on. If Anki or the add-on is missing the app does not fail: it saves a ready .apkg file and opens it, and Anki imports it.')
        for t in ('1.  Install Anki (free) and open it once.', '2.  In Anki: Tools > Add-ons > Get Add-ons > paste 2055492159 > OK, then restart Anki.',
                  '3.  Leave Anki open while you press Generate cards. That is all.'):
            ttk.Label(c, text=t, style='Card.TLabel').pack(anchor='w')
        c = self._card(p, 'Settings')
        ttk.Checkbutton(c, text='Open Anki automatically when needed', variable=self.auto_start, style='Card.TCheckbutton', command=self._save_anki_cfg).pack(anchor='w')
        ttk.Checkbutton(c, text='If Anki is closed, save a file and open it for import', variable=self.open_apkg, style='Card.TCheckbutton', command=self._save_anki_cfg).pack(anchor='w')
        r = ttk.Frame(c, style='Card.TFrame'); r.pack(fill='x', pady=(6, 0))
        ttk.Label(r, text='AnkiConnect address', style='Card.TLabel').pack(side='left'); e = ttk.Entry(r, textvariable=self.anki_url, width=32); e.pack(side='left', padx=8)
        e.bind('<FocusOut>', lambda _e: self._save_anki_cfg())

    # ---------------------------------------------------------------- helpers
    def _say(self, msg): self.q.put(str(msg))
    def _pump(self):
        try:
            while True:
                m = self.q.get_nowait()
                for box in (self.log, self.ai_log):
                    box.configure(state='normal'); box.insert('end', m + '\n'); box.see('end'); box.configure(state='disabled')
        except queue.Empty:
            pass
        self.after(150, self._pump)
    def _auto(self): return self.provider.get().startswith('auto')
    def _fast(self): return self.provider.get().startswith('fast')
    def _env_name(self): return cm.PROVIDERS[self.provider.get()][1]
    def _add_idea(self, t):
        cur = self.t_prompt.get('1.0', 'end').strip(); self.t_prompt.delete('1.0', 'end'); self.t_prompt.insert('1.0', (cur + '\n' if cur else '') + t)
    def _add_css(self, k):
        cur = self.t_css.get('1.0', 'end').strip(); self.t_css.delete('1.0', 'end'); self.t_css.insert('1.0', (cur + '\n' if cur else '') + PRESETS[k])
    def _save_custom(self):
        cm.CONFIG.update(extra_prompt=self.t_prompt.get('1.0', 'end').strip(), extra_tags=self.tags_always.get().strip(), tag_rules=self.t_rules.get('1.0', 'end').strip(),
                         custom_css=self.t_css.get('1.0', 'end').strip(), density=self.density.get(), concept=self.l_concept.get(), cloze=self.l_cloze.get(), recall=self.l_recall.get(), local_ai=self.local_ai.get())
        cm.save_config(); self.cs_msg.configure(text='Saved. It is used the next time you press Generate.')
    def _load_style(self):
        f = filedialog.askopenfilename(title='Choose a style, skill or CSS file', filetypes=[('Style, skill or CSS', '*.md *.txt *.css'), ('All files', '*.*')])
        if not f: return
        try: raw = Path(f).read_text(encoding='utf-8', errors='replace')
        except Exception as e: return messagebox.showwarning('File', f'Could not read the file: {e}')
        if f.lower().endswith('.css'):
            cur = self.t_css.get('1.0', 'end').strip(); self.t_css.delete('1.0', 'end'); self.t_css.insert('1.0', (cur + '\n' if cur else '') + raw[:20000]); n = 0
            self.style_msg.configure(text='Added to the card style. Press Save.'); return
        raw = re.sub(r'\A---\n.*?\n---\n', '', raw, flags=re.S)                               # skill front matter
        lines, n = [], 0
        for ln in raw.splitlines():
            if re.search(r'(token|secret|password|api[_-]?key|bearer)\s*[:=]', ln, re.I) or re.search(r'eyJ[A-Za-z0-9_-]{20,}', ln): n += 1; continue
            lines.append(re.sub(r'\b[A-Za-z0-9_\-]{40,}\b', '[removed]', ln))
        body = '\n'.join(lines).strip()[:6000]
        cur = self.t_prompt.get('1.0', 'end').strip(); self.t_prompt.delete('1.0', 'end')
        self.t_prompt.insert('1.0', (cur + '\n\n' if cur else '') + f'STYLE GUIDE ({Path(f).name}) - follow this design when writing cards:\n' + body)
        self.style_msg.configure(text=f'Added to your instructions' + (f' ({n} secret line(s) removed)' if n else '') + '. Press Save.')
    def _reset_custom(self):
        if not messagebox.askyesno('Reset', 'Clear your instructions, tags and style?'): return
        for k in ('extra_prompt', 'extra_tags', 'tag_rules', 'custom_css'): cm.CONFIG[k] = ''
        cm.CONFIG.update(density='normal', concept=True, cloze=True, recall=False); cm.save_config()
        for t in (self.t_prompt, self.t_rules, self.t_css): t.delete('1.0', 'end')
        self.tags_always.set(''); self.density.set('normal'); self.l_concept.set(True); self.l_cloze.set(True); self.l_recall.set(False); self.cs_msg.configure(text='Back to defaults.')
    def _save_anki_cfg(self):
        cm.CONFIG.update(anki_url=self.anki_url.get().strip() or cm.DEFAULT_CONFIG['anki_url'], auto_start_anki=self.auto_start.get(), open_apkg=self.open_apkg.get()); cm.save_config()
    def _refresh_key_hint(self):
        if self._fast():
            self.hint.configure(text='Fast mode needs no key and no internet.', foreground=OK); return
        if self._auto():
            per = {p: len(cm.provider_keys(p)) for p in cm.PROVIDERS if p != 'ollama'}; tot = sum(per.values())
            self.hint.configure(text=(', '.join(f'{p}: {n}' for p, n in per.items() if n) + ' key(s): all are used, one after another.') if tot else 'No key yet: paste your keys above. Without keys the app uses fast mode.', foreground='#2e8b57' if tot else '#b8860b'); return
        n = len(cm.provider_keys(self.provider.get()))
        self.hint.configure(text=f'{n} {self.provider.get()} key(s) saved on this computer; they are used in turn.' if n else 'No key for this provider yet.', foreground=OK if n else WARN)
    def _check_anki(self):
        ok = cm.AnkiConnect().ready()
        self.anki_lbl.configure(text='● Anki connected' if ok else '● Anki not connected\nA file will be saved', fg='#9be39b' if ok else '#ffb4a8')
        return ok
    def _anki_page_refresh(self):
        def work():
            ok, msg = cm.AnkiConnect().diagnose()
            self.after(0, lambda: (self.anki_big.configure(text=('OK   ' if ok else 'Not connected   ') + msg, foreground=OK if ok else BAD), self._check_anki()))
        threading.Thread(target=work, daemon=True).start()
    def _start_anki(self):
        self.anki_big.configure(text='Starting Anki, please wait...', foreground=MUTED)
        threading.Thread(target=lambda: (cm.AnkiConnect().start(self._say), self.after(0, self._anki_page_refresh)), daemon=True).start()
    def _copy_code(self):
        self.clipboard_clear(); self.clipboard_append('2055492159'); messagebox.showinfo('Copied', 'Code 2055492159 copied. In Anki: Tools > Add-ons > Get Add-ons > paste it.')
    def _browse(self):
        if self.src_mode.get() == 'folder':
            p = filedialog.askdirectory(title='Choose the folder with your notes')
        else:
            p = filedialog.askopenfilename(filetypes=TYPES)
        if p:
            self.file.set(p)
            if self.src_mode.get() == 'file':
                try: self.auto_rb.configure(text='Automatic (recommended): ' + cm.auto_deck(p, cm.CONFIG['deck_root']).replace(cm.CONFIG['deck_root'] + '::', ''))
                except Exception: pass
            self._update_estimate()
    def _save_key(self):
        v = self.t_keys.get('1.0', 'end').strip()
        if not v: return messagebox.showinfo('Keys', 'Paste your key(s) in the box first. You can paste many at once.')
        added = {}
        for k in re.split(r'[,;\s]+', v):
            if not k: continue
            p = cm.detect_provider(k) or (None if (self._auto() or self._fast()) else self.provider.get())
            if not p: self._say(f'Skipped a key I could not recognise (...{k[-4:]}): choose its provider above, then add it.'); continue
            keys = cm.provider_keys(p)
            if k not in keys: keys.append(k); added[p] = added.get(p, 0) + 1
            env = cm.PROVIDERS[p][1]; save_key(env, ','.join(keys)); os.environ[env] = ','.join(keys)
        self.t_keys.delete('1.0', 'end'); self._refresh_key_hint()
        self._say('Saved on this computer: ' + (', '.join(f'{n} {p}' for p, n in added.items()) or 'nothing new'))
    def _paste_clip(self):
        try: txt = self.clipboard_get().strip()
        except Exception: txt = ''
        if not txt or len(txt) > 400: return messagebox.showinfo('Paste', 'Copy your key on the website first (select it and press Ctrl+C), then press this button.')
        if not cm.detect_provider(txt.split()[0] if txt.split() else ''): return messagebox.showinfo('Paste', 'That does not look like an API key. Copy the key itself from the website and try again.')
        self.t_keys.delete('1.0', 'end'); self.t_keys.insert('1.0', txt); self._save_key(); self._test()
    def _clear_keys(self):
        if self._auto() or self._fast(): return messagebox.showinfo('Keys', 'Choose one provider in the list first, then press this button.')
        if not messagebox.askyesno('Keys', 'Remove every saved key for this provider?'): return
        save_key(self._env_name(), ''); os.environ[self._env_name()] = ''
        for k in [k for k in os.environ if k.startswith(self._env_name() + '_')]: os.environ.pop(k)
        self._refresh_key_hint()
    def _save_settings(self):
        cm.save_config({'provider': self.provider.get(), 'model': self.model.get()})
    def _guard(self, text):
        if self.busy: return False
        self.busy = True; self.go.state(['disabled']); self.bar.start(12); self.status.configure(text=text); return True
    def _done(self):
        self.busy = False; self.go.state(['!disabled']); self.bar.stop(); self.status.configure(text='Ready'); self._check_anki()

    # ---------------------------------------------------------------- actions
    def _test(self):
        if not self._guard('Testing...'): return
        def work():
            try:
                self._say('Anki: ' + ('connected' if cm.AnkiConnect().ready() else 'NOT reachable'))
                names = [p for p in cm.PROVIDERS if p != 'ollama'] if (self._auto() or self._fast()) else [self.provider.get()]
                found = False
                for p in names:
                    for i, k in enumerate(cm.provider_keys(p), 1):
                        found = True; base, _, model = cm.PROVIDERS[p]
                        use = model if (self._auto() or self._fast()) else (self.model.get() or model)
                        try: self._say(f'{p} key {i} (...{k[-4:]}): ' + cm.make_llm(base, k, use, retries=1, log=self._say)('Reply with the single word OK.', 'ping', 10).strip()[:30])
                        except BaseException as e: self._say(f'{p} key {i} (...{k[-4:]}) does not work: {str(e)[:80]}')
                if not found: self._say('No keys yet: paste them above and press Add keys.')
            except BaseException as e: self._say(f'Problem: {e}')
            finally: self.after(0, self._done)
        threading.Thread(target=work, daemon=True).start()
    def _stop(self):
        self.stop_flag = True; self._say('Stopping after the current file...')

    def _start(self):
        mode = self.src_mode.get(); files, err = self._targets()
        if mode == 'text':
            txt = self.t_paste.get('1.0', 'end').strip()
            if len(txt) < 200: return messagebox.showwarning('Text', 'Paste at least a few paragraphs of notes first.')
            files = [batch.save_pasted_text(txt, self.text_title.get().strip() or 'Pasted notes')]
        elif err: return messagebox.showwarning('Notes', err)
        if mode != 'text':
            big = [f for f in files if batch.too_big(f)]
            if big and len(files) == 1 and self._offer_paste(big[0], 'is very big'): return
        if self.deck_mode.get() == 'new':
            nd = self.new_name.get().strip().strip(':')
            if not nd: return messagebox.showwarning('Deck', 'Type the new deck name, or choose Automatic.')
            if '::' not in nd: nd = cm.CONFIG['deck_root'] + '::' + nd
            deck_fn = lambda f: nd
        else:
            deck_fn = lambda f: cm.auto_deck(str(f), cm.CONFIG['deck_root'])
        if self.shutdown.get() and not messagebox.askyesno('Shut down?', 'The computer will shut down when everything is finished (after a 90 second warning). Continue?'): return
        if not self._guard('Working...'): return
        self.stop_flag = False; self.stop_btn.state(['!disabled']); self.cancel_btn.pack_forget()
        self._save_settings()
        keep = self.keep_awake.get(); note = self.t_note.get('1.0', 'end').strip(); old_prompt = cm.CONFIG.get('extra_prompt', '')
        if note: cm.CONFIG['extra_prompt'] = (old_prompt + '\n' + note).strip()
        fast = self._mode_str() == 'fast'
        def make_llm():
            if fast: return None
            if self._auto(): return cm.auto_llm(self._say)
            if self.provider.get() == 'ollama':
                have = cm.ollama_start(self._say)
                if have is None: raise SystemExit('The local AI (Ollama) is not installed or did not start. Pick another provider.')
                return cm.make_llm(cm.PROVIDERS['ollama'][0], 'local', self.model.get() or cm.ollama_pick(have), retries=1, wait=900, max_attempts=1, max_parallel=1, log=self._say)
            base, key, model = cm.provider_config(self.provider.get(), self.model.get() or None)
            return cm.build_llm(self.provider.get(), base, key, model, self._say)
        def work():
            if keep: batch.keep_awake(True)
            anki = cm.AnkiConnect(); finished_ok = False
            try:
                if fast: self._say('Fast mode: no AI, cards are built instantly from your notes.')
                tot = sum(batch.estimate_seconds(f, 'fast' if fast else 'ai') for f in files)
                self._say(f'{len(files)} file(s). Estimated time: {batch.human(tot)}.')
                def prog(i, n, rem): self.after(0, lambda: self.status.configure(text=f'File {min(i + 1, n)} of {n}   {batch.human(rem) if rem else ""} left'))
                res = batch.run_batch(files, None if fast else make_llm, deck_fn, anki, log=self._say, progress=prog, stop=lambda: self.stop_flag, resume=not self.redo.get(),
                                      dry_run=self.preview.get(), occlusion=self.diagrams.get() and not fast, slides=self.slides.get(), flat=True)
                if len(files) == 1 and res['needs_text'] and mode != 'text':
                    nf = res['needs_text'][0]; self.after(0, lambda: self._offer_paste(nf, 'could not be read'))
                for f in res['needs_text']: self._say(f'NEEDS TEXT: {Path(f).name}. Choose "Paste text", paste its text, and generate again.')
                for f, why in res['failed']: self._say(f'FAILED: {Path(f).name}: {why[:100]}')
                self._say('All done. In Anki press Decks to see the new cards.' if anki.ready() else f'All done. Files are in {cm.HERE / "output"}.')
                finished_ok = True
            except SystemExit as e: self._say(f'Stopped: {e}')
            except Exception as e: self._say(f'Error: {type(e).__name__}: {e}')
            finally:
                cm.CONFIG['extra_prompt'] = old_prompt
                if keep: batch.keep_awake(False)
                if self.sync_close.get() or self.shutdown.get(): batch.sync_and_close_anki(anki, self._say)
                if self.shutdown.get() and not self.stop_flag:
                    if batch.schedule_shutdown(90, self._say): self.after(0, lambda: self.cancel_btn.pack(side='left', padx=8))
                self.after(0, self._done_ui)
        threading.Thread(target=work, daemon=True).start()

    def _offer_paste(self, path, why):
        if not messagebox.askyesno('Paste the text instead?', f'{Path(path).name} {why}.\n\nOpen it yourself, copy its text and paste it here. It is much faster and needs no scanning.\n\nSwitch to Paste text now?'): return False
        self.src_mode.set('text'); self._mode_changed(); self.text_title.set(Path(path).stem); self.t_paste.focus_set(); return True

    def _done_ui(self):
        self.stop_btn.state(['disabled']); self._done()


if __name__ == '__main__':
    app = App()
    app.protocol('WM_DELETE_WINDOW', lambda: (cm.ollama_stop(), app.destroy()))
    app.mainloop()
