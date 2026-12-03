import subprocess, json, re, sys
pdf = sys.argv[1]
n = int(re.search(r'Pages:\s+(\d+)', subprocess.run(['pdfinfo', pdf], capture_output=True, text=True).stdout).group(1))
keys = ["Table 3.1 Characteristics of the Source of Data", "Table 3.2 Indicators of the Types of Feminist Ideology",
        "Table 3.3 Data Analysis Sheet", "Table 4.1 Data of the Study", "Table 4.2 Types of Feminist Ideology in the Poems",
        "Table 4.3 Poetic Devices Representing Feminism in the Poems", "APPENDIX 1", "Figure 2.1 Conceptual Framework", "Table 4.4 Summary of the Representation of Feminism in Each Poem", "Table 4.5 Comparison of the Present Study with Previous Studies", "Figure 4.1 Distribution of the Types of Feminist Ideology in the Poems", "Figure 4.2 Distribution of Poetic Devices in the Poems"]
out = {}
for i in range(1, n + 1):
    t = subprocess.run(['pdftotext', '-layout', '-f', str(i), '-l', str(i), pdf, '-'], capture_output=True, text=True).stdout
    lines = [l.strip() for l in t.splitlines() if l.strip()]
    nums = [l for l in lines if re.fullmatch(r'\d+', l)]
    if not nums: continue
    pg = nums[-1] if lines[-1] == nums[-1] else nums[0]
    flat = re.sub(r'\s+', ' ', t)
    for k in keys:
        if k not in out and k in flat and '....' not in flat.split(k, 1)[1][:15]:
            out[k] = pg

print(json.dumps(out, indent=1))
json.dump(out, open('pages.json', 'w'))
out['Figure 2.1'] = out.pop('Figure 2.1 Conceptual Framework'); json.dump(out, open('pages.json', 'w'))
