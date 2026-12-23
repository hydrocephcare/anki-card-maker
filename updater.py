"""Self-update: ask GitHub for the newest release, download it, swap the files, restart."""
import json, os, re, shutil, subprocess, sys, tempfile, time, urllib.request, zipfile
from pathlib import Path
from version import APP_VERSION, UPDATE_REPO

KEEP_FILES = ['.env', 'settings.json', 'batch_plan.json']            # never overwritten: keys and the user's settings
KEEP_DIRS = ['ollama', 'output', 'pasted', '.cache', 'backups']      # never overwritten: local AI pack and user data
UA = {'User-Agent': 'AnkiCardMaker-updater', 'Accept': 'application/vnd.github+json'}

def vtuple(v):
    return tuple(int(x) for x in re.findall(r'\d+', str(v))[:4]) or (0,)

def check(timeout=8):
    """Returns {'version','notes','url','size'} for a newer release, None if up to date. Raises on network problems."""
    req = urllib.request.Request(f'https://api.github.com/repos/{UPDATE_REPO}/releases/latest', headers=UA)
    r = json.loads(urllib.request.urlopen(req, timeout=timeout).read())
    ver = r.get('tag_name', '0')
    if vtuple(ver) <= vtuple(APP_VERSION): return None
    for a in r.get('assets', []):
        if re.fullmatch(r'AnkiCardMaker-app\.zip', a['name']):
            return {'version': ver.lstrip('v'), 'notes': (r.get('body') or '').strip(), 'url': a['browser_download_url'], 'size': a.get('size', 0)}
    return None

def download(url, dest, progress=None):
    req = urllib.request.Request(url, headers={'User-Agent': UA['User-Agent']})
    with urllib.request.urlopen(req, timeout=60) as r, open(dest, 'wb') as f:
        total = int(r.headers.get('Content-Length') or 0); got = 0
        while True:
            b = r.read(1 << 20)
            if not b: break
            f.write(b); got += len(b)
            if progress: progress(got, total)
    return dest

def app_dir():
    return Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).parent

def can_self_update():
    return bool(getattr(sys, 'frozen', False))

def stage(zip_path):
    """Unzip into a temp folder; return the folder that holds AnkiCardMaker.exe."""
    tmp = Path(tempfile.mkdtemp(prefix='acm_update_'))
    with zipfile.ZipFile(zip_path) as z: z.extractall(tmp)
    for p in [tmp, *tmp.iterdir()]:
        if p.is_dir() and (p / 'AnkiCardMaker.exe').exists(): return p
    raise RuntimeError('The update file does not contain AnkiCardMaker.exe')

def apply_and_restart(src_dir):
    """Hand over to a tiny script: wait for this app to close, copy the new files over it, start it again."""
    dst = app_dir(); exe = dst / 'AnkiCardMaker.exe'
    xf = ' '.join(f'"{n}"' for n in KEEP_FILES); xd = ' '.join(f'"{dst / n}"' for n in KEEP_DIRS)
    bat = Path(tempfile.gettempdir()) / 'acm_update.bat'
    bat.write_text(f'''@echo off
setlocal
set "PID={os.getpid()}"
for /l %%i in (1,1,60) do (
  tasklist /FI "PID eq %PID%" 2>nul | find "%PID%" >nul && (timeout /t 1 /nobreak >nul) || goto copy
)
:copy
robocopy "{src_dir}" "{dst}" /E /R:5 /W:1 /NFL /NDL /NJH /NJS /NP /XF {xf} /XD {xd} >nul
start "" "{exe}"
rd /s /q "{src_dir.parent if src_dir.parent.name.startswith('acm_update_') else src_dir}" >nul 2>&1
(goto) 2>nul & del "%~f0"
''', encoding='utf-8')
    subprocess.Popen(['cmd', '/c', str(bat)], creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) | getattr(subprocess, 'DETACHED_PROCESS', 0), close_fds=True)
