"""Automatic tags and exact lecture locations for Card Maker notes."""
import re, json, hashlib
from pathlib import Path

HERE = Path(__file__).parent
def slug(s, n=40):
    s = re.sub(r'<[^>]+>', ' ', str(s or ''))
    s = re.sub(r'^\d+\s+', '', s.strip())
    s = re.sub(r'[^A-Za-z0-9]+', '_', s).strip('_')
    return s[:n].rstrip('_')

def unit_topic(deck):
    """'Year 4::Semester 1::Surgery::3 Fluids' -> ('Surgery', '3 Fluids') ; other decks: first and last parts."""
    parts = [p for p in deck.split('::') if p]
    if parts and parts[0].lower().startswith('year') and len(parts) >= 3:
        return parts[2], (parts[3] if len(parts) > 3 else '')
    return (parts[0], parts[-1] if len(parts) > 1 else '')

def skill_tags(f):
    t = []
    if f.get('Tests'): t.append('Skill::Diagnosis')
    if f.get('Rx'): t.append('Skill::Treatment')
    if f.get('Calc'): t.append('Skill::Calculation')
    if f.get('Flow'): t.append('Skill::Process')
    if f.get('Table'): t.append('Skill::Compare')
    if f.get('Beyond'): t.append('Skill::ExamTrap')
    return t

def auto_tags(deck, model, fields, extra=()):
    """Tags built from where the note lives and what it contains."""
    unit, topic = unit_topic(deck)
    tags = [f'Unit::{slug(unit)}']
    if topic: tags += [f'Topic::{slug(unit)}::{slug(topic)}', f'Year4::Sem1::{slug(unit)}::{slug(topic)}']
    kind = {'CardMaker Concept': 'Concept', 'CardMaker Cloze': 'Cloze', 'Basic (type in the answer)': 'TypeIn',
            'Basic (and reversed card)': 'TwoWay', 'Image Occlusion': 'Occlusion'}.get(model, 'Other')
    tags.append(f'Type::{kind}')
    clean = {k: re.sub(r'<[^>]+>', '', str(v)).strip() for k, v in fields.items()}
    tags += skill_tags(clean)
    if clean.get('Reverse'): tags.append('Review::TwoDirections')
    src = clean.get('Source', '')
    if src:
        m = re.match(r'(.+?)\s*[·|,]\s*(p|s|b)(\d+(?:-\d+)?)$', src)
        if m: tags += [f'Lecture::{slug(m.group(1))}', f'Lecture::{slug(m.group(1))}::{m.group(2)}{m.group(3)}']
        else: tags.append(f'Lecture::{slug(src, 50)}')
    return list(dict.fromkeys(tags + list(extra)))

# ---------------------------------------------------------------- exact place in the lecture file
def _words(s):
    return set(w for w in re.findall(r'[a-z0-9]{4,}', re.sub(r'<[^>]+>|\{\{c\d+::|\}\}', ' ', str(s).lower())))

class Locator:
    """Finds which page or slide of a lecture file a note came from, by shared wording."""
    def __init__(self, files, read_units):
        self.pages = []                         # (file name, label, wordset)
        for f in files:
            try:
                for label, text in read_units(f, None, False):
                    self.pages.append((Path(f).name, label, _words(text)))
            except BaseException:
                continue
    def find(self, text, min_score=0.35):
        w = _words(text)
        if len(w) < 4 or not self.pages: return None
        scored = sorted(((len(w & p[2]) / len(w), p) for p in self.pages), key=lambda x: -x[0])
        s, (name, label, _) = scored[0]
        if s < min_score: return None
        return name, label, round(s, 2)
