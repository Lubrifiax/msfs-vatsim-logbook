"""Génère bridge/i18n_en.json (traduction anglaise des messages du pont et de l'écoute ATC)."""
import json, os, re
H = os.path.dirname(os.path.abspath(__file__))
lst = json.load(open(os.path.join(H, "bridgelist.json"), encoding="utf8"))
pairs = {}
for line in open(os.path.join(H, "tr.tsv"), encoding="utf8"):
    line = line.rstrip("\n")
    if not line.strip():
        continue
    i, en = line.split("\t", 1)
    fr = lst[int(i)]
    en = en.replace("\\n", "\n")
    if en.strip() == "-" or (en == fr and "{" not in fr):
        continue
    pairs[fr] = en
for line in open(os.path.join(H, "extra.tsv"), encoding="utf8"):
    line = line.rstrip("\n")
    if "\t" in line and not line.startswith("#"):
        fr, en = line.split("\t", 1)
        pairs[fr] = en
for fr, en in pairs.items():
    a, b = set(re.findall(r"\{\d+\}", fr)), set(re.findall(r"\{\d+\}", en))
    if not b <= a:
        print("PH", fr, "|", en)
out = os.path.join(H, "..", "..", "..", "bridge", "i18n_en.json")
json.dump(pairs, open(out, "w", encoding="utf8"), ensure_ascii=False, indent=0)
print(len(pairs), "entrées ->", os.path.normpath(out))
