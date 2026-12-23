"""Anki Card Maker Setup: downloads the newest version, installs it for the current user, makes shortcuts, opens it."""
import ctypes, os, subprocess, sys, tempfile, threading, time, urllib.request, zipfile, shutil
from pathlib import Path
try:
    try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception: ctypes.windll.user32.SetProcessDPIAware()
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('AnkiCardMaker.Setup')
except Exception: pass
import tkinter as tk
from tkinter import ttk

REPO = 'hydrocephcare/anki-card-maker'
URL = f'https://github.com/{REPO}/releases/latest/download/AnkiCardMaker-app.zip'
NAME = 'Anki Card Maker'
DEST = Path(os.environ['LOCALAPPDATA']) / 'Programs' / NAME
RES = Path(getattr(sys, '_MEIPASS', Path(__file__).parent))
BG, TEAL, INK = '#10282a', '#14a590', '#ffffff'

class Setup(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f'{NAME} Setup'); self.configure(bg=BG); self.resizable(False, False)
        k = max(1.0, self.winfo_fpixels('1i') / 96); self.tk.call('tk', 'scaling', k * 96 / 72)
        w, h = int(560 * k), int(360 * k); self.geometry(f'{w}x{h}+{(self.winfo_screenwidth() - w) // 2}+{(self.winfo_screenheight() - h) // 2 - 30}')
        try: self.iconbitmap(str(RES / 'logo.ico')); self._img = tk.PhotoImage(file=str(RES / 'logo_96.png'))
        except Exception: self._img = None
        try:
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
            for a, v in ((20, 1), (35, 0x002A2810), (36, 0xFFFFFF)): ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, a, ctypes.byref(ctypes.c_int(v)), 4)
        except Exception: pass
        if self._img: tk.Label(self, image=self._img, bg=BG).pack(pady=(int(26 * k), 6))
        tk.Label(self, text=NAME, bg=BG, fg=INK, font=('Segoe UI', 20, 'bold')).pack()
        tk.Label(self, text='notes in, cards out', bg=BG, fg='#7fb5b0', font=('Segoe UI', 10)).pack(pady=(0, int(18 * k)))
        st = ttk.Style(self); st.theme_use('clam'); st.configure('S.Horizontal.TProgressbar', background=TEAL, troughcolor='#1d3d40', borderwidth=0, thickness=int(9 * k))
        self.bar = ttk.Progressbar(self, style='S.Horizontal.TProgressbar', length=int(420 * k), maximum=100); self.bar.pack()
        self.msg = tk.Label(self, text='Getting ready...', bg=BG, fg='#cfe3e1', font=('Segoe UI', 11)); self.msg.pack(pady=(int(14 * k), 0))
        self.sub = tk.Label(self, text='', bg=BG, fg='#7fb5b0', font=('Segoe UI', 9), wraplength=int(480 * k)); self.sub.pack(pady=(4, 0))
        self.btn = tk.Button(self, text='Close', bg='#1d3d40', fg='white', relief='flat', font=('Segoe UI', 10), padx=18, pady=6, command=self.destroy)
        threading.Thread(target=self.work, daemon=True).start()
    def say(self, m, s=''): self.after(0, lambda: (self.msg.configure(text=m), self.sub.configure(text=s)))
    def prog(self, v): self.after(0, lambda: self.bar.configure(value=v))
    def fail(self, e):
        self.after(0, lambda: (self.msg.configure(text='Setup could not finish', fg='#ff9d9d'), self.sub.configure(text=str(e)[:220] + '\nCheck your internet connection and run Setup again.'), self.btn.pack(pady=14)))
    def work(self):
        try:
            self.say('Downloading ' + NAME + '...', 'About 140 MB. This takes a minute or two.')
            z = Path(tempfile.gettempdir()) / 'AnkiCardMaker-setup.zip'
            req = urllib.request.Request(URL, headers={'User-Agent': 'AnkiCardMakerSetup'})
            with urllib.request.urlopen(req, timeout=60) as r, open(z, 'wb') as f:
                total = int(r.headers.get('Content-Length') or 0); got = 0; t0 = time.time()
                while True:
                    b = r.read(1 << 20)
                    if not b: break
                    f.write(b); got += len(b)
                    if total: self.prog(got * 70 / total); self.say('Downloading ' + NAME + '...', f'{got / 1e6:.0f} of {total / 1e6:.0f} MB   {got / 1e6 / max(1, time.time() - t0):.1f} MB/s')
            self.say('Installing...', str(DEST)); tmp = Path(tempfile.mkdtemp(prefix='acm_setup_'))
            with zipfile.ZipFile(z) as zf:
                names = zf.namelist()
                for i, n in enumerate(names):
                    zf.extract(n, tmp)
                    if i % 40 == 0: self.prog(70 + 25 * i / len(names))
            src = next(p for p in [tmp, *tmp.iterdir()] if (p / 'AnkiCardMaker.exe').exists())
            subprocess.run(['taskkill', '/F', '/IM', 'AnkiCardMaker.exe'], capture_output=True, creationflags=0x08000000)
            DEST.mkdir(parents=True, exist_ok=True)
            for item in src.iterdir():
                if item.name in ('.env', 'settings.json'): continue
                t = DEST / item.name
                if item.is_dir():
                    if t.exists(): shutil.rmtree(t, ignore_errors=True)
                    shutil.copytree(item, t)
                else: shutil.copy2(item, t)
            self.say('Creating shortcuts...'); self.shortcuts()
            shutil.rmtree(tmp, ignore_errors=True); z.unlink(missing_ok=True); self.prog(100)
            self.say('All done. Opening ' + NAME + '...'); time.sleep(1.2)
            subprocess.Popen([str(DEST / 'AnkiCardMaker.exe')], cwd=str(DEST), creationflags=0x00000008)
            self.after(300, self.destroy)
        except Exception as e:
            self.fail(e)
    def shortcuts(self):
        exe = DEST / 'AnkiCardMaker.exe'
        (DEST / 'uninstall.ps1').write_text(
            "Get-Process AnkiCardMaker -ErrorAction SilentlyContinue | Stop-Process -Force\n"
            f"Remove-Item -Force \"$env:USERPROFILE\\Desktop\\{NAME}.lnk\" -ErrorAction SilentlyContinue\n"
            f"Remove-Item -Recurse -Force \"$env:APPDATA\\Microsoft\\Windows\\Start Menu\\Programs\\{NAME}\" -ErrorAction SilentlyContinue\n"
            "Remove-Item -Recurse -Force 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\AnkiCardMaker' -ErrorAction SilentlyContinue\n"
            f"Start-Process powershell -WindowStyle Hidden -ArgumentList '-NoProfile','-Command','Start-Sleep 2; Remove-Item -Recurse -Force \"{DEST}\"'\n", encoding='utf-8')
        ps = (f"$s=New-Object -ComObject WScript.Shell;"
              f"$d=[Environment]::GetFolderPath('Desktop');$l=$s.CreateShortcut(\"$d\\{NAME}.lnk\");$l.TargetPath='{exe}';$l.WorkingDirectory='{DEST}';$l.IconLocation='{exe},0';$l.Save();"
              f"$m=Join-Path ([Environment]::GetFolderPath('Programs')) '{NAME}';New-Item -ItemType Directory -Force $m|Out-Null;"
              f"$l=$s.CreateShortcut(\"$m\\{NAME}.lnk\");$l.TargetPath='{exe}';$l.WorkingDirectory='{DEST}';$l.IconLocation='{exe},0';$l.Save();"
              f"$k='HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\AnkiCardMaker';New-Item -Force $k|Out-Null;"
              f"Set-ItemProperty $k DisplayName '{NAME}';Set-ItemProperty $k DisplayIcon '{exe}';Set-ItemProperty $k InstallLocation '{DEST}';Set-ItemProperty $k Publisher 'Anki Card Maker';"
              f"Set-ItemProperty $k UninstallString 'powershell -NoProfile -ExecutionPolicy Bypass -File \"{DEST}\\uninstall.ps1\"'")
        subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', ps], capture_output=True, creationflags=0x08000000)

if __name__ == '__main__':
    Setup().mainloop()
