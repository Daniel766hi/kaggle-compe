import copy, re, sys
import docx
from docx.shared import Cm, Pt
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
sys.path.insert(0, '.')
from content import CH1, CH2, CH3, TABLES, REFS
from content4 import *
from content5 import *
TABLES = dict(TABLES, **TABLES5)

SRC, OUT = sys.argv[1], sys.argv[2]
d = docx.Document(SRC)
body = d.element.body
P = d.paragraphs
els = list(body)
W = qn

def find_el(text, start=0, style=None):
    for i, e in enumerate(els):
        if i < start or e.tag != W('w:p'):
            continue
        t = ''.join(x.text or '' for x in e.iter(W('w:t'))).strip()
        if t == text:
            return i
    raise KeyError(text)

def has_sect(e):
    return e.find('.//' + W('w:sectPr')) is not None

# --- templates (deep copies taken before deletion)
def tpl(pidx):
    return copy.deepcopy(P[pidx]._p)
T = {
    'h2_1': tpl(30), 'h2_2': tpl(56), 'h2_3': tpl(113), 'h3': tpl(62),
    'li3': tpl(42), 'li7': tpl(45), 'li14': tpl(122), 'li16': tpl(139),
    'cap': tpl(109), 'ref': tpl(150), 'body': tpl(60),
}

def clean_pPr_bold(pPr):
    if pPr is None: return
    for rPr in pPr.findall(W('w:rPr')):
        for tag in ('w:b', 'w:bCs'):
            for x in rPr.findall(W(tag)): rPr.remove(x)

def strip_runs(p):
    for ch in list(p):
        if ch.tag != W('w:pPr'):
            p.remove(ch)

def mk_run(text, italic=False, bold=False, size=24, font='Times New Roman'):
    r = OxmlElement('w:r')
    rPr = OxmlElement('w:rPr')
    f = OxmlElement('w:rFonts')
    for a in ('w:ascii', 'w:hAnsi', 'w:cs', 'w:eastAsia'):
        f.set(W(a), font)
    rPr.append(f)
    if bold:
        rPr.append(OxmlElement('w:b'))
    if italic:
        rPr.append(OxmlElement('w:i')); rPr.append(OxmlElement('w:iCs'))
    for tag in ('w:sz', 'w:szCs'):
        s = OxmlElement(tag); s.set(W('w:val'), str(size)); rPr.append(s)
    r.append(rPr)
    t = OxmlElement('w:t'); t.text = text; t.set(qn('xml:space'), 'preserve')
    r.append(t)
    return r

def add_text(p, text, bold=False, size=24):
    parts = re.split(r'(\*\*[^*]+\*\*|\*[^*]+\*)', text)
    for part in parts:
        if not part: continue
        if part.startswith('**') and part.endswith('**'):
            p.append(mk_run(part[2:-2], bold=True, size=size))
        elif part.startswith('*') and part.endswith('*'):
            p.append(mk_run(part[1:-1], italic=True, bold=bold, size=size))
        else:
            p.append(mk_run(part, bold=bold, size=size))

def para(kind, text, ch):
    if kind == 'h2':
        p = copy.deepcopy(T['h2_%d' % ch]); strip_runs(p); add_text(p, text, bold=True)
    elif kind == 'h3':
        p = copy.deepcopy(T['h3']); strip_runs(p); add_text(p, text, bold=True)
    elif kind.startswith('li'):
        p = copy.deepcopy(T[kind]); strip_runs(p); add_text(p, text)
        pPr = p.find(W('w:pPr')); clean_pPr_bold(pPr)
        pPr.find(W('w:pStyle')).set(W('w:val'), 'ListParagraph')
        if pPr.find(W('w:spacing')) is None:
            sp = OxmlElement('w:spacing'); sp.set(W('w:after'), '0'); sp.set(W('w:line'), '480'); sp.set(W('w:lineRule'), 'auto')
            pPr.find(W('w:numPr')).addnext(sp)
    elif kind == 'p':
        p = copy.deepcopy(T['body']); strip_runs(p); clean_pPr_bold(p.find(W('w:pPr'))); add_text(p, text)
    elif kind == 'ref':
        p = copy.deepcopy(T['ref']); strip_runs(p); add_text(p, text)
        for jc in p.find(W('w:pPr')).findall(W('w:jc')): jc.set(W('w:val'), 'left')
    else:
        raise ValueError(kind)
    return p

def caption_fig(text):
    # keep the original SEQ-field caption, replace the trailing title text
    p = copy.deepcopy(T['cap'])
    pPr = p.find(W('w:pPr'))
    rPr = pPr.find(W('w:rPr'))
    if rPr is not None: pPr.remove(rPr)
    runs = [r for r in p.iter(W('w:r'))]
    # last run(s) after the field hold the title; set fonts on all runs
    for r in runs:
        old = r.find(W('w:rPr'))
        if old is not None: r.remove(old)
        r.insert(0, mk_run('', size=24).find(W('w:rPr')))
    texts = [t for t in p.iter(W('w:t'))]
    # find text node that contains the title
    for t in texts:
        if 'Conceptual' in (t.text or ''):
            t.text = ' ' + text
            t.set(qn('xml:space'), 'preserve')
    for t in texts:
        if (t.text or '').strip() in ('Framework', 'k'):
            t.text = ''
    return p

def caption_plain(text):
    p = copy.deepcopy(T['cap'])
    pPr = p.find(W('w:pPr'))
    strip_runs(p)
    rPr = pPr.find(W('w:rPr'))
    if rPr is not None: pPr.remove(rPr)
    sp = OxmlElement('w:spacing'); sp.set(W('w:before'), '240'); sp.set(W('w:after'), '120')
    pPr.append(sp)
    kn = OxmlElement('w:keepNext'); pPr.insert(1, kn)
    m = re.match(r'((?:Table|Figure) \d\.\d)\s+(.*)', text)
    p.append(mk_run(m.group(1) + ' ', bold=True, size=24))
    add_text(p, m.group(2), size=24)
    return p

def fig_para(img='framework.png', w=13.5):
    p = d.add_paragraph()
    p.alignment = 1
    p.paragraph_format.keep_with_next = True
    p.paragraph_format.space_before = Pt(6)
    p.add_run().add_picture(img, width=Cm(w))
    el = p._p; body.remove(el)
    return el

def set_cell_border(tbl):
    tblPr = tbl._tbl.tblPr
    b = OxmlElement('w:tblBorders')
    for edge in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'):
        e = OxmlElement('w:' + edge)
        e.set(W('w:val'), 'single'); e.set(W('w:sz'), '4'); e.set(W('w:space'), '0'); e.set(W('w:color'), '000000')
        b.append(e)
    tblPr.append(b)

def table_el(key):
    spec = TABLES[key]
    rows = spec['rows']
    t = d.add_table(rows=len(rows), cols=len(rows[0]))
    set_cell_border(t)
    t.autofit = False
    for ri, row in enumerate(rows):
        for ci, val in enumerate(row):
            c = t.cell(ri, ci)
            c.width = Cm(spec['widths'][ci] * 15.5 / sum(spec['widths']))
            p = c.paragraphs[0]._p
            pPr = OxmlElement('w:pPr')
            sp = OxmlElement('w:spacing'); sp.set(W('w:after'), '0'); sp.set(W('w:line'), '240'); sp.set(W('w:lineRule'), 'auto')
            pPr.append(sp)
            if ri == 0 or ci == 0:
                jc = OxmlElement('w:jc'); jc.set(W('w:val'), 'center'); pPr.append(jc)
            p.append(pPr)
            add_text(p, val, bold=(ri == 0), size=21)
            if ri == 0:
                tcPr = c._tc.get_or_add_tcPr()
                shd = OxmlElement('w:shd'); shd.set(W('w:val'), 'clear'); shd.set(W('w:color'), 'auto'); shd.set(W('w:fill'), 'D9D9D9')
                tcPr.append(shd)
                va = OxmlElement('w:vAlign'); va.set(W('w:val'), 'center'); tcPr.append(va)
    tw = [int(Cm(w * 15.5 / sum(spec['widths'])).twips) for w in spec['widths']]
    grid = t._tbl.tblGrid
    for gc, w in zip(grid.findall(W('w:gridCol')), tw):
        gc.set(W('w:w'), str(w))
    tblPr = t._tbl.tblPr
    tblW = tblPr.find(W('w:tblW'))
    if tblW is None:
        tblW = OxmlElement('w:tblW'); tblPr.append(tblW)
    tblW.set(W('w:w'), str(sum(tw))); tblW.set(W('w:type'), 'dxa')
    lay = OxmlElement('w:tblLayout'); lay.set(W('w:type'), 'fixed'); tblPr.append(lay)
    jc = OxmlElement('w:jc'); jc.set(W('w:val'), 'center'); tblPr.append(jc)
    # repeat header row
    trPr = t.rows[0]._tr.get_or_add_trPr()
    h = OxmlElement('w:tblHeader'); trPr.append(h)
    el = t._tbl; body.remove(el)
    return el

def build(items, ch):
    out = []
    for kind, text in items:
        if kind == 'fig':
            out.append(fig_para())
        elif kind == 'cap':
            out.append(caption_plain(text) if re.match(r'(Table|Figure) \d\.\d', text) else caption_fig(text))
        elif kind == 'figimg':
            out.append(fig_para(text, 14.5))
        elif kind == 'table':
            out.append(table_el(text))
            sp = copy.deepcopy(T['body']); strip_runs(sp); out.append(sp)  # spacer
        else:
            out.append(para(kind, text, ch))
    return out

def replace_range(first_idx, sect_idx, new_els):
    anchor = els[sect_idx]
    for e in els[first_idx:sect_idx]:
        body.remove(e)
    for e in new_els:
        anchor.addprevious(e)

