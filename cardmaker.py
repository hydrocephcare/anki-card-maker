#!/usr/bin/env python
"""cardmaker - turn lecture notes into topic-sorted Anki cards with any
OpenAI-compatible AI API (NVIDIA, OpenAI, Groq, Gemini, OpenRouter...).

Reads .pdf .pptx .docx .txt .md  ->  outline (topics)  ->  cards per topic
(exam-style questions with explanation + summary table, and fill-in-the-blank
vignettes)  ->  pushes into the running Anki via AnkiConnect, or writes an
.apkg file.  API keys are read from the environment or a local .env file and
are never printed or stored in the cache.
"""
import html as html_mod, argparse, hashlib, json, os, re, shutil, subprocess, sys, threading, time, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
RES = Path(getattr(sys, '_MEIPASS', HERE))          # bundled read-only files (OCR script)
CACHE = HERE / '.cache'

# ------------------------------------------------------------------ user configuration (settings.json)
OUTLINE_MIN_UNITS = 40          # smaller files skip the AI topic-splitting call (faster)
DEFAULT_CONFIG = {'extra_prompt': '', 'extra_tags': '', 'tag_rules': '', 'custom_css': '', 'concept': True, 'cloze': True, 'recall': False,
                  'density': 'normal', 'turbo': True, 'local_ai': False, 'theme': 'dark', 'anki_url': 'http://127.0.0.1:8765', 'auto_start_anki': True, 'open_apkg': True, 'deck_root': 'Year 4::Semester 1'}
CONFIG = dict(DEFAULT_CONFIG)

def load_config():
    p = HERE / 'settings.json'
    try:
        CONFIG.update({k: v for k, v in json.loads(p.read_text(encoding='utf-8')).items() if k in DEFAULT_CONFIG})
    except Exception:
        pass
    return CONFIG

def save_config(extra=None):
    p = HERE / 'settings.json'
    try: cur = json.loads(p.read_text(encoding='utf-8'))
    except Exception: cur = {}
    cur.update(CONFIG); cur.update(extra or {})
    p.write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding='utf-8')

def extra_instructions():
    t = (CONFIG.get('extra_prompt') or '').strip()
    return f'\n\nEXTRA INSTRUCTIONS FROM THE STUDENT (follow these as long as the facts still come only from the notes):\n{t}' if t else ''

def extra_tags_for(text=''):
    """Tags the student asked for: always-on tags plus 'keyword = tag' rules matched against the card text."""
    tags = [re.sub(r'\s+', '_', t.strip()) for t in re.split(r'[,;\n]+', CONFIG.get('extra_tags') or '') if t.strip()]
    low = text.lower()
    for line in (CONFIG.get('tag_rules') or '').splitlines():
        if '=' in line:
            kw, tag = line.split('=', 1)
            if kw.strip() and tag.strip() and kw.strip().lower() in low:
                tags.append(re.sub(r'\s+', '_', tag.strip()))
    return tags

load_config()

def style_css(base):
    return base + ('\n/*custom*/' + CONFIG['custom_css'] if (CONFIG.get('custom_css') or '').strip() else '')

PROVIDERS = {
    'nvidia':     ('https://integrate.api.nvidia.com/v1', 'NVIDIA_API_KEY',     'qwen/qwen4-35b-a3b'),
    'openai':     ('https://api.openai.com/v1',           'OPENAI_API_KEY',     'gpt-4o-mini'),
    'groq':       ('https://api.groq.com/openai/v1',      'GROQ_API_KEY',       'openai/gpt-oss-120b'),
    'gemini':     ('https://generativelanguage.googleapis.com/v1beta/openai', 'GEMINI_API_KEY', 'gemini-flash-latest'),
    'openrouter': ('https://openrouter.ai/api/v1',        'OPENROUTER_API_KEY', 'meta-llama/llama-3.3-70b-instruct'),
    'zai':        ('https://api.z.ai/api/paas/v4',        'ZAI_API_KEY',        'glm-4.5-flash'),
    'ollama':     ('http://127.0.0.1:11434/v1',           'OLLAMA_API_KEY',     'huihui_ai/llama3.2-abliterate:1b'),   # local, no key
}

CSS = """
.card{font-family:Arial,'Segoe UI',sans-serif;font-size:18px;text-align:left;max-width:820px;margin:auto;line-height:1.4}
.q{font-size:19px;font-weight:600}
td.blank{cursor:pointer;color:#e08a1e;font-weight:800;text-align:center;background:rgba(224,138,30,.12)}
td.filled{color:#1e9a8a;font-weight:700;background:rgba(30,154,138,.14)}
.lbl{font-size:12px;letter-spacing:1.2px;text-transform:uppercase;color:#1e9a8a;font-weight:800;margin:14px 0 4px}
.ans{border-left:6px solid #1e9a8a;background:rgba(30,154,138,.16);padding:10px 14px;margin:8px 0;border-radius:6px;font-size:19px;font-weight:600}
.ans ul,.pts ul{margin:6px 0 2px;padding-left:20px;font-weight:400;font-size:17px}
.pts li,.ans li{margin:5px 0}
.pts li::marker,.ans li::marker{color:#1e9a8a;font-weight:700}
.flow{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin:4px 0}
.flow .step{background:rgba(30,154,138,.18);border:1px solid #1e9a8a;border-radius:10px;padding:5px 11px;font-size:16px}
.flow .arr{color:#1e9a8a;font-weight:800;font-size:20px}
.tip{border-left:6px solid #e0a030;background:rgba(224,160,48,.16);padding:8px 14px;margin-top:12px;border-radius:6px;font-size:16px}
.cloze{font-weight:800;color:#1e9a8a}
.ws{border-left:3px solid #4a90d9;background:rgba(255,255,255,.04);border-radius:6px;padding:8px 14px;margin-top:14px;text-align:left}.wshead{font-size:11px;letter-spacing:.1em;text-transform:uppercase;color:#8ab4f8;margin-bottom:4px}.wsl{margin:0;padding:0;list-style:none;counter-reset:n;font-size:15px;font-weight:400}.wsl li{margin:8px 0;padding-left:26px;position:relative;counter-increment:n}.wsl li:before{content:counter(n);position:absolute;left:0;top:1px;width:18px;height:18px;border-radius:50%;background:#4a90d9;color:#fff;font-size:11px;text-align:center;line-height:18px}.wsl b{color:#e8eaed}
.stp{margin:5px 0;padding:6px 10px 6px 38px;position:relative;background:rgba(255,255,255,.05);border:1px solid rgba(255,255,255,.1);border-radius:6px;font-size:14.5px}.stp b{position:absolute;left:10px;top:6px;color:#8ab4f8}.stp{cursor:pointer}.stp.on{border-color:#3b82f6!important;background:#1e3a5f!important}.stpo{cursor:pointer;margin-top:6px}.stpo span{color:#60a5fa;font-weight:600}.stpans{margin-top:8px;font-size:14px;color:#9aa0a6;letter-spacing:.04em}.src{margin:12px 0;padding:6px 12px;border-left:4px solid #8e7cc3;background:rgba(142,124,195,.12);border-radius:6px}.src summary{cursor:pointer;font-size:12px;letter-spacing:1.2px;text-transform:uppercase;color:#a99be0;font-weight:800}.cloze{font-weight:700;color:#5aa9ff}
.hint{font-size:12px;color:#888;margin-top:10px}
table{border-collapse:collapse;width:100%;font-size:15px;margin-top:4px;border-radius:6px;overflow:hidden}
th{background:#0f6b66;color:#fff;padding:6px 8px;text-align:left}
td{border:1px solid rgba(128,128,128,.35);padding:5px 8px;vertical-align:top}
tr:nth-child(even) td{background:rgba(30,154,138,.07)}
div.srctext{text-align:left;font-size:15px;white-space:pre-wrap;line-height:1.45;margin-top:8px;border-left:3px solid #1e9a8a;padding:2px 0 2px 10px}
details.slide{margin-top:14px;border-top:1px dashed rgba(128,128,128,.5);padding-top:6px}
details.slide summary{cursor:pointer;color:#1e9a8a;font-weight:800;font-size:12px;letter-spacing:1.2px;text-transform:uppercase}
img{max-width:100%;height:auto;border-radius:6px;margin-top:6px}
.src{display:none}
.calc{border-left:6px solid #5b7fd6;background:rgba(91,127,214,.15);padding:8px 14px;margin:8px 0;border-radius:6px;font-size:16px}
.beyond{border-left:6px solid #d9822b;background:rgba(217,130,43,.14);padding:8px 14px;margin:12px 0;border-radius:6px;font-size:16px}
.beyond b:first-child{letter-spacing:1px;font-size:12px;text-transform:uppercase;color:#d9822b}
.pts b{color:#1e9a8a}
/*hybrid*/.card{font-size:21px;line-height:1.45}.q{font-size:23px}.ans{font-size:22px}.ans ul,.pts ul{font-size:19px}.wsl{font-size:19px}.tip{font-size:19px}.stp{font-size:18px;padding:9px 12px 9px 40px}td.blank{font-size:20px;padding:9px 10px}td,th{font-size:17px}.lbl{font-size:13px}.cloze{font-size:1.08em}.hint{font-size:14px}
"""
CONCEPT_MODEL = 'CardMaker Concept'

CLOZE_CSS = CSS + """
/*win*/.card{font-size:26px;line-height:1.5;text-align:center;padding:18px 14px}.cloze{font-size:1.05em;color:#5b8cff}.hint{font-size:14px}.lbl{text-align:center;font-size:13px}.pts,.pts ul{font-size:20px;text-align:left;display:inline-block;max-width:92%}.pts li{margin:4px 0}.chips{margin-top:16px}.chip{display:inline-block;font-size:12px;background:rgba(128,128,128,.22);border:1px solid rgba(128,128,128,.4);color:#9aa;padding:5px 9px;border-radius:4px;margin:3px}details.slide summary.chip{cursor:pointer;list-style:none;color:#1e9a8a;border-color:#1e9a8a;font-weight:700}.beyond{text-align:left;font-size:18px}.calc{text-align:left}table{text-align:left}
"""
CLOZE_MODEL = 'CardMaker Cloze'
EXTRA_FIELDS = ['Rx', 'Tests', 'Calc', 'Beyond', 'Image', 'Reverse', 'RevAns']      # v4: treatment, diagnosis, worked example, beyond-the-slides box, diagram
MANUAL_FIELDS = ['Lecture Notes', 'Missed Questions', 'First Aid', 'Boards and Beyond', 'Additional Resources']   # type extra material by hand; empty ones stay hidden
CONCEPT_FIELDS = ['Question', 'Answer', 'Explanation', 'Table', 'Flow', 'Tip', 'Source', 'Slide'] + EXTRA_FIELDS + MANUAL_FIELDS
CLOZE_FIELDS = ['Text', 'Extra', 'Source', 'Slide'] + EXTRA_FIELDS + MANUAL_FIELDS
DESIGN = '<!--cm9-->'
MANUAL_HTML = ''.join('{{#%s}}<details class="src" open><summary>%s</summary><div class="pts">{{%s}}</div></details>{{/%s}}' % (f, f, f, f) for f in MANUAL_FIELDS)      # marker: templates carrying it are the current design
WK_JS = ('<script>(function(){document.querySelectorAll("td.blank").forEach(function(c){c.addEventListener("click",function(){'
         'if(c.classList.contains("filled")){c.textContent="?";c.className="blank"}else{c.textContent=c.getAttribute("data-a");c.className="filled"}})})})();</script>')
WK_REVEAL = ('<script>(function(){function go(){var b=document.querySelectorAll("td.blank");b.forEach(function(c){c.textContent=c.getAttribute("data-a");c.className="filled"});'
             'if(document.querySelector("table.wk")){document.querySelectorAll(".tbl-summary").forEach(function(e){e.style.display="none"})}}go();setTimeout(go,400);})();</script>')
CONCEPT_FRONT = '<div class="q">{{Question}}</div>'
CONCEPT_BACK = ('<!--cm5-->' + DESIGN + '{{FrontSide}}<hr id=answer><div class="ans">{{Answer}}</div>{{#Tip}}<div class="tip"><b>Pearl:</b> {{Tip}}</div>{{/Tip}}'
                '{{#Flow}}<div class="lbl">Flow</div><div class="flow">{{Flow}}</div>{{/Flow}}'
                '{{#Explanation}}<div class="lbl">Key points</div><div class="pts">{{Explanation}}</div>{{/Explanation}}'
                '{{#Rx}}<div class="lbl">Treatment and prescription</div><div class="pts">{{Rx}}</div>{{/Rx}}'
                '{{#Tests}}<div class="lbl">Diagnosis: best test to confirm and to exclude</div><div class="pts">{{Tests}}</div>{{/Tests}}'
                '{{#Table}}<div class="tbl-summary"><div class="lbl">Summary table</div>{{Table}}</div>{{/Table}}'
                '{{#Calc}}<div class="lbl">Worked example</div><div class="calc">{{Calc}}</div>{{/Calc}}'
                '{{#Image}}<div class="lbl">Diagram</div>{{Image}}{{/Image}}'
                '{{#Beyond}}<div class="beyond">{{Beyond}}</div>{{/Beyond}}'
                + MANUAL_HTML + '{{#Slide}}<div class="chips"><details class="slide"><summary class="chip">{{Source}} &middot; tap to open the original slide</summary>{{Slide}}</details></div>{{/Slide}}'
                '{{^Slide}}{{#Source}}<div class="chips"><span class="chip">{{Source}}</span></div>{{/Source}}{{/Slide}}' + WK_REVEAL)
REV_FRONT = '{{#Reverse}}<div class="lbl">Reverse card: name it</div><div class="q">{{Reverse}}</div>{{/Reverse}}'
REV_BACK = ('{{FrontSide}}<hr id=answer><div class="ans">{{RevAns}}</div>{{#Tip}}<div class="tip"><b>Pearl:</b> {{Tip}}</div>{{/Tip}}'
            + WK_REVEAL)
CLOZE_FRONT = ('{{cloze:Text}}<div class="hint">Tap a blank to peek, or press Show Answer</div>'
               '<script>document.querySelectorAll(".cloze").forEach(function(e){var a=e.getAttribute("data-cloze");'
               'if(!a)return;var h=e.textContent;e.style.cursor="pointer";e.addEventListener("click",function(){'
               'if(e.dataset.open){e.textContent=h;delete e.dataset.open}else{e.textContent=a;e.dataset.open=1}})});</script>')
CLOZE_BACK = ('<!--cm5-->' + DESIGN + '{{cloze:Text}}{{#Extra}}<div class="lbl">Notes</div><div class="pts">{{Extra}}</div>{{/Extra}}'
              '{{#Rx}}<div class="lbl">Treatment and prescription</div><div class="pts">{{Rx}}</div>{{/Rx}}'
              '{{#Tests}}<div class="lbl">Diagnosis: best test to confirm and to exclude</div><div class="pts">{{Tests}}</div>{{/Tests}}'
              '{{#Calc}}<div class="lbl">Worked example</div><div class="calc">{{Calc}}</div>{{/Calc}}'
              '{{#Image}}<div class="lbl">Diagram</div>{{Image}}{{/Image}}'
              '{{#Beyond}}<div class="beyond">{{Beyond}}</div>{{/Beyond}}'
              + MANUAL_HTML + '{{#Slide}}<div class="chips"><details class="slide"><summary class="chip">{{Source}} &middot; tap to open the original slide</summary>{{Slide}}</details></div>{{/Slide}}'
              '{{^Slide}}{{#Source}}<div class="chips"><span class="chip">{{Source}}</span></div>{{/Source}}{{/Slide}}')

# ------------------------------------------------------------------ config
def load_env(path=None):
    """Read KEY=VALUE lines from .env (does not override real environment)."""
    path = Path(path or HERE / '.env')
    if path.exists():
        for line in path.read_text(encoding='utf-8').splitlines():
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

def provider_config(name, model=None):
    if name not in PROVIDERS:
        raise SystemExit(f'Unknown provider {name!r}. Choose from: {", ".join(PROVIDERS)}')
    base, env, default_model = PROVIDERS[name]
    keys = provider_keys(name)
    if not keys:
        raise SystemExit(f'No API key found. Put {env}=... in {HERE / ".env"} (see .env.example).')
    return base, (keys if len(keys) > 1 else keys[0]), model or os.environ.get('CARDMAKER_MODEL') or default_model

# ------------------------------------------------------------------ local AI (Ollama): offline, no key, no quota
_OLLAMA = {'proc': None}

def ollama_exe():
    """The bundled copy (folder `ollama` next to the app) first, then a normal Ollama install."""
    for p in (HERE / 'ollama' / 'ollama.exe', Path(os.environ.get('LOCALAPPDATA', '')) / 'Programs' / 'Ollama' / 'ollama.exe'):
        if p.exists(): return p
    w = shutil.which('ollama')
    return Path(w) if w else None

def ollama_models():
    """Model names the local server has, or None if it is not running."""
    try:
        return [m['name'] for m in json.loads(urllib.request.urlopen('http://127.0.0.1:11434/api/tags', timeout=2).read()).get('models', [])]
    except Exception:
        return None

def ollama_start(log=print, wait=40):
    """Start the local AI server if needed (hidden window). Returns the model list or None."""
    have = ollama_models()
    if have is not None: return have
    exe = ollama_exe()
    if not exe: return None
    env = dict(os.environ, OLLAMA_CONTEXT_LENGTH='8192', OLLAMA_KEEP_ALIVE='30m')
    mdir = HERE / 'ollama' / 'models'
    if mdir.exists(): env['OLLAMA_MODELS'] = str(mdir)
    log('  Starting the local AI (Ollama)...')
    _OLLAMA['proc'] = subprocess.Popen([str(exe), 'serve'], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    t0 = time.time()
    while time.time() - t0 < wait:
        have = ollama_models()
        if have is not None: return have
        time.sleep(0.5)
    return None

def ollama_stop():
    """Stop only the server this app started."""
    p = _OLLAMA.get('proc')
    if p and p.poll() is None:
        p.terminate()
    _OLLAMA['proc'] = None

def ollama_pick(models):
    pref = PROVIDERS['ollama'][2]
    return pref if pref in models else (models[0] if models else pref)

def provider_keys(name):
    """All keys for a provider: KEY=k1,k2,k3 (commas, semicolons, spaces or new lines) plus KEY_2, KEY_3 ..."""
    if name == 'ollama':                                   # no key: usable when Ollama is installed, bundled or running
        return ['local'] if (ollama_exe() or ollama_models() is not None) else []
    env = PROVIDERS[name][1]
    raw = [os.environ.get(env, '')] + [v for k, v in sorted(os.environ.items()) if re.fullmatch(re.escape(env) + r'_\d+', k)]
    out = []
    for r in raw:
        for k in re.split(r'[,;\s]+', r.strip()):
            if k and k not in out: out.append(k)
    return out

# ------------------------------------------------------------------ reading
def ocr_pages(pdf_path, pages):
    """OCR the given 1-based pages with the Windows 10/11 built-in engine. Cached per file. Returns {page: text}."""
    import pymupdf, subprocess, tempfile
    h = hashlib.sha1(Path(pdf_path).read_bytes()).hexdigest()[:12]
    cache = CACHE / f'ocr_{h}.json'
    done = json.loads(cache.read_text(encoding='utf-8')) if cache.exists() else {}
    todo = [pg for pg in pages if str(pg) not in done]
    if todo:
        if os.name != 'nt':
            raise SystemExit('Scanned PDF: OCR here needs Windows. Run OCR first, or use a text PDF.')
        CACHE.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp, pymupdf.open(str(pdf_path)) as doc:
            for pg in todo:
                doc[pg - 1].get_pixmap(matrix=pymupdf.Matrix(2, 2)).save(str(Path(tmp) / f'{pg}.png'))
            out = Path(tmp) / 'out.json'
            r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(RES / 'ocr_windows.ps1'),
                                '-Folder', tmp, '-Out', str(out)], capture_output=True, text=True)
            if r.returncode or not out.exists():
                raise SystemExit('Windows OCR failed: ' + (r.stderr or r.stdout)[:300])
            for k, v in json.loads(out.read_text(encoding='utf-8-sig')).items():
                done[str(k)] = ' '.join(str(v).split())
        cache.write_text(json.dumps(done, ensure_ascii=False), encoding='utf-8')
    return {int(k): v for k, v in done.items() if int(k) in set(pages)}

def clean_title(stem):
    """Fix mojibake (e.g. 'â€”') and drop site/boilerplate suffixes from a file name."""
    t = stem
    try:
        t = t.encode('cp1252').decode('utf-8')
    except (UnicodeEncodeError, UnicodeDecodeError):
        pass
    t = re.split(r'\s[—–-]\s*Year\s*\d|\s_\s|\s\|\s', t)[0]
    t = re.sub(r'[_]+', ' ', t).strip(' -—–')
    return t or stem

def read_units(path, log=None, ocr=True):
    """Return a list of (label, text) units: one per page/slide/paragraph block."""
    p = Path(path)
    if not p.is_file():
        raise SystemExit(f'File not found: {p}')
    ext = p.suffix.lower()
    units = []
    if ext == '.pdf':
        import pymupdf
        with pymupdf.open(str(p)) as doc:
            for i, page in enumerate(doc, 1):
                units.append((f'p{i}', ' '.join(page.get_text('text').split())))
        scanned = [i for i, (_, t) in enumerate(units, 1) if len(t) < 20]
        if scanned and len(scanned) >= max(2, len(units) // 3):      # mostly pictures: it is a scan
            if not ocr:
                raise SystemExit('scanned (picture-only) PDF')
            if log:
                log(f'{len(scanned)} pages are pictures (scanned): reading them with Windows OCR...')
            ocr = ocr_pages(p, scanned)
            units = [(l, ocr.get(i, t) if len(t) < 20 else t) for i, (l, t) in enumerate(units, 1)]
    elif ext == '.pptx':
        from pptx import Presentation
        for i, slide in enumerate(Presentation(str(p)).slides, 1):
            parts = []
            for sh in slide.shapes:
                if sh.has_text_frame:
                    parts.append(sh.text_frame.text)
                if getattr(sh, 'has_table', False) and sh.has_table:
                    for row in sh.table.rows:
                        parts.append(' | '.join(c.text for c in row.cells))
            if slide.has_notes_slide:
                parts.append(slide.notes_slide.notes_text_frame.text)
            units.append((f's{i}', ' '.join(' '.join(parts).split())))
    elif ext == '.docx':
        import docx
        block, n = [], 1
        for para in docx.Document(str(p)).paragraphs:
            block.append(para.text)
            if sum(len(x) for x in block) > 1800:
                units.append((f'b{n}', ' '.join(' '.join(block).split()))); block, n = [], n + 1
        if block:
            units.append((f'b{n}', ' '.join(' '.join(block).split())))
    elif ext in ('.txt', '.md'):
        text = p.read_text(encoding='utf-8', errors='replace')
        for i, blk in enumerate([b for b in re.split(r'\n\s*\n', text) if b.strip()], 1):
            units.append((f'b{i}', ' '.join(blk.split())))
    else:
        raise SystemExit(f'Unsupported file type: {ext}')
    return [(l, t) for l, t in units if len(t) > 20]

def chunk_units(units, budget=6000):
    """Group consecutive units into chunks of about `budget` characters."""
    chunks, cur, size = [], [], 0
    for u in units:
        if cur and size + len(u[1]) > budget:
            chunks.append(cur); cur, size = [], 0
        cur.append(u); size += len(u[1])
    if cur:
        chunks.append(cur)
    return chunks

def chunk_label(chunk):
    return chunk[0][0] if len(chunk) == 1 else f'{chunk[0][0]}-{chunk[-1][0]}'

# ------------------------------------------------------------------ AI
FALLBACKS = {'zai': ['glm-4.5-air'], 'groq': ['openai/gpt-oss-20b', 'qwen/qwen3.8-27b'], 'gemini': ['gemini-2.5-flash', 'gemini-flash-lite-latest'], 'nvidia': ['nvidia/nemotron-3.5-lightning-30b-a3b', 'z-ai/glm-5.3-flash', 'moonshotai/kimi-k3.1-pro']}

def race_models(base, key, models, wait=25, log=print):
    """Ping every model at the same time; return them fastest-first (non-responders last)."""
    results = {}
    extra = {'chat_template_kwargs': {'enable_thinking': False}} if 'nvidia.com' in base else {}
    def ping(m):
        t0 = time.time()
        body = json.dumps({'model': m, 'max_tokens': 5, 'stream': False, **extra,
                           'messages': [{'role': 'user', 'content': 'Say OK'}]}).encode()
        req = urllib.request.Request(base + '/chat/completions', data=body, headers={
            'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json', 'User-Agent': 'cardmaker/1.0'})
        try:
            urllib.request.urlopen(req, timeout=wait).read(); results[m] = time.time() - t0
        except urllib.error.HTTPError as e:
            if e.code == 400:
                results[m] = time.time() - t0          # it answered (just disliked a parameter)
        except Exception:
            pass
    ts = [threading.Thread(target=ping, args=(m,), daemon=True) for m in models]
    for t in ts: t.start()
    for t in ts: t.join(wait + 2)
    order = sorted(results, key=results.get) + [m for m in models if m not in results]
    log('  model speed test: ' + ', '.join(f'{m.split("/")[-1]} {results[m]:.0f}s' if m in results else f'{m.split("/")[-1]} no answer' for m in models))
    return order

def build_llm(provider, base, key, model, log=print):
    """llm with the fastest responding model first and the rest as automatic backups."""
    fb = fallbacks_for(provider, model)
    first = key if isinstance(key, str) else key[0]
    return make_llm(base, key, model, fallbacks=fb, log=log, wait=40, max_parallel=2 if provider == 'zai' else None)        # no speed test: go straight in, backups switch in on failure

def detect_provider(key):
    """Guess the provider from the key's look (None if unsure)."""
    k = key.strip()
    if k.startswith('gsk_'): return 'groq'
    if k.startswith('AIza'): return 'gemini'
    if k.startswith('nvapi-'): return 'nvidia'
    if k.startswith('sk-or-'): return 'openrouter'
    if k.startswith('sk-'): return 'openai'
    if re.fullmatch(r'[0-9a-f]{32}\.[A-Za-z0-9]{8,24}', k): return 'zai'
    return None

SPEED_ORDER = ['groq', 'zai', 'gemini', 'openrouter', 'openai', 'nvidia', 'ollama']      # local AI is the last resort

def auto_llm(log=print):
    """One llm that uses EVERY saved key of EVERY provider: if a provider is out of quota or down, the next one takes over."""
    llms = []
    for name in sorted(PROVIDERS, key=lambda n: SPEED_ORDER.index(n) if n in SPEED_ORDER else 99):      # fastest providers first
        if name == 'ollama':                                # slow on a CPU: only in auto mode if you switch it on (Customize > Local AI)
            if CONFIG.get('local_ai') and provider_keys(name):
                def local_llm(system, user, max_tokens=4096, _st={}):
                    if 'f' not in _st:
                        have = ollama_start(log)
                        if have is None: raise SystemExit('Local AI (Ollama) did not start.')
                        _st['f'] = make_llm(PROVIDERS['ollama'][0], 'local', ollama_pick(have), retries=1, log=log, wait=150, max_attempts=1, max_parallel=1)
                    return _st['f'](system, user, max_tokens)
                llms.append((name, local_llm))
            continue
        if provider_keys(name):
            base, key, model = provider_config(name)
            llms.append((name, make_llm(base, key, model, retries=1, fallbacks=(FALLBACKS['groq'][:1] if name == 'groq' else ()), log=log, wait=35, max_attempts=2, max_parallel=2 if name == 'zai' else (4 if name == 'groq' else None))))   # quick failover: a busy provider hands over at once
    if not llms:
        raise SystemExit('No API key found. Open AI settings, paste your keys (any provider) and press Add keys.')
    online = [i for i, (n, _) in enumerate(llms) if n != 'ollama']
    if online:                                                     # the last online provider keeps its backup models
        k = online[-1]; nm = llms[k][0]; b, kk, m = provider_config(nm); llms[k] = (nm, build_llm(nm, b, kk, m, log))
    state = {'i': 0, 'down': {}}
    def llm(system, user, max_tokens=4096):
        last = None; now = time.time()
        order = list(range(len(llms)))      # always the fastest provider that is not resting
        live = [j for j in order if state['down'].get(j, 0) <= now]      # skip providers that failed in the last 10 minutes
        for j in (live or order):
            try:
                out = llms[j][1](system, user, max_tokens); state['i'] = j; state['down'].pop(j, None); return out
            except (Exception, SystemExit) as e:
                last = e; busy = '429' in str(e); state['down'][j] = time.time() + (90 if busy else 600)
                log(f'  ({llms[j][0]} failed: {str(e)[:80]}; skipping it for {"90 seconds" if busy else "10 minutes"}, trying the next provider)')
        raise last
    llm.n_keys = max(2, len(llms)) if len(llms) > 1 else 1      # several providers share the load, so run more jobs at once
    log('Using providers: ' + ', '.join(n for n, _ in llms))
    return llm

def fallbacks_for(provider, model):
    """Backup models are used only when the user kept the provider's default model."""
    return FALLBACKS.get(provider, []) if model == PROVIDERS[provider][2] else []

def make_llm(base, key, model, retries=3, pause=0.3, fallbacks=(), log=print, wait=60, max_attempts=None, max_parallel=None):
    """Return llm(system, user) -> str using an OpenAI-compatible chat endpoint (streaming).
    If a model stays silent for `wait` seconds twice (free tiers get congested) or is retired,
    the next fallback model is used automatically."""
    models = [model, *fallbacks]
    keys = [key] if isinstance(key, str) else list(key)
    state = {'i': 0, 'k': 0, 'dead': set(), 'fails': 0, 'extra': {'chat_template_kwargs': {'enable_thinking': False}} if 'nvidia.com' in base else ({'thinking': {'type': 'disabled'}} if 'z.ai' in base else {})}

    lock = threading.Lock()
    def next_model(why):
        with lock:
            if state['i'] + 1 < len(models):
                state['i'] += 1; state['fails'] = 0
                log(f'  (switching to backup model {models[state["i"]]}: {why})')
                return True
            return False

    def next_key(why):
        with lock:
            for step in range(1, len(keys)):
                cand = (state['k'] + step) % len(keys)
                if cand not in state['dead']:
                    state['k'] = cand; state['fails'] = 0
                    log(f'  (switching to API key {cand + 1} of {len(keys)}: {why})')
                    return True
            return False

    def _llm(system, user, max_tokens=4096):
        for attempt in range(max_attempts or (retries * len(models) + 2 + 3 * len(keys))):
            m = models[state['i']]
            body = json.dumps({'model': m, 'temperature': 0.3, 'max_tokens': max_tokens, 'stream': True, **state['extra'],
                               'messages': [{'role': 'system', 'content': system},
                                            {'role': 'user', 'content': user}]}).encode()
            req = urllib.request.Request(base + '/chat/completions', data=body, headers={
                'Authorization': 'Bearer ' + keys[state['k']], 'Content-Type': 'application/json', 'User-Agent': 'cardmaker/1.0'})
            try:
                parts = []; t_start = time.time()
                with urllib.request.urlopen(req, timeout=wait) as r:      # per-read timeout; streaming keeps it alive
                    for raw in r:
                        if time.time() - t_start > max(120, wait * 3):    # hard limit: a stream that only sends keep-alives
                            raise TimeoutError('reply took too long')
                        line = raw.decode('utf-8', 'replace').strip()
                        if not line.startswith('data:'):
                            continue
                        payload = line[5:].strip()
                        if payload == '[DONE]':
                            break
                        try:
                            piece = json.loads(payload)['choices'][0]['delta'].get('content')
                        except (KeyError, IndexError, json.JSONDecodeError):
                            continue
                        if piece:
                            parts.append(piece)
                text = ''.join(parts)
                if not text.strip():
                    raise TimeoutError('empty reply')
                state['fails'] = 0; time.sleep(pause)
                return text
            except urllib.error.HTTPError as e:
                if e.code == 400 and state['extra']:       # model rejects the no-thinking switch: retry plain
                    state['extra'] = {}; continue
                if e.code in (401, 402, 403):
                    state['dead'].add(state['k'])
                    if next_key(f'key {state["k"] + 1} was rejected (HTTP {e.code})'):
                        continue
                    raise SystemExit(f'API rejected the key (HTTP {e.code}). Check the key and provider.')
                if e.code in (404, 410):
                    if next_model(f'{m} is not available (HTTP {e.code})'):
                        continue
                    raise SystemExit(f'Model {m!r} is not available any more (HTTP {e.code}). '
                                     f'Run "python cardmaker.py models" and choose another one in the Model box.')
                if e.code in (429, 500, 502, 503, 504):
                    if e.code == 429 and next_key('rate limit reached on this key'):
                        continue
                    if e.code == 429 and max_attempts:                 # auto mode: hand over to the next provider at once
                        raise SystemExit('busy or rate limited (HTTP 429)')
                    state['fails'] += 1
                    if state['fails'] >= 2 and next_model(f'{m} busy (HTTP {e.code})'):
                        continue
                    time.sleep(min(30, 2 ** attempt * 3)); continue
                raise SystemExit(f'API error HTTP {e.code}: {e.read()[:200]!r}')
            except (urllib.error.URLError, TimeoutError, OSError):
                state['fails'] += 1
                if state['fails'] >= 2 and next_model(f'{m} is not responding'):
                    continue
                time.sleep(3)
        raise SystemExit('The AI service is not responding. Try again in a few minutes (free models get busy).')
    sem = threading.Semaphore(max_parallel) if max_parallel else None
    def llm(system, user, max_tokens=4096):
        if not sem: return _llm(system, user, max_tokens)
        with sem: return _llm(system, user, max_tokens)          # free tiers allow only a few requests at once
    llm.n_keys = len(keys)
    return llm

def parse_json(text):
    """Extract the first JSON object/array from a model reply (handles ``` fences)."""
    text = re.sub(r'^```(?:json)?|```$', '', text.strip(), flags=re.M).strip()
    for opener, closer in (('{', '}'), ('[', ']')):
        s, e = text.find(opener), text.rfind(closer)
        if s != -1 and e > s:
            body = text[s:e + 1]
            for cand in (body, re.sub(r',\s*([}\]])', r'\1', body)):      # second try: drop trailing commas
                try:
                    return json.loads(cand, strict=False)               # strict=False allows raw newlines in strings
                except json.JSONDecodeError:
                    pass
    raise ValueError('no JSON found in model reply')

OUTLINE_SYSTEM = ('You organise medical lecture notes. Reply with JSON only: '
                  '{"topics":[{"name":"short topic title","start":1,"end":5}, ...]} where start/end are the '
                  'inclusive unit numbers (1-based) of each topic. Topics must cover all units in order, '
                  'without overlap, 3-10 topics, titles under 60 characters.')

def make_outline(units, llm, file_title):
    listing = '\n'.join(f'{i}. {t[:110]}' for i, (_, t) in enumerate(units, 1))
    try:
        data = parse_json(llm(OUTLINE_SYSTEM, f'File: {file_title}\nUnits (first words of each):\n{listing[:14000]}', 1500))
        topics, nxt = [], 1
        for t in data['topics']:
            s, e = int(t['start']), int(t['end'])
            if s != nxt or e < s or e > len(units):
                raise ValueError('bad ranges')
            topics.append((str(t['name']).strip()[:60] or f'Topic {len(topics) + 1}', s - 1, e))
            nxt = e + 1
        if nxt != len(units) + 1:
            raise ValueError('ranges do not cover file')
        return topics
    except Exception:
        return [(file_title[:60], 0, len(units))]

CARD_SYSTEM = """You are an expert medical educator writing Anki cards for a Year 4 MBChB student who FREEZES in exams
and learns best from FEW, DENSE, STRUCTURED cards - bullets, tables and algorithms, never paragraphs.
Write ONLY from the supplied notes. Never invent doses, numbers or facts that are not in the notes. If you add something from
standard medical knowledge, put it ONLY in "beyond" and start it with "Outside the slides:".
Each card integrates ONE whole mini-topic (a disease, a drug class, a procedure, a decision), so a topic needs only a few cards.
Reply with JSON only, exactly this shape (leave a key "" or null when the notes do not support it):
{"concept":[{"q":"...","a":"...","points":["..."],"table":{"headers":["..."],"rows":[["..."]]},"flow":["step"],
"rx":"<ul><li>drug, dose, route, duration</li></ul>","tests":"<ul><li><b>Best diagnostic test:</b> ...</li><li><b>Best test to exclude:</b> ...</li></ul>",
"calc":"worked example with numbers","beyond":"<b>High-yield: beyond the slides</b><br>...","tip":"...",
"reverse":"<ul><li>fever above 38 C</li><li>lead-pipe rigidity</li><li>started haloperidol 2 weeks ago</li></ul>","revans":"<b>Neuroleptic malignant syndrome</b>: dopamine blockade, stop the drug and cool",
"diagram":{"kind":"tree","spec":{"t":"question?","kind":"q","c":[["yes",{"t":"action","kind":"end"}],["no",{"t":"next question?","kind":"q","c":[["yes",{"t":"action","kind":"end"}],["no",{"t":"action","kind":"act"}]]}]]}},
"page":12}]}
Valid JSON only: double quotes, a colon after every key, no trailing commas.
Rules:
- q: exam-style vignette, 'why', compare, 'next step' or management. NEVER a bare definition.
- a: direct answer, ONE line, max 20 words.
- points: 3-6 bullets, max 14 words each.
- table: null for MOST cards. Include one ONLY when the notes themselves hold a real comparison, classification, staging/criteria or drug list that cannot be said as bullets (at least 3 rows and 2 columns, short cells, max 8 rows). Never add a table just to fill the card, never to restate the bullets; at most one card in four may have one.
- flow: REQUIRED whenever the notes give an ordered sequence (numbered steps, 'first/then', a management pathway, a procedure): 3-7 short steps in the correct order, each under 8 words. Otherwise null.
- rx: ONLY if the notes give treatment: generic name, dose, route, frequency, duration. Never guess a dose.
- tests: ONLY if the notes give diagnosis: best test to confirm and best test to exclude.
- calc: ONLY if the notes contain a formula or score: one worked example with arithmetic.
- diagram: an algorithm as a yes/no decision tree (max 4 levels, max 8 boxes, box text max 12 words; kind q=question, act=action, end=final action)
  OR {"kind":"table","header":[..],"rows":[[..]]} only for a real comparison the notes contain (same limits as table). It must ADD information (not repeat 'flow' or 'table'). null if nothing suits.
- reverse/revans: ALWAYS. reverse lists the clues; revans names the answer so the learner meets the concept backwards.
- Plain HTML only: <b>, <i>, <ul>, <li>, <br>. Write '<' as &lt;. Spell an abbreviation out the first time, e.g. magnetic resonance imaging (MRI).
- 'page' = the number after p/s in the [tag] of the page or slide the card mainly comes from.
- ONE task per question: ask for one thing (a diagnosis, a next step, a drug, a mechanism), never 'describe X and Y and list Z'.
- Use realistic specifics in vignettes (age, sex, key findings) so the question is answerable without guessing.
- Cover every important fact, number and table of the notes inside these few cards. Avoid duplicates."""

CLOZE_SYSTEM = """You write fill-in-the-blank Anki cards for a medical student, ONLY from the supplied notes.
Reply with JSON only: {"cloze":[{"text":"sentence or mini-vignette with {{c1::answer::hint}} and {{c2::answer::hint}} blanks","extra":"one-line explanation","page":12}]}
Each card is ONE short mini-vignette or sentence of 40-90 words, flowing clinical language, 4-7 blanks, never two blanks side by side. EVERY blank has a hint of 1-4 words saying what KIND of answer is missing (drug, dose, cut-off, 3 signs, next step). Use 2-4 cloze NUMBERS (c1..c4); blanks sharing a number are recalled together (a pair, a mechanism and its result), at most 3 blanks per number, for a blank holding several items say how many in the hint, e.g. {{c2::fever and rigors::2 signs}}. Never group unrelated facts. 'page' = number after p/s in the [tag] of the source page."""

SUMMARY_SYSTEM = """You build visual revision aids from medical notes, ONLY from the supplied notes. Reply with JSON only:
{"tables":[{"title":"short title","headers":["..."],"rows":[["..."]],"page":12}],"flows":[{"title":"short title","steps":["..."],"page":12}]}
Rules:
- tables: 0-2 compact tables, ONLY where the notes really contain a classification, criteria, comparison or dose list that works better as a table (3-8 rows, 2-5 columns, each cell at most 8 words). An empty list is normal and correct when the notes have no such content; never make a table from ordinary prose.
- flows: 0-2 flowcharts for sequences, algorithms or stepwise management (3-7 steps, each at most 8 words).
- Never invent facts. 'page' = the number after p/s in the [tag] of the source page."""

def generate_summaries(chunk, topic, llm):
    """Dedicated pass: summary-table and flowchart cards (models often skip these in the main pass)."""
    text = '\n'.join(f'[{lab}] {t}' for lab, t in chunk)
    labels = {int(re.sub(r'\D', '', l)) for l, _ in chunk if re.sub(r'\D', '', l)}
    try:
        data = parse_json(llm(SUMMARY_SYSTEM, f'Topic: {topic}\n\n{text}', 3000))
    except (ValueError, KeyError, TypeError, AttributeError):
        return []
    out, src = [], chunk_label(chunk)
    for t in (data.get('tables', []) if isinstance(data, dict) else [])[:2]:
        if not isinstance(t, dict) or len(t.get('rows') or []) < 3 or len(t.get('headers') or []) < 2: continue
        tbl = build_table({'headers': t.get('headers'), 'rows': t.get('rows')}) if isinstance(t, dict) else ''
        if tbl and str(t.get('title', '')).strip():
            title = safe_html(t['title'])
            out.append({'q': f'Summary table: <b>{title}</b>. Rebuild it from memory, then flip.', 'a': title, 'e': '',
                        'table': tbl, 'flow': '', 'tip': '', 'src': src, 'page': parse_page(t.get('page'), labels)})
    for f in data.get('flows', []) if isinstance(data, dict) else []:
        fl = flow_html(f.get('steps')) if isinstance(f, dict) else ''
        if fl and str(f.get('title', '')).strip():
            title = safe_html(f['title'])
            out.append({'q': f'Flowchart: <b>{title}</b>. Say the steps in order, then flip.', 'a': title, 'e': '',
                        'table': '', 'flow': fl, 'tip': '', 'src': src, 'page': parse_page(f.get('page'), labels)})
    return out

def salvage_objects(text, key):
    """Rescue individually valid {...} items from the array named `key` in a messy model reply."""
    m = re.search(r'"%s"\s*:\s*\[' % key, text)
    if not m:
        return []
    out, depth, start, instr, esc = [], 0, None, False, False
    for j in range(m.end(), len(text)):
        ch = text[j]
        if instr:
            if esc: esc = False
            elif ch == '\\': esc = True
            elif ch == '"': instr = False
            continue
        if ch == '"':
            instr = True
        elif ch == '{':
            if depth == 0: start = j
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0 and start is not None:
                try: out.append(json.loads(text[start:j + 1]))
                except json.JSONDecodeError: pass
                start = None
        elif ch == ']' and depth == 0:
            break
    return out

def ask_list(llm, system, user, key, max_tokens):
    """Ask for a JSON list under `key`; fall back to salvaging valid items; one retry if nothing usable."""
    for _ in range(2):
        raw = llm(system, user, max_tokens)
        items = []
        try:
            data = parse_json(raw)
            items = data.get(key, []) if isinstance(data, dict) else []
        except ValueError:
            pass
        items = items or salvage_objects(raw, key)
        if items:
            return items
    return []

def normalise_cloze(t):
    """Models sometimes write <c1::x>, &lt;c1::x&gt; or {c1::x}: convert to Anki's {{c1::x}}."""
    t = str(t or '')
    t = re.sub(r'(?:&lt;|<)\s*(c\d+)::(.*?)(?:&gt;|>)', r'{{\1::\2}}', t)
    t = re.sub(r'(?<!\{)\{\s*(c\d+)::(.*?)\}(?!\})', r'{{\1::\2}}', t)      # single braces only
    return t

RECALL_SYSTEM = """From the notes, write quick-recall items for a medical student. Only from the notes. JSON only:
{"typein":[{"q":"short question whose answer is 1-4 words to TYPE (drug, eponym, score, threshold, name)","a":"answer"}],
 "pairs":[{"term":"term, criterion or classification name","def":"short definition or identification (max 15 words)"}]}
typein: 3-6 items. pairs: 3-8 items. Never invent facts."""

def generate_recall(chunk, topic, llm):
    text = '\n'.join(f'[{lab}] {t}' for lab, t in chunk)
    out = {'typein': [], 'pairs': []}
    try:
        data = parse_json(llm(RECALL_SYSTEM, f'Topic: {topic}\n\n{text}' + extra_instructions(), 2500))
    except (ValueError, KeyError, TypeError, AttributeError):
        return out
    for t in data.get('typein', []) if isinstance(data, dict) else []:
        if isinstance(t, dict) and str(t.get('q', '')).strip() and 0 < len(str(t.get('a', '')).split()) <= 5:
            out['typein'].append({'q': safe_html(t['q']), 'a': safe_html(t['a'])})
    for t in data.get('pairs', []) if isinstance(data, dict) else []:
        if isinstance(t, dict) and str(t.get('term', '')).strip() and 0 < len(str(t.get('def', '')).split()) <= 25:
            out['pairs'].append({'term': safe_html(t['term']), 'def': safe_html(t['def'])})
    return out

# ------------------------------------------------------------------ fast mode (no AI, instant)
_NUM = re.compile(r'(?<![\w.])(?:[<>≥≤~]\s?)?\d+(?:[.,]\d+)?(?:\s?[-–]\s?\d+(?:[.,]\d+)?)?\s?(?:%|mg/kg|mg|µg|mcg|g/dL|g|mmol/L|mmol|mEq|mL|ml|L|kg|cm|mm|h|hrs?|hours?|days?|weeks?|wks?|months?|years?|yrs?|IU|units?|bpm|mmHg)?(?![\w])')
_ACR = re.compile(r'\b[A-Z][A-Za-z]*[A-Z0-9][A-Za-z0-9]*\b')

_STOP = set('following which these those there their about between because during within should would could answer answers question questions choice choices statement statements correct incorrect mcqs multiple'.split())

def _facts(text):
    """Split a page of notes into short stand-alone facts (skips quiz options, headings and noise)."""
    out = []
    for line in re.split(r'[\r\n]+|•|·|▪|(?<=[.;])\s+(?=[A-Z])', text):
        line = re.sub(r'\s+', ' ', line).strip(' -–*\t')
        if not (25 <= len(line) <= 230) or len(re.findall(r'[A-Za-z]{3,}', line)) < 4: continue
        if re.match(r'^[A-E][.)]\s', line) or re.search(r'\bAnswer\b\s*:', line, re.I) or re.match(r'^\d+\.\s+(Which|What|Who|How)\b', line): continue
        if line.isupper(): continue
        out.append(line)
    return out

def _blank(fact):
    """Pick the best thing to hide: a number with its unit, else the term before ':', else an acronym, else the longest meaningful word."""
    m = [x for x in _NUM.finditer(fact) if re.search(r'\d', x.group()) and (len(x.group().strip()) >= 2 or re.search(r'[%a-zA-Z]', x.group()))]
    if m:
        x = max(m, key=lambda z: len(z.group().strip()))
        return x.start(), x.end(), 'number'
    if ':' in fact[:60]:
        i = fact.index(':'); head = fact[:i].strip()
        if 2 <= len(head) <= 50: return 0, i, 'term'
    a = _ACR.search(fact)
    if a and 3 <= len(a.group()) <= 8 and not a.group().istitle(): return a.start(), a.end(), 'abbreviation'
    ws = [w for w in re.finditer(r'[A-Za-z][A-Za-z-]{6,}', fact) if w.group().lower() not in _STOP]
    w = max(ws, key=lambda z: len(z.group()), default=None)
    return (w.start(), w.end(), 'term') if w else None

def fast_cards(chunk, topic):
    concept, cloze = [], []
    for lab, text in chunk:
        facts = _facts(text)
        if len(facts) < 2: continue
        head = facts[0] if len(facts[0]) <= 90 else topic
        pts = facts[:12]
        concept.append({'q': f'{topic}: recall the key points, then check each one', 'a': head, 'points': pts, 'page': lab})
        groups = [facts[i:i + 4] for i in range(0, len(facts), 4)]
        for g in groups:
            if len(g) < 3: continue
            parts, n = [], 0
            for f in g:
                b = _blank(f)
                if not b: parts.append(f); continue
                n += 1; s0, e0, hint = b
                parts.append(f[:s0] + '{{c%d::%s::%s}}' % (n, f[s0:e0].strip(), hint) + f[e0:])
            if n >= 3: cloze.append({'text': ' '.join(parts), 'extra': '', 'page': lab})
    return validate_cards({'concept': concept, 'cloze': cloze}, chunk_label(chunk), {int(re.sub(r'\D', '', l)) for l, _ in chunk if re.sub(r'\D', '', l)})

def fast_recall(chunk):
    pairs = []
    for lab, text in chunk:
        for f in _facts(text):
            m = re.match(r'^([A-Z][^:]{2,40}):\s+(.{12,120})$', f)
            if m: pairs.append({'term': safe_html(m.group(1)), 'def': safe_html(m.group(2))})
    return {'typein': [], 'pairs': pairs[:8]}

def generate_cards(chunk, topic, llm, per_chunk=None):
    text = '\n'.join(f'[{lab}] {t}' for lab, t in chunk)
    n = per_chunk or max(2, min(8, len(text) // 1800))
    n = max(1, round(n * {'few': 0.6, 'normal': 1, 'many': 1.7}.get(CONFIG.get('density'), 1)))
    user = f'Topic: {topic}\nWrite about {n} dense concept cards (fewer is better) and {max(1, n // 3)} grouped cloze cards from these notes:\n\n{text}' + extra_instructions()
    labels = {int(re.sub(r'\D', '', l)) for l, _ in chunk if re.sub(r'\D', '', l)}
    with ThreadPoolExecutor(max_workers=2) as _ex:
        fc = _ex.submit(ask_list, llm, CARD_SYSTEM, user, 'concept', 7000); fz = _ex.submit(ask_list, llm, CLOZE_SYSTEM, user, 'cloze', 3500)
        concept, cloze = fc.result(), fz.result()
    return validate_cards({'concept': concept, 'cloze': cloze}, chunk_label(chunk), labels)

# ------------------------------------------------------------------ validation / html
def safe_html(s):
    """Escape stray '<' so values like '<2%' survive; keep a small tag whitelist."""
    s = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', str(s or '')).strip()
    return re.sub(r'<(?!/?(?:b|i|br|table|tr|td|th|ul|li|p|div|span)\b)', '&lt;', s)

def build_table(t):
    if not isinstance(t, dict) or not t.get('headers') or not t.get('rows'):
        return ''
    n = len(t['headers'])
    h = '<table><tr>' + ''.join(f'<th>{safe_html(x)}</th>' for x in t['headers']) + '</tr>'
    for r in t['rows']:
        r = list(r)[:n] + [''] * max(0, n - len(r))
        h += '<tr>' + ''.join(f'<td>{safe_html(c)}</td>' for c in r) + '</tr>'
    return h + '</table>'

_ABBR = ['e.g.', 'i.e.', 'vs.', 'approx.', 'etc.', 'Dr.', 'No.']

def split_points(text):
    """Split a paragraph into short bullet strings (sentences; long ones also at semicolons)."""
    t = re.sub(r'<br\s*/?>', ' ', str(text or '')).strip()
    for i, ab in enumerate(_ABBR):
        t = t.replace(ab, f'\x00{i}\x00')
    parts = re.split(r'(?<=[.!?])\s+(?=[A-Z0-9<(])', t)
    out = []
    for p in parts:
        out += re.split(r';\s+', p) if len(p) > 140 else [p]
    res = []
    for p in out:
        for i, ab in enumerate(_ABBR):
            p = p.replace(f'\x00{i}\x00', ab)
        p = p.strip().rstrip('.;').strip()
        for tag in ('b', 'i'):                          # keep bold/italic tags balanced per bullet
            o, c = p.count(f'<{tag}>'), p.count(f'</{tag}>')
            p = ('<%s>' % tag) * (c - o) + p + ('</%s>' % tag) * (o - c) if o != c else p
        if p:
            res.append(p)
    return res

def bullets_html(text):
    if '<ul' in str(text):
        return str(text)
    pts = split_points(text)
    return '<ul>' + ''.join(f'<li>{x}</li>' for x in pts) + '</ul>' if pts else ''

def headline_html(text):
    """First sentence stays the headline; the rest become bullets."""
    if '<ul' in str(text):
        return str(text)
    pts = split_points(text)
    return text if len(pts) <= 1 else pts[0] + '<ul>' + ''.join(f'<li>{x}</li>' for x in pts[1:]) + '</ul>'

def flow_html(steps):
    if not isinstance(steps, list) or len([x for x in steps if str(x).strip()]) < 2:
        return ''
    return '<span class="arr">&rarr;</span>'.join(f'<span class="step">{safe_html(x)}</span>' for x in steps if str(x).strip())

def parse_page(v, labels=None):
    m = re.search(r'\d+', str(v or ''))
    if not m:
        return None
    n = int(m.group())
    return n if labels is None or n in labels else None

def listish(x):
    """A list (or the text of a Python list) becomes bullet points, never ['a', 'b']."""
    if isinstance(x, str) and x.lstrip().startswith('[') and x.rstrip().endswith(']'):
        try:
            import ast; v = ast.literal_eval(x.strip())
            if isinstance(v, list): x = v
        except Exception: pass
    if isinstance(x, (list, tuple)):
        items = [safe_html(i) for i in x if str(i).strip()]
        return '<ul>' + ''.join(f'<li>{i}</li>' for i in items) + '</ul>' if items else ''
    return x

def _clean(x):
    x = safe_html(listish(x))
    return '' if x.strip().lower() in ('null', 'none', 'n/a', 'na', '-', 'nil') else x

def _diagram_path(d):
    if not d: return ''
    try:
        import cmdiagram
        return cmdiagram.render(d, str(CACHE / 'diagrams'))
    except Exception:
        return ''

def _reverse_fallback(card, pts):
    """Every concept note gets a reverse card: clues -> name. Use the AI's if sensible, else build from the key points."""
    rv = card.get('reverse', '')
    if len(re.sub(r'<[^>]+>', '', rv)) < 12 or rv.lower().startswith('3-4') or not card.get('revans'):
        pl = [str(x).strip() for x in (pts or []) if str(x).strip()][:4] if isinstance(pts, list) else []
        if len(pl) >= 2:
            card['reverse'] = '<ul>' + ''.join(f'<li>{safe_html(x)}</li>' for x in pl) + '</ul>'
            card['revans'] = card['a']
        else:
            card['reverse'] = card['revans'] = ''

def table_skeleton(headers, rows):
    """Worksheet table: first column given, about two thirds of the other cells blank and tap-to-reveal."""
    n = len(headers)
    h = '<table class="wk"><tr>' + ''.join(f'<th>{safe_html(x)}</th>' for x in headers) + '</tr>'
    for ri, r in enumerate(list(rows)[:8]):
        r = list(r) + [''] * (n - len(r))
        h += '<tr><td>' + safe_html(r[0]) + '</td>'
        for ci in range(1, n):
            v = safe_html(r[ci])
            if not v or (ri + ci) % 3 == 0: h += f'<td>{v}</td>'
            else: h += ('<td class="blank" onclick="var a=this.getAttribute(\'data-a\');if(this.className==\'blank\'){this.textContent=a;this.className=\'filled\'}else{this.textContent=\'?\';this.className=\'blank\'}" data-a="'
                      + html_mod.escape(re.sub(r'<[^>]+>', '', v), quote=True) + '">?</td>')
        h += '</tr>'
    return h + '</table><div class="hint">Tap a ? to peek at that cell</div>'

def steps_html(steps):
    """Shuffled lettered steps. The learner taps them in order and the order line fills in."""
    import hashlib, random
    steps = [safe_html(str(x)) for x in steps if str(x).strip()]; k = len(steps)
    idx = list(range(k)); random.Random(int(hashlib.md5('|'.join(steps).encode()).hexdigest()[:8], 16)).shuffle(idx)
    if idx == list(range(k)): idx = idx[::-1]
    PH = 'tap the steps above, first step first'
    click = ("if(this.className.indexOf('on')<0){var o=this.parentNode.querySelector('.stpo'),s=o.getAttribute('data-s')||'';"
             "s+=this.querySelector('b').textContent;o.setAttribute('data-s',s);o.querySelector('span').textContent=s.split('').join(' \u2192 ');this.className='stp on'}")
    reset = ("var w=this.parentNode;this.setAttribute('data-s','');this.querySelector('span').textContent='" + PH + "';"
             "[].forEach.call(w.querySelectorAll('.stp'),function(e){e.className='stp'})")
    rows = ''.join(f'<div class="stp" onclick="{click}"><b>{chr(65 + n)}</b>{steps[i]}</div>' for n, i in enumerate(idx))
    return (f'<b>Put the {k} steps in order</b> <i>Tap the steps in the order you would do them. The order line below fills in.</i>'
            f'<div class="stpw">{rows}<div class="stpo" onclick="{reset}">Your order: <span>{PH}</span> <small>(tap here to start again)</small></div></div>')

def worksheet_block(q, tb, pts, c):
    """Sleek 'Answer in this structure' block: table to fill, key-facts count, treatment/test/calculation prompts."""
    if 'class="ws"' in q or 'class="wk"' in q: return q
    parts = []
    if isinstance(tb, dict) and tb.get('headers') and tb.get('rows'):
        parts.append('<b>Complete the table</b>' + table_skeleton(tb['headers'], tb['rows']))
    fl = c.get('flow')
    if isinstance(fl, list) and len([x for x in fl if str(x).strip()]) >= 3: parts.append(steps_html(fl[:7]))
    if c.get('tests'): parts.append('<b>Best test</b>: name it, and say what result confirms the diagnosis ______')
    if c.get('rx'): parts.append('<b>Treatment</b>: first line ______ · dose ______ · route ______ · escalate when ______')
    if c.get('calc'): parts.append('<b>Calculate</b> (with units) ______')
    if not parts: return q
    return q + '<div class="ws"><div class="wshead">Answer in this structure</div><ul class="wsl">' + ''.join(f'<li>{p}</li>' for p in parts) + '</ul></div>'

def _prune_tables(items):
    """A table must earn its place: at least 3 rows x 2 columns, and at most one card in four keeps one (the biggest)."""
    def ok(t): return isinstance(t, dict) and isinstance(t.get('headers'), list) and isinstance(t.get('rows'), list) and len(t['headers']) >= 2 and len(t['rows']) >= 3
    has = [i for i, c in enumerate(items) if isinstance(c, dict) and c.get('table')]
    for i in has:
        if not ok(items[i].get('table')): items[i]['table'] = None
    has = sorted((i for i in has if items[i].get('table')), key=lambda i: -len(items[i]['table']['rows']))
    for i in has[max(1, (len(items) + 3) // 4):]: items[i]['table'] = None
    return items

def validate_cards(data, source, labels=None):
    concept, cloze = [], []
    _prune_tables(data.get('concept', []) if isinstance(data.get('concept'), list) else [])
    for c in data.get('concept', []):
        if isinstance(c, dict) and str(c.get('q', '')).strip() and str(c.get('a', '')).strip():
            pts = c.get('points')
            e = ('<ul>' + ''.join(f'<li>{safe_html(x)}</li>' for x in pts if str(x).strip()) + '</ul>') if isinstance(pts, list) and pts \
                else bullets_html(safe_html(c.get('e', '')))
            concept.append({'q': safe_html(c['q']), 'a': headline_html(safe_html(c['a'])), 'e': e,
                            'table': build_table(c.get('table')), 'flow': flow_html(c.get('flow')),
                            'tip': safe_html(c.get('tip', '')), 'src': source, 'page': parse_page(c.get('page'), labels),
                            **{k.lower(): _clean(c.get(k.lower(), '')) for k in EXTRA_FIELDS if k != 'Image'},
                            'img': c.get('img') or _diagram_path(c.get('diagram'))})
            _reverse_fallback(concept[-1], pts)
            concept[-1]['q'] = worksheet_block(concept[-1]['q'], c.get('table'), pts, c)
    for c in data.get('cloze', []):
        if isinstance(c, dict) and re.search(r'\{\{c\d+::.+?\}\}', normalise_cloze(c.get('text', ''))):
            cloze.append({'text': safe_html(normalise_cloze(c['text'])), 'extra': safe_html(c.get('extra', '')), 'src': source,
                          'page': parse_page(c.get('page'), labels),
                          **{k.lower(): _clean(c.get(k.lower(), '')) for k in EXTRA_FIELDS if k != 'Image'},
                          'img': c.get('img') or _diagram_path(c.get('diagram'))})
    return {'concept': concept, 'cloze': cloze}

def slide_text_html(c):
    """No picture of the slide (PowerPoint, Word...)? The button opens the slide's own text instead."""
    t = (c.get('stext') or '').strip()
    return ('<div class="srctext">' + html_mod.escape(t[:1800]) + '</div>') if t else ''

def card_id(text):
    return 'cm_' + hashlib.sha1(re.sub(r'\W+', '', text.lower()).encode()).hexdigest()[:12]

# ------------------------------------------------------------------ Anki
class AnkiConnect:
    def __init__(self, url=None):
        self.url = url or CONFIG.get('anki_url') or 'http://127.0.0.1:8765'
    def call(self, action, **params):
        req = urllib.request.Request(self.url, json.dumps({'action': action, 'version': 6, 'params': params}).encode())
        for attempt in range(4):                        # Anki can be busy for a moment: wait and try again
            try:
                r = json.load(urllib.request.urlopen(req, timeout=60)); break
            except (TimeoutError, urllib.error.URLError, ConnectionError, OSError):
                if attempt == 3: raise
                time.sleep(5 * (attempt + 1))
        if r['error']:
            if 'Close the affected editor' in str(r['error']):
                raise SystemExit('Anki has a Browse / card-editor window open. Close that window in Anki and press '
                                 'Generate again (your cards are saved, so it costs nothing to retry).')
            raise RuntimeError(f'{action}: {r["error"]}')
        return r['result']
    def ready(self):
        """Fast check (3 s, no retries)."""
        try:
            req = urllib.request.Request(self.url, json.dumps({'action': 'version', 'version': 6}).encode())
            return json.load(urllib.request.urlopen(req, timeout=3)).get('result', 0) >= 6
        except Exception:
            return False
    @staticmethod
    def anki_exe():
        for p in (os.path.expandvars(r'%LOCALAPPDATA%\Programs\Anki\anki.exe'), r'C:\Program Files\Anki\anki.exe', r'C:\Program Files (x86)\Anki\anki.exe'):
            if os.path.isfile(p): return p
        return None
    @staticmethod
    def anki_running():
        try:
            import subprocess
            out = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq anki.exe'], capture_output=True, text=True, timeout=10).stdout
            return 'anki.exe' in out.lower()
        except Exception:
            return False
    def diagnose(self):
        """Plain-language state of the Anki link: (ok, message)."""
        if self.ready(): return True, f'Connected to Anki (AnkiConnect). Cards go straight in.'
        if sys.platform == 'win32' and not self.anki_running():
            return False, 'Anki is not open. Open Anki (or press Start Anki), then try again. Without Anki the app saves a file you can import.'
        return False, ('Anki is open but the AnkiConnect add-on is missing or blocked. In Anki: Tools > Add-ons > Get Add-ons, paste 2055492159, '
                       'restart Anki. (Meanwhile the app saves a file you can import.)')
    @staticmethod
    def focus_anki():
        """Bring a running Anki window to the front. True if one was found."""
        if sys.platform != 'win32': return False
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32; found = []
        @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        def cb(h, l):
            if u.IsWindowVisible(h):
                n = u.GetWindowTextLengthW(h)
                if n:
                    b = ctypes.create_unicode_buffer(n + 1); u.GetWindowTextW(h, b, n + 1)
                    if b.value.strip().endswith('Anki') and 'Card Maker' not in b.value: found.append(h)
            return True
        u.EnumWindows(cb, 0)
        for h in found[:1]:
            u.ShowWindow(h, 9); u.SetForegroundWindow(h)
        return bool(found)
    @staticmethod
    def find_anki_exe():
        exe = AnkiConnect.anki_exe()
        if exe: return exe
        for d in (os.path.expandvars(r'%APPDATA%\Microsoft\Windows\Start Menu\Programs'), r'C:\ProgramData\Microsoft\Windows\Start Menu\Programs'):
            for p in Path(d).rglob('Anki*.lnk') if Path(d).exists() else []: return str(p)
        return None
    def start(self, log=print, wait=45):
        """Open Anki (or bring it forward if it is already open), then wait until AnkiConnect answers."""
        if self.ready(): return True
        if sys.platform == 'win32' and self.anki_running():
            log('Anki is already open: bringing it to the front...'); self.focus_anki()
        else:
            exe = self.find_anki_exe()
            if not exe: log('Anki is not installed here. Download it free from apps.ankiweb.net'); return False
            log('Starting Anki...')
            try: os.startfile(exe)
            except Exception as e: log(f'Could not open Anki: {e}'); return False
        t = time.time()
        while time.time() - t < wait:
            if self.ready(): return True
            time.sleep(2)
        return False
    def ensure_models(self):
        have = self.call('modelNames')
        for name, fields, front, back in ((CONCEPT_MODEL, CONCEPT_FIELDS, CONCEPT_FRONT, CONCEPT_BACK),
                                          (CLOZE_MODEL, CLOZE_FIELDS, CLOZE_FRONT, CLOZE_BACK)):
            mcss = CLOZE_CSS if name == CLOZE_MODEL else CSS
            if name in have:                                   # upgrade older models only when needed
                existing = self.call('modelFieldNames', modelName=name)
                for f in fields:
                    if f not in existing:
                        self.call('modelFieldAdd', modelName=name, fieldName=f)
                tmpl = self.call('modelTemplates', modelName=name)
                tname = list(tmpl)[0]
                if DESIGN not in tmpl[tname]['Back']:
                    self.call('updateModelTemplates', model={'name': name, 'templates': {tname: {'Front': front, 'Back': back}}})
                    self.call('updateModelStyling', model={'name': name, 'css': mcss})
        if CONCEPT_MODEL in have:
            tm = self.call('modelTemplates', modelName=CONCEPT_MODEL)
            if 'Reverse' in tm and tm['Reverse'].get('Back') != REV_BACK:
                self.call('updateModelTemplates', model={'name': CONCEPT_MODEL, 'templates': {'Reverse': {'Front': REV_FRONT, 'Back': REV_BACK}}})
        for nm, base in ((CONCEPT_MODEL, CSS), (CLOZE_MODEL, CLOZE_CSS)):
            if nm in have:
                self.call('updateModelStyling', model={'name': nm, 'css': style_css(base)})
        if CONCEPT_MODEL not in have:
            self.call('createModel', modelName=CONCEPT_MODEL, inOrderFields=CONCEPT_FIELDS, css=style_css(CSS),
                      cardTemplates=[{'Name': 'Card 1', 'Front': CONCEPT_FRONT, 'Back': CONCEPT_BACK},
                                     {'Name': 'Reverse', 'Front': REV_FRONT, 'Back': REV_BACK}])
        else:
            if 'Reverse' not in self.call('modelTemplates', modelName=CONCEPT_MODEL):
                self.call('modelTemplateAdd', modelName=CONCEPT_MODEL,
                          template={'Name': 'Reverse', 'Front': REV_FRONT, 'Back': REV_BACK})
        if CLOZE_MODEL not in have:
            self.call('createModel', modelName=CLOZE_MODEL, inOrderFields=CLOZE_FIELDS, css=style_css(CLOZE_CSS), isCloze=True,
                      cardTemplates=[{'Name': 'Cloze', 'Front': CLOZE_FRONT, 'Back': CLOZE_BACK}])
    @staticmethod
    def _slide(note, card, slides):
        hit = slides.get(card.get('page'))
        if hit:
            note['picture'] = [{'path': hit[0], 'filename': hit[1], 'fields': ['Slide']}]

    @staticmethod
    def _img(note, card):
        p = card.get('img')
        if p and os.path.isfile(p):
            note.setdefault('picture', []).append({'path': p, 'filename': os.path.basename(p), 'fields': ['Image']})

    def add(self, deck, cards, tags, slides=None):
        import tagger
        slides = slides or {}
        def tg(model, fields, extra):
            return list(dict.fromkeys(tags + tagger.auto_tags(deck, model, fields) + extra + extra_tags_for(' '.join(str(v) for v in fields.values() if v))))
        def src(c):
            return f"{c['src']} · {c['page']}" if c.get('page') and c.get('src') and str(c['page']) not in str(c['src']) else c.get('src', '')
        self.call('createDeck', deck=deck)
        notes = []
        for c in cards['concept']:
            notes.append({'deckName': deck, 'modelName': CONCEPT_MODEL, 'tags': tg(CONCEPT_MODEL, {'Q': c.get('q', '') + ' ' + c.get('a', ''), 'Tests': c.get('tests'), 'Rx': c.get('rx'), 'Calc': c.get('calc'), 'Beyond': c.get('beyond'), 'Table': c['table'], 'Flow': c.get('flow'), 'Reverse': c.get('reverse'), 'Source': src(c)}, [card_id(c['q'])]),
                          'fields': {'Question': c['q'], 'Answer': c['a'], 'Explanation': c['e'], 'Table': c['table'],
                                     'Flow': c.get('flow', ''), 'Tip': c['tip'], 'Source': src(c), 'Slide': '' if slides.get(c.get('page')) else slide_text_html(c),
                                     'Rx': c.get('rx', ''), 'Tests': c.get('tests', ''), 'Calc': c.get('calc', ''), 'Beyond': c.get('beyond', ''), 'Image': '',
                                     'Reverse': c.get('reverse', ''), 'RevAns': c.get('revans', '')},
                          'options': {'allowDuplicate': False}})
            self._slide(notes[-1], c, slides); self._img(notes[-1], c)
        for c in cards['cloze']:
            notes.append({'deckName': deck, 'modelName': CLOZE_MODEL, 'tags': tg(CLOZE_MODEL, {'Q': c.get('text', ''), 'Tests': c.get('tests'), 'Rx': c.get('rx'), 'Calc': c.get('calc'), 'Source': src(c)}, [card_id(c['text'])]),
                          'fields': {'Text': c['text'], 'Extra': c['extra'], 'Source': src(c), 'Slide': '' if slides.get(c.get('page')) else slide_text_html(c),
                                     'Rx': c.get('rx', ''), 'Tests': c.get('tests', ''), 'Calc': c.get('calc', ''), 'Beyond': c.get('beyond', ''), 'Image': ''},
                          'options': {'allowDuplicate': False}})
            self._slide(notes[-1], c, slides); self._img(notes[-1], c)
        for c in cards.get('typein', []):
            notes.append({'deckName': deck, 'modelName': 'Basic (type in the answer)', 'tags': tg('Basic (type in the answer)', {}, ['TypeIn', card_id(c['q'])]),
                          'fields': {'Front': c['q'], 'Back': c['a']}, 'options': {'allowDuplicate': False}})
        for c in cards.get('pairs', []):
            notes.append({'deckName': deck, 'modelName': 'Basic (and reversed card)', 'tags': tg('Basic (and reversed card)', {}, ['TwoWay', card_id(c['term'])]),
                          'fields': {'Front': c['term'], 'Back': c['def']}, 'options': {'allowDuplicate': False}})
        added = 0
        for i in range(0, len(notes), 40):          # per-note so one bad note never blocks the rest
            try:
                res = self.call('addNotes', notes=notes[i:i + 40])
                added += sum(1 for x in res if x)
            except RuntimeError:                     # a duplicate rejects the batch: retry one by one
                for n in notes[i:i + 40]:
                    try:
                        self.call('addNote', note=n)
                        added += 1
                    except RuntimeError:
                        pass
        return added, len(notes) - added

def add_occlusions(anki, items):
    """Push image-occlusion notes; skips figures already added (tag check)."""
    added = 0
    for it in items:
        if anki.call('findNotes', query=f'tag:{it["tag"]}'):
            continue
        anki.call('createDeck', deck=it['deck'])
        anki.call('addNote', note={'deckName': it['deck'], 'modelName': 'Image Occlusion',
                  'fields': {'Occlusion': it['occlusion'], 'Header': it['header'], 'Back Extra': it['extra'], 'Comments': ''},
                  'picture': [{'path': it['png'], 'filename': it['filename'], 'fields': ['Image']}],
                  'tags': ['cardmaker', 'ImageOcclusion', it['tag']], 'options': {'allowDuplicate': False}})
        added += 1
    return added

def export_apkg(path, deck_cards, slides=None):
    """Write a ready-to-import .apkg (same design, reverse cards, diagrams, tags) when Anki is not open. Needs genanki."""
    import genanki, tagger
    slides = slides or {}
    reg = lambda s: int(hashlib.sha1(s.encode()).hexdigest()[:7], 16)
    cmod = genanki.Model(1750000011, CONCEPT_MODEL, fields=[{'name': f} for f in CONCEPT_FIELDS],
                         templates=[{'name': 'Card 1', 'qfmt': CONCEPT_FRONT, 'afmt': CONCEPT_BACK},
                                    {'name': 'Reverse', 'qfmt': REV_FRONT, 'afmt': REV_BACK}], css=style_css(CSS))
    zmod = genanki.Model(1750000012, CLOZE_MODEL, model_type=genanki.Model.CLOZE, fields=[{'name': f} for f in CLOZE_FIELDS],
                         templates=[{'name': 'Cloze', 'qfmt': CLOZE_FRONT, 'afmt': CLOZE_BACK}], css=style_css(CLOZE_CSS))
    tmod = genanki.Model(1750000013, 'Basic (type in the answer)', fields=[{'name': 'Front'}, {'name': 'Back'}],
                         templates=[{'name': 'Card 1', 'qfmt': '{{Front}}<br>{{type:Back}}', 'afmt': '{{Front}}<hr id=answer>{{type:Back}}'}], css=CSS)
    pmod = genanki.BASIC_AND_REVERSED_CARD_MODEL if hasattr(genanki, 'BASIC_AND_REVERSED_CARD_MODEL') else genanki.Model(
        1750000014, 'Basic (and reversed card)', fields=[{'name': 'Front'}, {'name': 'Back'}],
        templates=[{'name': 'Card 1', 'qfmt': '{{Front}}', 'afmt': '{{FrontSide}}<hr id=answer>{{Back}}'},
                   {'name': 'Card 2', 'qfmt': '{{Back}}', 'afmt': '{{FrontSide}}<hr id=answer>{{Front}}'}])
    media, decks = [], []
    def pic(card, field_html, key):
        p = card.get(key) if key == 'img' else (slides.get(card.get('page')) or [None])[0]
        if p and os.path.isfile(p):
            media.append(p); return f'<img src="{os.path.basename(p)}">'
        return ''
    for name, cards in deck_cards.items():
        d = genanki.Deck(reg(name), name)
        def tg(model, fields, extra=()):
            return [t.replace(' ', '_') for t in ['cardmaker', *tagger.auto_tags(name, model, fields), *extra, *extra_tags_for(' '.join(str(v) for v in fields.values() if v))]]
        for c in cards['concept']:
            src = f"{c['src']} · {c['page']}" if c.get('page') and c.get('src') else c.get('src', '')
            f = {'Question': c['q'], 'Answer': c['a'], 'Explanation': c['e'], 'Table': c['table'], 'Flow': c.get('flow', ''), 'Tip': c['tip'],
                 'Source': src, 'Slide': pic(c, '', 'slide') or slide_text_html(c), 'Rx': c.get('rx', ''), 'Tests': c.get('tests', ''), 'Calc': c.get('calc', ''),
                 'Beyond': c.get('beyond', ''), 'Image': pic(c, '', 'img'), 'Reverse': c.get('reverse', ''), 'RevAns': c.get('revans', '')}
            d.add_note(genanki.Note(model=cmod, fields=[f.get(k, '') for k in CONCEPT_FIELDS], tags=tg(CONCEPT_MODEL, f), guid=genanki.guid_for(c['q'])))
        for c in cards['cloze']:
            src = f"{c['src']} · {c['page']}" if c.get('page') and c.get('src') else c.get('src', '')
            f = {'Text': c['text'], 'Extra': c['extra'], 'Source': src, 'Slide': pic(c, '', 'slide') or slide_text_html(c), 'Rx': c.get('rx', ''), 'Tests': c.get('tests', ''),
                 'Calc': c.get('calc', ''), 'Beyond': c.get('beyond', ''), 'Image': pic(c, '', 'img')}
            d.add_note(genanki.Note(model=zmod, fields=[f.get(k, '') for k in CLOZE_FIELDS], tags=tg(CLOZE_MODEL, f), guid=genanki.guid_for(c['text'])))
        for c in cards.get('typein', []):
            d.add_note(genanki.Note(model=tmod, fields=[c['q'], c['a']], tags=tg('Basic (type in the answer)', {}, ['TypeIn']), guid=genanki.guid_for(c['q'])))
        for c in cards.get('pairs', []):
            d.add_note(genanki.Note(model=pmod, fields=[c['term'], c['def']], tags=tg('Basic (and reversed card)', {}, ['TwoWay']), guid=genanki.guid_for(c['term'])))
        decks.append(d)
    pkg = genanki.Package(decks); pkg.media_files = list(dict.fromkeys(media))
    pkg.write_to_file(path)

# ------------------------------------------------------------------ image occlusion (PDF diagrams)
OCC_SYSTEM = """You find labelled diagrams, flowcharts, timelines, maps and comparison figures in lecture pages
that a student should learn by recalling the labels. Reply with JSON only:
{"figures":[{"page":12,"title":"What the figure shows (as a short prompt)","hide":["exact label 1","exact label 2"],"note":"one-line answer key"}]}
Rules: 'page' is the number after 'p' in the page tag. Every 'hide' string must appear EXACTLY (same spelling and case)
in that page's text, be short (1-4 words: a name, stage or heading), and there must be 2-8 per figure.
Choose labels worth recalling, never long sentences. Skip pages that are plain bullet text. At most 3 figures."""

def find_label_rects(page, labels):
    """Locate each label on a PDF page. Prefers a text span equal to the label (headings);
    falls back to a substring match only when it occurs exactly once. Returns [(label, Rect)]."""
    import pymupdf
    spans = []
    for b in page.get_text('dict')['blocks']:
        for line in b.get('lines', []):
            for s in line['spans']:
                spans.append((s['text'].strip(), pymupdf.Rect(s['bbox'])))
    out = []
    for lab in labels:
        m = [r for t, r in spans if t == lab]
        if not m:
            hits = page.search_for(lab)
            m = hits if len(hits) == 1 else []
        if m:
            out.append((lab, min(m, key=lambda r: (r.y0, r.x0))))
    return out

def occlusion_string(rects, W, H, pad=2):
    return ';'.join('{{c%d::image-occlusion:rect:left=%.4f:top=%.4f:width=%.4f:height=%.4f:oi=1}}' % (
        i + 1, (r.x0 - pad) / W, (r.y0 - pad) / H, (r.width + 2 * pad) / W, (r.height + 2 * pad) / H)
        for i, (_, r) in enumerate(rects))

def find_figures(chunk, llm):
    text = '\n'.join(f'[{lab}] {t}' for lab, t in chunk)
    try:
        return parse_json(llm(OCC_SYSTEM, text[:9000], 1500)).get('figures', [])
    except (ValueError, AttributeError):
        return []

def build_occlusion_items(pdf_path, figures, deck, file_hash, img_dir):
    """Verify labels on the real page, render a PNG, return items ready for Anki."""
    import pymupdf
    doc = pymupdf.open(str(pdf_path)); items = []
    try:
        return _occlusion_items(doc, pymupdf, figures, deck, file_hash, img_dir)
    finally:
        doc.close()

def _occlusion_items(doc, pymupdf, figures, deck, file_hash, img_dir):
    items = []
    Path(img_dir).mkdir(parents=True, exist_ok=True)
    for f in figures:
        try:
            pg = int(f['page']); page = doc[pg - 1]
        except (KeyError, ValueError, IndexError, TypeError):
            continue
        rects = find_label_rects(page, [str(x) for x in f.get('hide', [])])
        if len(rects) < 2:
            continue
        fn = f'cm_{file_hash[:8]}_p{pg}.png'
        path = Path(img_dir) / fn
        if not path.exists():
            page.get_pixmap(matrix=pymupdf.Matrix(2, 2)).save(str(path))
        items.append({'deck': deck, 'tag': f'cm_occ_{file_hash[:8]}_p{pg}', 'png': str(path), 'filename': fn,
                      'header': safe_html(f.get('title', 'Label the figure')),
                      'extra': safe_html(f.get('note', '')),
                      'occlusion': occlusion_string(rects, page.rect.width, page.rect.height)})
    return items

def render_slides(pdf_path, pages, file_hash, img_dir):
    """Render the given 1-based PDF pages to small JPEGs. Returns {page: (path, filename)}."""
    import pymupdf
    Path(img_dir).mkdir(parents=True, exist_ok=True)
    out = {}
    with pymupdf.open(str(pdf_path)) as doc:
        for key in sorted(set(pages), key=str):
            m = re.fullmatch(r'p?\s*(\d+)', str(key).strip(), re.I)      # 12, '12' or the label 'p12'
            if not m:
                continue                                                # 's14', 'b3' or other labels: no PDF page to draw
            pg = int(m.group(1))
            if not 1 <= pg <= len(doc):
                continue
            fn = f'cm_slide_{file_hash[:8]}_p{pg}.jpg'
            path = Path(img_dir) / fn
            if not path.exists():
                doc[pg - 1].get_pixmap(matrix=pymupdf.Matrix(1.6, 1.6)).save(str(path), jpg_quality=72)
            out[key] = (str(path), fn)
    return out

# ------------------------------------------------------------------ pipeline
def cached(key_parts, fn, ok=lambda v: True):
    CACHE.mkdir(exist_ok=True)
    f = CACHE / (hashlib.sha1('|'.join(key_parts).encode()).hexdigest() + '.json')
    if f.exists():
        return json.loads(f.read_text(encoding='utf-8'))
    val = fn()
    if not ok(val):                      # do not remember failures: they must be retried next time
        return val
    f.write_text(json.dumps(val, ensure_ascii=False), encoding='utf-8')
    return val

UNIT_WORDS = {
    'Surgery': 'surgery surgical operative incision wound suture hernia appendectomy laparotomy anaesthesia anesthesia theatre trauma burns fracture postoperative preoperative stoma bowel obstruction thyroidectomy mastectomy',
    'Internal Medicine': 'medicine hypertension diabetes nephrology renal hepatitis cirrhosis pneumonia asthma copd anaemia leukaemia thyroid endocrine cardiology arrhythmia gastroenterology rheumatology',
    'Paediatrics': 'paediatric pediatric child children infant neonate neonatal newborn immunisation vaccination growth milestone kwashiorkor marasmus bronchiolitis',
    'Psychiatry': 'psychiatry psychiatric schizophrenia depression bipolar anxiety psychosis mental delusion hallucination antipsychotic suicide mood',
    'Obstetrics and Gynaecology': 'obstetric obstetrics gynaecology gynecology pregnancy antenatal labour postpartum uterus cervix ovarian menstrual contraception fibroid miscarriage placenta caesarean',
}
FOLDER_HINTS = {'surg': 'Surgery', 'medic': 'Internal Medicine', 'paed': 'Paediatrics', 'peds': 'Paediatrics', 'psych': 'Psychiatry',
                'obs': 'Obstetrics and Gynaecology', 'gyn': 'Obstetrics and Gynaecology', 'o&g': 'Obstetrics and Gynaecology'}

def auto_deck(path, root='Year 4::Semester 1'):
    """Pick the unit deck for a lecture file: from its folder or name first, otherwise from the words in the notes."""
    low = str(path).lower()
    for k, unit in FOLDER_HINTS.items():
        if k in low: return f'{root}::{unit}'
    try:
        text = ' '.join(t for _, t in read_units(path, None, False)[:12]).lower()
    except BaseException:
        text = ''
    score = {u: sum(text.count(w) for w in ws.split()) for u, ws in UNIT_WORDS.items()}
    unit, best = max(score.items(), key=lambda kv: kv[1])
    return f'{root}::{unit}' if best >= 3 else f'{root}::New lectures'

def run(path, deck_root, llm, model_id, anki=None, apkg=None, dry_run=False, max_chunks=None, log=print, occlusion=False, slides=False, numbered=False, workers=6, flat=False):
    workers = max(workers, min(12, 4 * getattr(llm, 'n_keys', 1))) if llm is not None else 8      # more keys = more jobs at once
    title = clean_title(Path(path).stem)
    occ_items = []
    is_pdf = Path(path).suffix.lower() == '.pdf'
    file_hash = hashlib.sha1(Path(path).read_bytes()).hexdigest() if ((occlusion or slides) and is_pdf) else ''
    units = read_units(path, log)
    if not units:
        raise SystemExit('No readable text found (empty file?).')
    log(f'Read {len(units)} pages/slides from "{title}"')
    turbo = bool(CONFIG.get('turbo')) and llm is not None      # turbo: few big AI jobs, local recall cards, no outline call
    outline = [(title, 0, len(units))] if (llm is None or turbo or len(units) <= OUTLINE_MIN_UNITS) else cached([model_id, 'outline', title, str(len(units)), units[0][1][:200]],
                     lambda: make_outline(units, llm, title))
    log('Topics: ' + '; '.join(f'{i}. {n} ({e - s} units)' for i, (n, s, e) in enumerate(outline, 1)))
    tasks = []                                    # (deck, topic name, chunk, hash)
    for ti, (name, s0, e0) in enumerate(outline, 1):
        deck = f'{deck_root}::' + (f'{ti} ' if numbered else '') + re.sub(r'[:]+', ' -', name)
        for chunk in chunk_units(units[s0:e0], 12000 if turbo else 6000):
            if max_chunks is not None and len(tasks) >= max_chunks:
                break
            tasks.append((deck, name, chunk, hashlib.sha1(''.join(t for _, t in chunk).encode()).hexdigest()))
    empty = {'cards': {'concept': [], 'cloze': []}, 'vis': [], 'rec': {'typein': [], 'pairs': []}, 'occ': []}
    futs = {}
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for i, (deck, name, chunk, h) in enumerate(tasks):
            if llm is None:
                futs[(i, 'cards')] = ex.submit(fast_cards, chunk, name); futs[(i, 'rec')] = ex.submit(fast_recall, chunk); continue
            futs[(i, 'cards')] = ex.submit(cached, [model_id, 'cards5', h], lambda c=chunk, n=name: generate_cards(c, n, llm),
                                           lambda v: bool(v['concept']) and bool(v['cloze']))
            if turbo: futs[(i, 'rec')] = ex.submit(fast_recall, chunk)
            else: futs[(i, 'rec')] = ex.submit(cached, [model_id, 'rec1', h], lambda c=chunk, n=name: generate_recall(c, n, llm),
                                         lambda v: bool(v['typein'] or v['pairs']))
            if occlusion and is_pdf:
                futs[(i, 'occ')] = ex.submit(cached, [model_id, 'occ', h], lambda c=chunk: find_figures(c, llm))
        total, finished = len(futs), 0
        log(f'  Working on {len(tasks)} chunks ({total} AI jobs, {workers} at a time)...')
        for f in as_completed(list(futs.values())):
            finished += 1
            if finished % 5 == 0 or finished == total:
                log(f'  ... {finished}/{total} AI jobs finished')
    def got(i, kind):
        if kind == 'cards' and llm is not None:           # never leave a chunk empty: local cards fill in if the AI failed
            try: return futs[(i, kind)].result()
            except SystemExit as e:
                if 'rejected the key' in str(e): raise
                log(f'  (AI failed on part {i + 1}: {str(e)[:60]}; made it without AI)')
            except Exception as e: log(f'  (AI failed on part {i + 1}: {type(e).__name__}; made it without AI)')
            try: return fast_cards(tasks[i][2], tasks[i][1])
            except Exception: return empty[kind]
        try:
            return futs[(i, kind)].result()
        except SystemExit as e:
            if 'rejected the key' in str(e): raise
            log(f'  (a {kind} job failed: {e})')
        except Exception as e:
            log(f'  (a {kind} job failed: {type(e).__name__})')
        return empty[kind]
    by_deck = {}
    for i, (deck, name, chunk, h) in enumerate(tasks):
        cards, visuals, rec = got(i, 'cards'), [], got(i, 'rec')
        tgt = by_deck.setdefault(deck, {'concept': [], 'cloze': [], 'typein': [], 'pairs': []})
        lab = {int(re.sub(r'\D', '', l) or 0): l for l, _ in units}
        ptext = {l: t for l, t in units}
        for cc in cards['concept'] + cards['cloze']:            # exact place in the lecture file
            cc['src'] = title
            pg = cc.get('page')
            cc['page'] = lab.get(int(pg), '') if isinstance(pg, int) or str(pg).isdigit() else (pg or chunk_label(chunk))
            cc['stext'] = ptext.get(cc['page'], '')
        tgt['concept'] += cards['concept'] + visuals; tgt['cloze'] += cards['cloze']
        tgt['typein'] += rec['typein'][:2]; tgt['pairs'] += rec['pairs'][:3]
        log(f'  {deck}  [{chunk_label(chunk)}]  +{len(cards["concept"])} concept +{len(cards["cloze"])} cloze '
            f'+{len(visuals)} table/flow +{len(rec["typein"])} type-in +{len(rec["pairs"])} two-way')
        if occlusion and is_pdf:
            items = build_occlusion_items(path, got(i, 'occ'), deck, file_hash, CACHE / 'img')
            occ_items += items
            if items:
                log(f'    + {len(items)} diagram card(s) to label')
    for cs in by_deck.values():                                           # layers the student switched off
        if not CONFIG.get('concept', True): cs['concept'] = []
        if not CONFIG.get('cloze', True): cs['cloze'] = []
        if not CONFIG.get('recall', True): cs['typein'] = []; cs['pairs'] = []
    out_json = HERE / f'{title}.cards.json'
    out_json.write_text(json.dumps(by_deck, ensure_ascii=False, indent=1), encoding='utf-8')
    log(f'Saved preview: {out_json}')
    if dry_run:
        return by_deck
    def write_file(target):
        slide_map = {}
        if slides and is_pdf:
            need = [c['page'] for cs in by_deck.values() for c in cs['concept'] + cs['cloze'] if c.get('page')]
            slide_map = render_slides(path, need, file_hash, CACHE / 'img')
        export_apkg(target, by_deck, slide_map); log(f'Wrote {target}  (double-click it, or Anki: File > Import)')
    if apkg:
        write_file(apkg)
    elif anki and (anki.ready() or (CONFIG.get('auto_start_anki', True) and anki.start(log))):
        anki.ensure_models()
        slide_map = {}
        if slides and is_pdf:
            need = [c['page'] for cs in by_deck.values() for c in cs['concept'] + cs['cloze'] if c.get('page')]
            slide_map = render_slides(path, need, file_hash, CACHE / 'img')
            log(f'  Rendered {len(slide_map)} slide pictures for the card backs')
        tot_add = tot_skip = 0
        for deck, cards in by_deck.items():
            a, skipped = anki.add(deck, cards, ['cardmaker'], slide_map)
            tot_add += a; tot_skip += skipped
            log(f'  Anki <- {deck}: {a} added, {skipped} skipped (duplicates)')
        if tot_skip and not tot_add:
            log(f'WARNING: NO NEW CARDS ADDED. Anki already has all {tot_skip} of these cards (made from this file earlier), so it skipped them. '
                f'Find them in Anki by searching the file name, or delete the old cards first and run again.')
        elif tot_skip:
            log(f'Note: {tot_skip} card(s) were skipped because Anki already has them; {tot_add} new card(s) were added.')
        if occ_items:
            log(f'  Anki <- {add_occlusions(anki, occ_items)} diagram card(s) added')
        if flat:
            try:
                ids = anki.call('findCards', query=f'"deck:{deck_root}::*"')
                if ids: anki.call('changeDeck', cards=ids, deck=deck_root)
                for d in sorted(by_deck, key=len, reverse=True):
                    if not anki.call('findCards', query=f'"deck:{d}"'): anki.call('deleteDecks', decks=[d], cardsToo=True)
                log(f'  Cards are in "{deck_root}"; the topic is kept in each card\'s tags.')
            except Exception as e:
                log(f'  (could not tidy sub-decks: {e})')
    else:
        out = HERE / 'output'; out.mkdir(exist_ok=True)
        log('Anki is not open, so the cards are saved as a file you can import later.')
        target = str(out / ((re.sub(r'[^\w -]+', '', title).strip() or 'cards') + '.apkg'))
        write_file(target)
        if CONFIG.get('open_apkg', True) and sys.platform == 'win32':
            try: os.startfile(target); log('Opening the file so Anki imports it.')
            except Exception: pass
    return by_deck

def main(argv=None):
    ap = argparse.ArgumentParser(description='Notes -> Anki cards using an AI API')
    sub = ap.add_subparsers(dest='cmd', required=True)
    m = sub.add_parser('make', help='make cards from a file')
    m.add_argument('file'); m.add_argument('--deck', default='auto', help='a deck name, or "auto" (default) to pick the unit from the file')
    m.add_argument('--provider', default='nvidia', choices=list(PROVIDERS)); m.add_argument('--model')
    m.add_argument('--apkg', help='write an .apkg file instead of pushing to Anki')
    m.add_argument('--dry-run', action='store_true', help='generate and save a preview only')
    m.add_argument('--max-chunks', type=int, help='limit AI calls (cheap test run)')
    m.add_argument('--workers', type=int, default=6, help='AI jobs run at the same time (default 6)')
    m.add_argument('--slides', action='store_true', help='PDF only: show the original slide picture on the back of cards')
    m.add_argument('--diagrams', action='store_true', help='PDF only: also make image-labelling cards for diagrams')
    ml = sub.add_parser('models', help='list models your provider currently offers')
    ml.add_argument('--provider', default='nvidia', choices=list(PROVIDERS))
    c = sub.add_parser('check', help='test the API key and AnkiConnect')
    c.add_argument('--provider', default='nvidia', choices=list(PROVIDERS)); c.add_argument('--model')
    a = ap.parse_args(argv)
    load_env()
    base, key, model = provider_config(a.provider, getattr(a, 'model', None))
    if a.cmd == 'models':
        req = urllib.request.Request(base + '/models', headers={'Authorization': 'Bearer ' + key, 'User-Agent': 'cardmaker/1.0'})
        for mid in sorted(m['id'] for m in json.load(urllib.request.urlopen(req, timeout=60))['data']):
            print(mid)
        return
    llm = build_llm(a.provider, base, key, model)
    if a.cmd == 'check':
        print('Anki:', 'connected' if AnkiConnect().ready() else 'NOT reachable (open Anki)')
        print('AI reply:', llm('Reply with the single word OK.', 'ping', 10).strip()[:40]); return
    deck = auto_deck(a.file) if a.deck.strip().lower() in ('', 'auto') else a.deck
    print('Deck:', deck)
    run(a.file, deck, llm, f'{a.provider}:{model}', AnkiConnect(), a.apkg, a.dry_run, a.max_chunks, occlusion=a.diagrams, slides=a.slides, workers=a.workers, flat=True)

if __name__ == '__main__':
    main()
