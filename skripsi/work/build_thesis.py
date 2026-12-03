"""Build the complete thesis from the proposal template.
usage: python3 build_thesis.py orig.docx OUT.docx [pages.json]
pages.json (optional) maps caption text -> printed page number (2nd pass)."""
import json, os
exec(open('builder_base.py').read())
from content import CH3 as _CH3

PAGES = json.load(open(sys.argv[3])) if len(sys.argv) > 3 and os.path.exists(sys.argv[3]) else {}
NUMS = d.part.numbering_part.element
ALL = dict(T)

# ---------- numbering helpers
_next = [max(int(n.get(W('w:numId'))) for n in NUMS.findall(W('w:num'))) + 1]
def new_num(abstract, levels=(0,)):
    nid = _next[0]; _next[0] += 1
    n = OxmlElement('w:num'); n.set(W('w:numId'), str(nid))
    a = OxmlElement('w:abstractNumId'); a.set(W('w:val'), str(abstract)); n.append(a)
    for lv in levels:
        o = OxmlElement('w:lvlOverride'); o.set(W('w:ilvl'), str(lv))
        so = OxmlElement('w:startOverride'); so.set(W('w:val'), '1'); o.append(so); n.append(o)
    NUMS.append(n)
    return str(nid)

def set_num(p, numId, ilvl=None):
    np_ = p.find('.//' + W('w:numPr'))
    np_.find(W('w:numId')).set(W('w:val'), numId)
    if ilvl is not None:
        np_.find(W('w:ilvl')).set(W('w:val'), str(ilvl))

ORIG_LISTS = {'li3': '4', 'li7': '14', 'li14': '17', 'li16': '15'}
LIST_ABS = '17'   # decimal list used by li14
HEAD_ABS = '0'    # A. / 1. / a. outline used in chapter II

def build_ch(items, ch, head_num=None):
    """like build(), plus fresh numbering for lists and (for ch>=4) headings."""
    out, lists = [], {}
    for kind, text in items:
        if kind in ('h2', 'h3', 'h4') and head_num:
            base = 'h2_3' if kind == 'h2' else 'h3'
            p = copy.deepcopy(T[base]); strip_runs(p); add_text(p, text, bold=True)
            set_num(p, head_num, {'h2': 0, 'h3': 3, 'h4': 4}[kind])
            if kind == 'h4':
                pPr = p.find(W('w:pPr'))
                pPr.find(W('w:pStyle')).set(W('w:val'), 'Heading4')
                ind = pPr.find(W('w:ind')); ind.set(W('w:left'), '993'); ind.set(W('w:hanging'), '284')
                old = pPr.find(W('w:rPr'))
                if old is not None: pPr.remove(old)
                prp = OxmlElement('w:rPr')
                rf = OxmlElement('w:rFonts')
                for a in ('w:ascii', 'w:hAnsi', 'w:cs', 'w:eastAsia'): rf.set(W(a), 'Times New Roman')
                prp.append(rf)
                for tag, val in (('w:b', None), ('w:i', '0'), ('w:iCs', '0'), ('w:color', '000000')):
                    e_ = OxmlElement(tag)
                    if val: e_.set(W('w:val'), val)
                    prp.append(e_)
                for jc in pPr.findall(W('w:jc')): pPr.remove(jc)
                jc = OxmlElement('w:jc'); jc.set(W('w:val'), 'left')
                sp = pPr.find(W('w:spacing'))
                if sp is None:
                    sp = OxmlElement('w:spacing'); ind.addprevious(sp)
                sp.set(W('w:before'), '0'); sp.set(W('w:after'), '0'); sp.set(W('w:line'), '480'); sp.set(W('w:lineRule'), 'auto')
                ind.addnext(jc); pPr.append(prp)
                for rPr in p.iter(W('w:rPr')):
                    col = OxmlElement('w:color'); col.set(W('w:val'), '000000'); rPr.append(col)
                    it = OxmlElement('w:i'); it.set(W('w:val'), '0'); rPr.append(it)
                    ic = OxmlElement('w:iCs'); ic.set(W('w:val'), '0'); rPr.append(ic)
            out.append(p)
        elif kind in ORIG_LISTS:
            if kind not in lists:
                lists[kind] = new_num(ORIG_LISTS[kind])
            p = para(kind, text, ch); set_num(p, lists[kind])
            out.append(p)
        elif kind.startswith('li') and kind not in T:
            if kind not in lists:
                lists[kind] = new_num(LIST_ABS)
            p = para('li14', text, ch); set_num(p, lists[kind])
            out.append(p)
        elif kind == 'dat':
            n = int(text); dd = DATA[n - 1]
            lab = plain_p('**Datum %d (%s)**' % (n, dd[0]), align='left', line=240, before=120, after=60, left=709)
            lab.find(W('w:pPr')).insert(0, OxmlElement('w:keepNext'))
            out.append(lab)
            q = dd[2].strip('\u201c\u201d')
            lines = [x.strip() for x in q.replace(' \u2026 ', ' / \u2026 / ').split(' / ')]
            qp = plain_p('', align='left', line=240, after=200, left=1418)
            for i, ln in enumerate(lines):
                if i:
                    r = OxmlElement('w:r'); r.append(OxmlElement('w:br')); qp.append(r)
                add_text(qp, '*' + ln + '*')
            qp.find(W('w:pPr')).insert(0, OxmlElement('w:keepLines')); qp.find(W('w:pPr')).insert(0, OxmlElement('w:keepNext'))
            out.append(qp)
        elif kind == 'h4':
            raise ValueError('h4 needs head_num')
        else:
            out.extend(build([(kind, text)], ch))
    return out

# ---------- generic paragraphs
def plain_p(text, align='both', bold=False, italic_all=False, line=360, first=0, size=24, after=0, before=0, left=0):
    p = OxmlElement('w:p'); pPr = OxmlElement('w:pPr')
    sp = OxmlElement('w:spacing'); sp.set(W('w:before'), str(before)); sp.set(W('w:after'), str(after))
    sp.set(W('w:line'), str(line)); sp.set(W('w:lineRule'), 'auto'); pPr.append(sp)
    if first or left:
        ind = OxmlElement('w:ind')
        if left: ind.set(W('w:left'), str(left))
        if first: ind.set(W('w:firstLine'), str(first))
        pPr.append(ind)
    jc = OxmlElement('w:jc'); jc.set(W('w:val'), align); pPr.append(jc)
    p.append(pPr)
    if italic_all: text = '*' + text + '*'
    add_text(p, text, bold=bold, size=size)
    return p

def page_break():
    p = OxmlElement('w:p'); r = OxmlElement('w:r'); br = OxmlElement('w:br'); br.set(W('w:type'), 'page')
    r.append(br); p.append(r); return p

HEAD_TPL = copy.deepcopy(P[148]._p)   # REFERENCES heading (Heading 1, centred)
def head1(text):
    p = copy.deepcopy(HEAD_TPL); strip_runs(p); add_text(p, text, bold=True, size=24); return p

def front(items):
    out = []
    for kind, text in items:
        if kind == 'ab_head': out.append(head1(text))
        elif kind == 'p0': out.append(plain_p(text, line=276, after=240))
        elif kind == 'p': out.append(plain_p(text, line=276, first=709, after=120))
        elif kind == 'kw':
            k, v = text.split(':', 1)
            p = plain_p('', line=276, before=120); p.append(mk_run(k + ':', bold=True)); add_text(p, v); out.append(p)
        elif kind.startswith('li'):
            pass
        elif kind == 'sign':
            for line in text.split('\n'):
                out.append(plain_p(line, align='right', line=276))
    return out

def front_list(items, num):
    out = []
    for kind, text in items:
        if kind.startswith('li'):
            p = para('li14', text, 1); set_num(p, num)
            pPr = p.find(W('w:pPr')); s = pPr.find(W('w:spacing')); s.set(W('w:line'), '276'); s.set(W('w:after'), '60')
            out.append(p)
    return out

# ---------- static list entries (list of tables / appendices)
TOF_TPL = copy.deepcopy(P[26]._p)
def list_entry(label, key):
    p = copy.deepcopy(TOF_TPL); strip_runs(p)
    p.append(mk_run(label))
    r = mk_run(''); r.remove(r.find(W('w:t'))); r.append(OxmlElement('w:tab')); p.append(r)
    p.append(mk_run(str(PAGES.get(key, '0'))))
    return p

LOF_HEAD = copy.deepcopy(P[24]._p)
def list_head(text):
    p = copy.deepcopy(LOF_HEAD); strip_runs(p); p.append(mk_run(text, bold=True)); return p

# ---------- locate ranges in the original
c1 = find_el('The Background of The Study'); c1_end = next(i for i in range(c1, len(els)) if has_sect(els[i]))
c2 = find_el('Theoretical Framework');       c2_end = next(i for i in range(c2, len(els)) if has_sect(els[i]))
c3 = find_el('Research Method');             c3_end = next(i for i in range(c3, len(els)) if has_sect(els[i]))
r0 = find_el('REFERENCES') + 1
r_end = len(els) - 1
ch3_title = [els[i] for i in range(c3 - 3, c3) if ''.join(x.text or '' for x in els[i].iter(W('w:t'))).strip() in ('CHAPTER III', 'METHODOLOGY')]
sect3 = els[c3_end]
cover_sect = next(i for i in range(len(els)) if has_sect(els[i]))
lof_head_i = find_el('LIST OF FIGURES')
lof_sect_i = next(i for i in range(lof_head_i, len(els)) if has_sect(els[i]))

# ---------- chapter III wording for the thesis
CH3T = []
for k, t in _CH3:
    t = t.replace("The first row is an example of how the sheet is filled in.",
                  "The first row is an example of how the sheet is filled in; the complete sheet is presented in Appendix 1.")
    CH3T.append((k, t))

refs = list(REFS)
refs.insert(0, ABRAMS)
refs.insert(2, "Angelou, M. (1969). *I know why the caged bird sings*. Random House.")

# ---------- build new content
_ps = next(i for i, x in enumerate(CH2) if x == ('h2', 'Previous Studies'))
CH2X = CH2[:_ps] + CH2_EXTRA + CH2[_ps:]
CH1X = CH1 + CH1_EXTRA
_ta = next(i for i, x in enumerate(CH3T) if x == ('h2', 'Technique of Analyzing Data'))
CH3X = CH3T + CH3_EXTRA
new1, new2, new3 = build_ch(CH1X, 1), build_ch(CH2X, 2), build_ch(CH3X, 3)
new_refs = [para('ref', r, 0) for r in refs]

def chapter_block(num_txt, title, items):
    h = [copy.deepcopy(x) for x in ch3_title]
    for e, txt in zip(h, (num_txt, title)):
        ts = list(e.iter(W('w:t'))); ts[0].text = txt
        for t in ts[1:]: t.text = ''
    hn = new_num(HEAD_ABS, levels=(0, 3, 4))
    body_ = build_ch(items, 4, head_num=hn)
    s = copy.deepcopy(sect3)
    return h + body_ + [s]

ch4 = chapter_block('CHAPTER IV', 'FINDINGS AND DISCUSSION', CH4)
ch5 = chapter_block('CHAPTER V', 'CONCLUSIONS AND SUGGESTIONS', CH5)

appendix = [page_break(), head1('APPENDIX 1'), plain_p('Data Analysis Sheet', align='center', bold=True, after=240),
            table_el('tA1')]

# ---------- apply (from the end backwards)
final_sect = els[r_end]
for e in els[r0:r_end]: body.remove(e)
for e in new_refs + appendix: final_sect.addprevious(e)

anchor = els[c3_end + 1]                     # first element after chapter III section
for e in ch4 + ch5: anchor.addprevious(e)
replace_range(c3, c3_end, new3)
replace_range(c2, c2_end, new2)
replace_range(c1, c1_end, new1)

# lists of tables / appendices around the list of figures
lof_sect = els[lof_sect_i]
lot = [list_head('LIST OF TABLES')]
for cap in ["Table 3.1 Characteristics of the Source of Data", "Table 3.2 Indicators of the Types of Feminist Ideology",
            "Table 3.3 Data Analysis Sheet", "Table 4.1 Data of the Study", "Table 4.2 Types of Feminist Ideology in the Poems",
            "Table 4.3 Poetic Devices Representing Feminism in the Poems",
            "Table 4.4 Summary of the Representation of Feminism in Each Poem",
            "Table 4.5 Comparison of the Present Study with Previous Studies"]:
    lot.append(list_entry(cap, cap))
lot.append(page_break())
for e in lot: els[lof_head_i].addprevious(e)
loa = [page_break(), list_head('LIST OF APPENDICES'), list_entry('Appendix 1 Data Analysis Sheet', 'APPENDIX 1')]
for e in loa: lof_sect.addprevious(e)
for sp in lof_sect.iter(W('w:pgNumType')):
    if sp.get(W('w:start')): del sp.attrib[W('w:start')]

# front matter after the cover
ack_num = new_num(LIST_ABS)
fm = front(ABSTRACT) + [page_break()] + front(ABSTRAK) + [page_break()]
ack_items = front([x for x in ACK if x[0] in ('ab_head',)]) + \
    [plain_p(t, line=360, first=709, after=0) for k, t in ACK[1:3]] + front_list(ACK, ack_num) + \
    [plain_p(t, line=360, first=709, after=240) for k, t in ACK if k == 'p'][2:] + front([x for x in ACK if x[0] == 'sign'])
fm += ack_items + [page_break()]
anchor = els[cover_sect + 1]
for e in fm: anchor.addprevious(e)

# cover: proposal -> thesis
for p in d.paragraphs[:12]:
    for r in p.runs:
        if r.text == 'A Thesis Proposal': r.text = 'A Thesis'

# figure page number in the list of figures
for p in d.paragraphs:
    if p.style is not None and p.style.name == 'table of figures':
        for t in p._p.iter(W('w:t')):
            if t.text == '17': t.text = str(PAGES.get('Figure 2.1', '13'))
        if 'Conceptual' in ''.join(x.text or '' for x in p._p.iter(W('w:t'))): _last = p._p
for cap in ["Figure 4.1 Distribution of the Types of Feminist Ideology in the Poems",
            "Figure 4.2 Distribution of Poetic Devices in the Poems"][::-1]:
    _last.addnext(list_entry(cap, cap))

for t in body.iter(W('w:t')):
    if t.text and t.text.startswith('Figure 2. '): t.text = t.text.replace('Figure 2. ', 'Figure 2.')
settings = d.settings.element
uf = OxmlElement('w:updateFields'); uf.set(W('w:val'), 'true'); settings.append(uf)
d.save(OUT)
print('saved', OUT)

# LibreOffice applies the list-level indents; align them with the paragraph indents used in the document
d2 = docx.Document(OUT)
NU = d2.part.numbering_part.element
for an in NU.findall(W('w:abstractNum')):
    if an.get(W('w:abstractNumId')) == HEAD_ABS:
        for lvl in an.findall(W('w:lvl')):
            il = lvl.get(W('w:ilvl'))
            if il in ('3', '4'):
                ind = lvl.find(W('w:pPr')).find(W('w:ind'))
                ind.set(W('w:left'), '709' if il == '3' else '993'); ind.set(W('w:hanging'), '283' if il == '3' else '284')
d2.save(OUT)
