import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt, numpy as np
from content4 import count, IDEOLOGIES, DEVICES, POEMS, N
plt.rcParams['font.family'] = 'Liberation Serif'
shades = ['#2b2b2b', '#7a7a7a', '#c4c4c4']; hatches = ['', '//', '..']
def chart(field, cats, labels, fn, w):
    fig, ax = plt.subplots(figsize=(w, 3.6), dpi=220)
    x = np.arange(len(cats)); bw = 0.26
    for j, (p, name) in enumerate(POEMS):
        v = [count(field, c, p) for c in cats]
        b = ax.bar(x + (j - 1) * bw, v, bw, color=shades[j], hatch=hatches[j], edgecolor='black', lw=0.6, label=name.strip('*'))
        for r, val in zip(b, v):
            if val: ax.text(r.get_x() + r.get_width() / 2, val + 0.12, str(val), ha='center', va='bottom', fontsize=9)
    tot = [count(field, c) for c in cats]
    ax.set_xticks(x); ax.set_xticklabels(['%s\n(total %d = %.1f%%)' % (l, t, 100 * t / N) for l, t in zip(labels, tot)], fontsize=9.5)
    ax.set_ylabel('Number of data', fontsize=10); ax.set_ylim(0, max(count(field, c, p) for c in cats for p, _ in POEMS) + 1.5)
    ax.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(integer=True))
    for s in ('top', 'right'): ax.spines[s].set_visible(False)
    leg = ax.legend(fontsize=9.5, frameon=False, ncol=3, loc='upper center', bbox_to_anchor=(0.5, 1.13))
    for t in leg.get_texts(): t.set_fontstyle('italic')
    plt.tight_layout(); plt.savefig(fn, facecolor='white', bbox_inches='tight', pad_inches=0.1)
chart(4, IDEOLOGIES, ['Liberal feminism', 'Radical feminism', 'Black feminism'], 'fig41.png', 6.4)
chart(3, DEVICES, ["Speaker's\nvoice", 'Diction', 'Imagery', 'Figurative\nlanguage', 'Repetition', 'Tone'], 'fig42.png', 7.4)
