import json, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cardmaker as cm

GOOD = {"concept": [{"q": "A child has Hb <70 g/L and is stable. Transfuse?", "a": "Yes, below 70.", "e": "Restrictive threshold.",
                     "table": {"headers": ["Hb", "Action"], "rows": [["<70", "Transfuse"], ["70-80"]]}, "tip": "One unit at a time."},
                    {"q": "", "a": "bad card with no question"}],
        "cloze": [{"text": "Threshold is {{c1::70}} g/L.", "extra": "TRICC"}, {"text": "no cloze here"}]}

class FakeLLM:
    def __init__(self): self.calls = 0
    def __call__(self, system, user, max_tokens=0):
        self.calls += 1
        if 'quick-recall items' in system:
            return json.dumps({'typein': [{'q': 'Drug for X?', 'a': 'Ceftriaxone'}, {'q': 'too long', 'a': 'a b c d e f g'}],
                               'pairs': [{'term': 'SAAG', 'def': 'Serum-ascites albumin gradient'}]})
        if 'visual revision aids' in system:
            return json.dumps({'tables': [{'title': 'T', 'headers': ['a', 'b'], 'rows': [['1', '2']], 'page': 1}], 'flows': []})
        if 'labelled diagrams' in system:
            return json.dumps({"figures": [{"page": 1, "title": "Name the phases", "hide": ["Alpha", "Beta", "Gamma", "Missing"], "note": "A,B,G"},
                                           {"page": 1, "title": "one label only", "hide": ["Alpha"], "note": ""}]})
        if 'organise medical lecture notes' in system:
            return '```json\n{"topics":[{"name":"First","start":1,"end":2},{"name":"Second","start":3,"end":3}]}\n```'
        return 'Sure! ' + json.dumps(GOOD)

class FakeAnki:
    def __init__(self): self.added = []
    def ready(self): return True
    def ensure_models(self): pass
    def add(self, deck, cards, tags, slides=None):
        self.added.append((deck, len(cards['concept']), len(cards['cloze']))); return len(cards['concept']) + len(cards['cloze']), 0

class Tests(unittest.TestCase):

    def test_parse_json_tolerates_newlines_and_trailing_commas(self):
        raw = '```json\n{"concept": [{"q": "a\nb", "a": "x",},]}\n```'
        self.assertEqual(cm.parse_json(raw)['concept'][0]['a'], 'x')
    def test_safe_html_keeps_less_than(self):
        self.assertEqual(cm.safe_html('SSI <2% and <b>bold</b>'), 'SSI &lt;2% and <b>bold</b>')
    def test_parse_json_fenced_and_chatty(self):
        self.assertEqual(cm.parse_json('Here:\n```json\n{"a": 1}\n```'), {"a": 1})
        with self.assertRaises(ValueError): cm.parse_json('no json at all')
    def test_validate_drops_bad_cards_and_pads_table(self):
        v = cm.validate_cards(GOOD, 'p1')
        self.assertEqual((len(v['concept']), len(v['cloze'])), (1, 1))
        self.assertIn('&lt;70', v['concept'][0]['table'])
        self.assertEqual(v['concept'][0]['table'].count('<td>'), 4)   # short row padded
    def test_chunking_respects_budget_and_order(self):
        units = [(f'p{i}', 'x' * 100) for i in range(1, 11)]
        chunks = cm.chunk_units(units, budget=350)
        self.assertEqual(sum(len(c) for c in chunks), 10)
        self.assertEqual(cm.chunk_label(chunks[0]), 'p1-p3')
    def test_outline_falls_back_on_bad_reply(self):
        units = [('p1', 'a' * 30), ('p2', 'b' * 30)]
        out = cm.make_outline(units, lambda s, u, m=0: 'garbage', 'My Notes')
        self.assertEqual(out, [('My Notes', 0, 2)])
    def test_card_id_stable_and_whitespace_insensitive(self):
        self.assertEqual(cm.card_id('What  is X?'), cm.card_id('what is x'))
    def test_reads_text_and_full_pipeline_with_caching(self):
        import cardmaker as _cm; _cm.OUTLINE_MIN_UNITS = 0; _cm.CONFIG.update(turbo=False, recall=True)
        with tempfile.TemporaryDirectory() as d:
            cm.CACHE = Path(d) / 'cache'; cm.HERE = Path(d)
            f = Path(d) / 'notes.txt'
            f.write_text('Para one about transfusion thresholds in children.\n\nPara two about platelets.\n\nPara three about FFP use.', encoding='utf-8')
            llm, anki = FakeLLM(), FakeAnki()
            cm.run(str(f), 'Year 4::Test', llm, 'fake:m', anki, log=lambda *_: None)
            first = llm.calls
            self.assertEqual([a[0] for a in anki.added], ['Year 4::Test::First', 'Year 4::Test::Second'])
            llm2 = FakeLLM(); cm.run(str(f), 'Year 4::Test', llm2, 'fake:m', FakeAnki(), log=lambda *_: None)
            self.assertEqual(llm2.calls, 0, 'second run must come from cache (no API cost)')
            self.assertGreater(first, 0)
    def _pdf(self, d):
        import pymupdf
        doc = pymupdf.open(); p = doc.new_page()
        for i, w in enumerate(['Alpha', 'Beta', 'Gamma']):
            p.insert_text((72, 100 + i * 60), w, fontsize=20)
        p.insert_text((72, 400), 'Alpha is mentioned again in this long body sentence about Alpha things.', fontsize=10)
        f = Path(d) / 'fig.pdf'; doc.save(str(f)); return f
    def test_find_label_rects_prefers_heading_spans_and_skips_missing(self):
        import pymupdf
        with tempfile.TemporaryDirectory() as d:
            doc = pymupdf.open(str(self._pdf(d))); page = doc[0]
            got = dict(cm.find_label_rects(page, ['Alpha', 'Beta', 'Missing']))
            self.assertEqual(set(got), {'Alpha', 'Beta'})
            self.assertLess(got['Alpha'].y0, 150)          # the heading, not the body mention at y=400
            s = cm.occlusion_string([('a', got['Alpha'])], page.rect.width, page.rect.height)
            self.assertTrue(s.startswith('{{c1::image-occlusion:rect:left=') and s.endswith(':oi=1}}'))
            doc.close()
    def test_occlusion_items_need_two_verified_labels(self):
        with tempfile.TemporaryDirectory() as d:
            figs = cm.find_figures([('p1', 'x')], FakeLLM())
            items = cm.build_occlusion_items(self._pdf(d), figs, 'Deck', 'abcdef123456', Path(d) / 'img')
            self.assertEqual(len(items), 1)                # 2nd figure has <2 labels, 'Missing' is dropped
            self.assertEqual(items[0]['occlusion'].count('image-occlusion'), 3)
            self.assertTrue(Path(items[0]['png']).exists())
    def test_page_tags_are_validated_against_the_chunk(self):
        data = {'concept': [{'q': 'Q1', 'a': 'A', 'page': 'p14'}, {'q': 'Q2', 'a': 'A', 'page': 99}, {'q': 'Q3', 'a': 'A'}],
                'cloze': [{'text': 'x {{c1::y}}', 'page': 's15'}]}
        v = cm.validate_cards(data, 'p14-p15', {14, 15})
        self.assertEqual([c['page'] for c in v['concept']], [14, None, None])
        self.assertEqual(v['cloze'][0]['page'], 15)
    def test_render_slides_makes_small_images_and_skips_bad_pages(self):
        with tempfile.TemporaryDirectory() as d:
            out = cm.render_slides(self._pdf(d), [1, 1, 7, 0], 'abcdef123456', Path(d) / 'img')
            self.assertEqual(list(out), [1])
            self.assertTrue(Path(out[1][0]).exists() and out[1][1].endswith('.jpg'))
            self.assertLess(Path(out[1][0]).stat().st_size, 400_000)
    def test_slide_is_attached_only_when_page_known(self):
        n1, n2 = {}, {}
        cm.AnkiConnect._slide(n1, {'page': 3}, {3: ('/x/a.jpg', 'a.jpg')})
        cm.AnkiConnect._slide(n2, {'page': None}, {3: ('/x/a.jpg', 'a.jpg')})
        self.assertEqual(n1['picture'][0]['fields'], ['Slide']); self.assertNotIn('picture', n2)
    def test_llm_switches_to_backup_model_when_first_hangs(self):
        import http.server, threading, time as _t
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_POST(self):
                req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                if req['model'] == 'slow':
                    _t.sleep(3); return                       # never answers within wait=1
                self.send_response(200); self.send_header('Content-Type', 'text/event-stream'); self.end_headers()
                for piece in ('Hel', 'lo'):
                    self.wfile.write(('data: ' + json.dumps({'choices': [{'delta': {'content': piece}}]}) + '\n\n').encode())
                self.wfile.write(b'data: [DONE]\n\n')
        srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            msgs = []
            llm = cm.make_llm(f'http://127.0.0.1:{srv.server_port}', 'k', 'slow', retries=1, pause=0,
                              fallbacks=['fast'], log=msgs.append, wait=1)
            self.assertEqual(llm('s', 'u'), 'Hello')
            self.assertTrue(any('backup model fast' in m for m in msgs))
        finally:
            srv.shutdown()
    def test_clean_title_fixes_mojibake_and_site_suffix(self):
        t = cm.clean_title('Pneumonia â€” Year 4 Internal Medicine Notes _ Ompath Study')
        self.assertEqual(t, 'Pneumonia')
        self.assertEqual(cm.clean_title('hemat paeds (1)'), 'hemat paeds (1)')
    def test_cloze_top_up_when_model_returns_none(self):
        calls = []
        def llm(system, user, max_tokens=0):
            calls.append(system[:20])
            if 'fill-in-the-blank' in system:
                return json.dumps({'cloze': [{'text': 'Dose {{c1::10}} mL/kg', 'extra': 'x', 'page': 1}]})
            return json.dumps({'concept': [{'q': 'Q?', 'a': 'A', 'page': 1}], 'cloze': []})
        c = cm.generate_cards([('p1', 'some notes text ' * 5)], 'T', llm)
        self.assertEqual((len(c['concept']), len(c['cloze'])), (1, 1)); self.assertEqual(len(calls), 2)
    def test_summary_pass_makes_table_and_flow_cards(self):
        reply = {'tables': [{'title': 'SBP criteria', 'headers': ['Grade', 'Rule'], 'rows': [['Mild', 'stable'], ['Severe', 'shock']], 'page': 2},
                            {'title': 'bad table', 'headers': [], 'rows': []}],
                 'flows': [{'title': 'Paracentesis steps', 'steps': ['Tap', 'Count PMN', 'Treat'], 'page': 99}, {'title': 'one step', 'steps': ['x']}]}
        out = cm.generate_summaries([('p1', 'a' * 40), ('p2', 'b' * 40)], 'T', lambda s, u, m=0: json.dumps(reply))
        self.assertEqual(len(out), 2)
        self.assertIn('<table>', out[0]['table']); self.assertEqual(out[0]['page'], 2)
        self.assertIn('class="step"', out[1]['flow']); self.assertIsNone(out[1]['page'])   # page 99 not in chunk
        self.assertEqual(cm.generate_summaries([('p1', 'a' * 40)], 'T', lambda s, u, m=0: 'nonsense'), [])
    def test_salvage_rescues_good_items_from_broken_json(self):
        raw = '{"concept":[{"q":"Q1","a":"A1"},{"q" "broken"},{"q":"Q3","a":"A3 with } brace"}]}'
        got = cm.salvage_objects(raw, 'concept')
        self.assertEqual([g['q'] for g in got], ['Q1', 'Q3'])
    def test_normalise_cloze_fixes_model_brace_mistakes(self):
        self.assertEqual(cm.normalise_cloze('a &lt;c1::x&gt; b <c2::y> c {c3::z}'), 'a {{c1::x}} b {{c2::y}} c {{c3::z}}')
        self.assertEqual(cm.normalise_cloze('ok {{c1::fine}}'), 'ok {{c1::fine}}')
    def test_empty_results_are_not_cached(self):
        with tempfile.TemporaryDirectory() as d:
            cm.CACHE = Path(d) / 'c'; n = []
            cm.cached(['k'], lambda: n.append(1) or {'concept': []}, ok=lambda v: bool(v['concept']))
            cm.cached(['k'], lambda: n.append(1) or {'concept': [1]}, ok=lambda v: bool(v['concept']))
            cm.cached(['k'], lambda: n.append(1) or {'concept': [2]}, ok=lambda v: bool(v['concept']))
            self.assertEqual(len(n), 2)            # empty retried; good result cached
    def test_recall_makes_typein_and_two_way_cards_and_drops_bad_ones(self):
        out = cm.generate_recall([('p1', 'x' * 40)], 'T', FakeLLM())
        self.assertEqual([t['a'] for t in out['typein']], ['Ceftriaxone'])       # 7-word answer rejected
        self.assertEqual(out['pairs'][0]['term'], 'SAAG')
    def test_jobs_run_in_parallel_and_results_keep_order(self):
        import time as _t
        with tempfile.TemporaryDirectory() as d:
            cm.CACHE = Path(d) / 'cache'; cm.HERE = Path(d)
            f = Path(d) / 'n.txt'
            f.write_text('\n\n'.join(f'Topic paragraph {i} ' + 'word ' * 400 for i in range(6)), encoding='utf-8')
            def slow(system, user, max_tokens=0):
                _t.sleep(0.4); return FakeLLM()(system, user, max_tokens)
            anki = FakeAnki(); t0 = _t.time()
            cm.run(str(f), 'Year 4::P', slow, 'fake:p', anki, log=lambda *_: None, workers=8)
            self.assertLess(_t.time() - t0, 6.0)             # 6 chunks x 3 jobs x 0.4 s would be >7 s serially
            self.assertEqual([a[0] for a in anki.added], sorted({a[0] for a in anki.added}, key=[a[0] for a in anki.added].index))
    def test_missing_key_exits_cleanly(self):
        import os
        os.environ.pop('GROQ_API_KEY', None)
        with self.assertRaises(SystemExit): cm.provider_config('groq')

if __name__ == '__main__':
    unittest.main()


class TestTagger(unittest.TestCase):
    def test_auto_tags(self):
        import tagger
        tg = tagger.auto_tags('Year 4::Semester 1::Surgery::3 Fluids', 'CardMaker Concept', {'Rx': 'x', 'Reverse': 'y', 'Source': 'Semester 1.pdf · p45'})
        for want in ('Unit::Surgery', 'Topic::Surgery::Fluids', 'Type::Concept', 'Skill::Treatment', 'Review::TwoDirections', 'Lecture::Semester_1_pdf::p45'):
            self.assertIn(want, tg)


class TestKeysAndApkg(unittest.TestCase):
    def test_key_rotation(self):
        import threading, http.server, json as j
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_POST(self):
                auth = self.headers.get('Authorization', '')
                if 'bad' in auth: self.send_response(401); self.end_headers(); return
                if 'limited' in auth: self.send_response(429); self.end_headers(); return
                self.send_response(200); self.send_header('Content-Type', 'text/event-stream'); self.end_headers()
                self.wfile.write(b'data: ' + j.dumps({'choices': [{'delta': {'content': 'OK'}}]}).encode() + b'\n\ndata: [DONE]\n\n')
        srv = http.server.HTTPServer(('127.0.0.1', 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
        llm = cm.make_llm(f'http://127.0.0.1:{srv.server_port}', ['bad', 'limited', 'good'], 'm', retries=1, log=lambda *_: None)
        self.assertEqual(llm('s', 'u'), 'OK'); srv.shutdown()
        self.assertEqual(llm.n_keys, 3)
    def test_provider_keys_split(self):
        import os
        os.environ['GROQ_API_KEY'] = 'a, b;c'; os.environ['GROQ_API_KEY_2'] = 'd'
        self.assertEqual(cm.provider_keys('groq'), ['a', 'b', 'c', 'd']); os.environ.pop('GROQ_API_KEY'); os.environ.pop('GROQ_API_KEY_2')
    def test_tap_steps_in_engine_cards(self):
        import tempfile, zipfile, sqlite3
        v = cm.validate_cards({'concept': [{'q': 'Child in shock: what do you do?', 'a': 'Fluids', 'points': ['p1', 'p2'],
                                            'flow': ['Recognise shock', 'Oxygen and access', 'Bolus', 'Reassess']}], 'cloze': []}, 'f.pdf')
        q = v['concept'][0]['q']
        self.assertIn('class="stpo"', q); self.assertIn('Put the 4 steps in order', q); self.assertNotIn('key facts', q)
        self.assertEqual(q.count('<div class="stp"'), 4)
        data = {'Year 4::Semester 1::Paediatrics::1 Shock': {'concept': v['concept'], 'cloze': [], 'typein': [], 'pairs': []}}
        out = Path(tempfile.mkdtemp()) / 'y.apkg'; cm.export_apkg(str(out), data)
        d = tempfile.mkdtemp(); zipfile.ZipFile(out).extractall(d)
        db = sqlite3.connect(str(Path(d) / 'collection.anki2'))
        flds = ' '.join(r[0] for r in db.execute('select flds from notes'))
        self.assertIn('stpo', flds)
    def test_render_slides_accepts_page_labels(self):
        import tempfile, pymupdf
        d = Path(tempfile.mkdtemp()); pdf = d / 'a.pdf'
        doc = pymupdf.open()
        for i in range(3): doc.new_page().insert_text((72, 72), f'page {i + 1}')
        doc.save(str(pdf)); doc.close()
        out = cm.render_slides(str(pdf), ['p2', 3, 's5', 'b1', 'p99', '1'], 'abcdef012345', d / 'img')
        self.assertEqual(sorted(out, key=str), sorted(['p2', 3, '1'], key=str))
        self.assertTrue(Path(out['p2'][0]).exists())
    def test_auto_deck(self):
        import tempfile
        d = Path(tempfile.mkdtemp())
        (d / 'x.txt').write_text('The uterus and cervix in pregnancy. Antenatal care, labour and postpartum haemorrhage after caesarean. Placenta praevia.')
        self.assertEqual(cm.auto_deck(str(d / 'x.txt')), 'Year 4::Semester 1::Obstetrics and Gynaecology')
        self.assertEqual(cm.auto_deck(r'C:\\x\\Y4 Paediatrics\\GROWTH.pdf'), 'Year 4::Semester 1::Paediatrics')
        (d / 'y.txt').write_text('Nothing medical here at all.')
        self.assertEqual(cm.auto_deck(str(d / 'y.txt')), 'Year 4::Semester 1::New lectures')
    def test_apkg_fallback(self):
        import tempfile, zipfile
        data = {'Year 4::Semester 1::Surgery::3 Fluids': {'concept': [{'q': 'Q?', 'a': 'A', 'e': '<ul><li>x</li></ul>', 'table': '', 'flow': '', 'tip': '', 'src': 'file.pdf', 'page': 'p3', 'rx': '<ul><li>r</li></ul>', 'reverse': '<ul><li>clue</li></ul>', 'revans': 'Name'}],
                'cloze': [{'text': 'A {{c1::b}}', 'extra': '', 'src': 'file.pdf', 'page': 'p3'}], 'typein': [{'q': 'T?', 'a': 'ans'}], 'pairs': [{'term': 't', 'def': 'd'}]}}
        out = Path(tempfile.mkdtemp()) / 'x.apkg'; cm.export_apkg(str(out), data)
        self.assertTrue(out.exists() and zipfile.is_zipfile(out))


class TestMultiProvider(unittest.TestCase):
    def test_detect_provider(self):
        import cardmaker as cm
        self.assertEqual(cm.detect_provider('gsk_abc'), 'groq')
        self.assertEqual(cm.detect_provider('AIzaSyX'), 'gemini')
        self.assertEqual(cm.detect_provider('nvapi-xyz'), 'nvidia')
        self.assertEqual(cm.detect_provider('sk-or-v1-x'), 'openrouter')
        self.assertIsNone(cm.detect_provider('whatever'))

    def test_auto_llm_fails_over(self):
        import cardmaker as cm, os
        old = {k: os.environ.get(k) for k in ('GROQ_API_KEY', 'GEMINI_API_KEY', 'NVIDIA_API_KEY', 'OPENAI_API_KEY', 'OPENROUTER_API_KEY')}
        for k in old: os.environ.pop(k, None)
        os.environ['GROQ_API_KEY'] = 'gsk_a,gsk_b'; os.environ['GEMINI_API_KEY'] = 'AIza1'
        orig = cm.build_llm
        calls = []
        def fake(name, base, key, model, log=print):
            def f(s, u, m=4096):
                calls.append(name)
                if name == 'groq': raise RuntimeError('quota')
                return 'ok from ' + name
            return f
        cm.build_llm = fake
        orig_mk = cm.make_llm
        cm.make_llm = lambda base, key, model, **kw: fake(next(n for n, v in cm.PROVIDERS.items() if v[0] == base), base, key, model)
        try:
            llm = cm.auto_llm(log=lambda *a: None)
            self.assertEqual(llm('s', 'u'), 'ok from gemini')
            self.assertEqual(calls, ['groq', 'gemini'])
        finally:
            cm.build_llm = orig; cm.make_llm = orig_mk
            for k, v in old.items():
                os.environ.pop(k, None)
                if v is not None: os.environ[k] = v


class TestFastMode(unittest.TestCase):
    def test_fast_cards_need_no_ai(self):
        import cardmaker as cm
        t = ("Sleeve gastrectomy is first-line for BMI of 40 kg/m2 or more in most centres.\nCleft lip: failure of fusion of the maxillary and medial nasal processes at weeks 4-7.\n"
             "Palivizumab is given to infants born before 29 weeks in the RSV season.\nHAV vaccine: two doses IM, second dose 6-12 months after the first dose.")
        r = cm.fast_cards([('p1', t)], 'Test')
        self.assertEqual(len(r['concept']), 1)
        self.assertTrue(r['cloze'] and r['cloze'][0]['text'].count('{{c') >= 3)


class TestConfig(unittest.TestCase):
    def test_tags_prompt_css(self):
        import cardmaker as cm
        old = dict(cm.CONFIG)
        try:
            cm.CONFIG.update(extra_tags='MyTag, Exam Prep', tag_rules='warfarin = Anticoag\nsepsis=Emergency', extra_prompt='Use British spelling', custom_css='.card{color:red}')
            t = cm.extra_tags_for('Patient on Warfarin with INR 8')
            self.assertIn('MyTag', t); self.assertIn('Exam_Prep', t); self.assertIn('Anticoag', t); self.assertNotIn('Emergency', t)
            self.assertIn('British spelling', cm.extra_instructions())
            self.assertIn('/*custom*/.card{color:red}', cm.style_css('x'))
        finally:
            cm.CONFIG.clear(); cm.CONFIG.update(old)

    def test_anki_down_is_fast_and_clear(self):
        import cardmaker as cm, time
        a = cm.AnkiConnect('http://127.0.0.1:9')
        t = time.time(); ok, msg = a.diagnose(); self.assertFalse(ok); self.assertLess(time.time() - t, 12); self.assertTrue(msg)


class TestBatch(unittest.TestCase):
    def test_batch_continues_after_failure_and_resumes(self):
        import batch, cardmaker as cm, tempfile, pathlib
        d = pathlib.Path(tempfile.mkdtemp())
        for n in ('a.txt', 'b.txt', 'c.txt'): (d / n).write_text('Burns: first-degree burn involves only the epidermis and is red and painful. ' * 5)
        files = batch.list_files(d)
        self.assertEqual(len(files), 3)
        old_run, old_state = cm.run, batch.STATE
        batch.STATE = d / 'state.json'; calls = []
        def fake(path, deck, llm, label, anki, **kw):
            calls.append(pathlib.Path(path).name)
            if path.endswith('b.txt'): raise RuntimeError('boom')
        cm.run = fake
        try:
            r = batch.run_batch(files, None, lambda f: 'Year 4::T', None, log=lambda *a: None, retries=1)
            self.assertEqual(len(r['done']), 2); self.assertEqual(len(r['failed']), 1)
            calls.clear()
            r2 = batch.run_batch(files, None, lambda f: 'Year 4::T', None, log=lambda *a: None, retries=0)
            self.assertEqual(calls, ['b.txt']); self.assertEqual(len(r2['skipped']), 2)
        finally:
            cm.run = old_run; batch.STATE = old_state

    def test_estimate_and_text(self):
        import batch
        self.assertIn('minute', batch.human(600)); self.assertIn('second', batch.human(30))
        p = batch.save_pasted_text('hello world ' * 20, 'Test: notes?')
        self.assertTrue(p.exists()); p.unlink()
