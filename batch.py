"""Batch + power helpers for Anki Card Maker: folders, time estimates, pasted text, keep-awake, shutdown.
No AI in here, so it is fast and easy to test."""
import json, os, re, subprocess, sys, time, math
from pathlib import Path
import cardmaker as cm

EXTS = {'.pdf', '.pptx', '.docx', '.txt', '.md'}
BIG_MB = 20            # above this we offer "paste the text instead"
STATE = cm.HERE / 'output' / 'batch_state.json'


def list_files(folder, recursive=True):
    """Supported notes in a folder, smallest first (quick wins come first)."""
    p = Path(folder)
    it = p.rglob('*') if recursive else p.glob('*')
    files = [f for f in it if f.is_file() and f.suffix.lower() in EXTS and not f.name.startswith(('~$', '.'))]
    return sorted(files, key=lambda f: f.stat().st_size)


def size_mb(path):
    return Path(path).stat().st_size / 1_048_576


def count_units(path):
    """Cheap page/slide count without reading the text."""
    ext = Path(path).suffix.lower()
    try:
        if ext == '.pdf':
            import pymupdf
            with pymupdf.open(path) as d: return d.page_count
        if ext == '.pptx':
            from pptx import Presentation
            return len(Presentation(path).slides)
    except Exception:
        pass
    return max(1, int(size_mb(path) * 8))


def estimate_seconds(path, mode='ai', sec_per_page=None, workers=6):
    """Rough time for one file. sec_per_page is learned from files already finished in this run."""
    n = count_units(path)
    if mode == 'fast': return 3 + n * 0.15
    if sec_per_page: return n * sec_per_page
    chunks = max(1, math.ceil(n / 8))
    return 15 + math.ceil(chunks * 2 / max(1, min(workers, 6))) * 25


def human(sec):
    sec = int(sec)
    if sec < 90: return f'about {max(sec, 5)} seconds'
    m = round(sec / 60)
    return f'about {m} minutes' if m < 90 else f'about {sec / 3600:.1f} hours'


def too_big(path):
    return size_mb(path) > BIG_MB


def load_state():
    try: return json.loads(STATE.read_text(encoding='utf-8'))
    except Exception: return {'done': {}}


def save_state(st):
    STATE.parent.mkdir(exist_ok=True); STATE.write_text(json.dumps(st, indent=1), encoding='utf-8')


def save_pasted_text(text, title):
    """Pasted text becomes a .txt the normal pipeline can read (no OCR needed)."""
    d = cm.HERE / 'pasted'; d.mkdir(exist_ok=True)
    name = re.sub(r'[^\w -]+', '', title).strip() or 'Pasted notes'
    p = d / f'{name}.txt'; p.write_text(text, encoding='utf-8'); return p


def run_batch(files, make_llm_fn, deck_fn, anki, log=print, progress=None, stop=lambda: False, resume=True, retries=2, **run_kw):
    """Make cards for every file, one by one. A failing file never stops the others.
    make_llm_fn() -> llm (or None for fast mode); deck_fn(path) -> deck.
    Returns {'done': [...], 'failed': [(path, why)], 'needs_text': [...], 'skipped': [...]}"""
    st = load_state() if resume else {'done': {}}
    res = {'done': [], 'failed': [], 'needs_text': [], 'skipped': []}
    todo = []
    for f in files:
        key = f'{f}|{Path(f).stat().st_size}'
        if key in st['done']: res['skipped'].append(str(f)); continue
        if too_big(f): res['needs_text'].append(str(f)); log(f'  {Path(f).name}: {size_mb(f):.0f} MB is very big. Paste its text instead (Make cards > Paste text), then run it again.'); continue
        todo.append((f, key))
    t0 = time.time(); pages_done = 0; sec_done = 0.0
    for i, (f, key) in enumerate(todo, 1):
        if stop(): log('Stopped by you.'); break
        n = count_units(f)
        per = (sec_done / pages_done) if pages_done else None
        remaining = sum(estimate_seconds(g, 'fast' if make_llm_fn is None else 'ai', per) for g, _ in todo[i - 1:])
        log(f'[{i}/{len(todo)}] {Path(f).name}   ({n} pages, {size_mb(f):.1f} MB)   time left {human(remaining)}')
        if progress: progress(i - 1, len(todo), remaining)
        ok = False; why = ''
        for attempt in range(1, retries + 2):
            try:
                t1 = time.time()
                llm = make_llm_fn() if make_llm_fn else None          # fresh provider order each try = fallback to the next key/provider
                cm.run(str(f), deck_fn(f), llm, 'batch', anki, log=log, **run_kw)
                sec_done += time.time() - t1; pages_done += n; ok = True; break
            except SystemExit as e:
                why = str(e)
                if 'Close the affected editor' in why or 'No API key' in why: break
            except Exception as e:
                why = f'{type(e).__name__}: {e}'
            log(f'  attempt {attempt} failed: {why[:120]}' + ('  (trying again)' if attempt <= retries else ''))
            time.sleep(3 * attempt)
        if ok:
            st['done'][key] = time.strftime('%Y-%m-%d %H:%M'); save_state(st); res['done'].append(str(f))
        else:
            res['failed'].append((str(f), why))
            if os.path.splitext(str(f))[1].lower() == '.pdf': res['needs_text'].append(str(f))
    if progress: progress(len(todo), len(todo), 0)
    log(f'Finished in {human(time.time() - t0)}: {len(res["done"])} done, {len(res["failed"])} failed, {len(res["skipped"])} skipped because you already made them (tick Make cards again to redo), {len(res["needs_text"])} need pasted text.')
    return res


# ---------------------------------------------------------------- power
_ES_CONTINUOUS, _ES_SYSTEM, _ES_DISPLAY = 0x80000000, 0x00000001, 0x00000002

def keep_awake(on=True):
    """Stop Windows sleeping while we work (the screen may still turn off). Call from the working thread."""
    if sys.platform != 'win32': return
    try:
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(_ES_CONTINUOUS | (_ES_SYSTEM if on else 0))
    except Exception:
        pass


def sync_and_close_anki(anki, log=print):
    """Save everything: sync (if the student is signed in), then ask Anki to close cleanly."""
    try:
        if anki and anki.ready():
            try: anki.call('sync'); log('Anki synced.')
            except Exception as e: log(f'(sync skipped: {str(e)[:60]})')
            try: anki.call('guiExitAnki'); log('Anki closed.'); time.sleep(3)
            except Exception: pass
    except Exception:
        pass


def schedule_shutdown(seconds=90, log=print):
    """Windows shutdown with a countdown; cancel with cancel_shutdown() or `shutdown /a`."""
    if sys.platform != 'win32': log('Shutdown is only available on Windows.'); return False
    subprocess.run(['shutdown', '/s', '/t', str(seconds), '/c', 'Anki Card Maker finished. Shutting down. Cancel with: shutdown /a'], capture_output=True)
    log(f'Computer will shut down in {seconds} seconds. Press "Cancel shutdown" to stop it.'); return True


def cancel_shutdown():
    if sys.platform == 'win32': subprocess.run(['shutdown', '/a'], capture_output=True)


def estimate_seconds_text(chars, mode='ai'):
    """Pasted text needs no scanning: only the AI time."""
    if mode == 'fast': return 2
    chunks = max(1, math.ceil(chars / 6000))
    return 10 + math.ceil(chunks * 2 / 6) * 25
