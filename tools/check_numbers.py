#!/usr/bin/env python3 -I
"""check_numbers.py — a kézirat (E##)-jelölt mondataiban szereplő számok megvannak-e a hivatkozott mátrixsorokban."""
import csv, re, sys
ms = open(sys.argv[1], encoding="utf-8").read().split("## References")[0]
M = {r["claim_id"]: r for r in csv.DictReader(open(sys.argv[2], encoding="utf-8"))}
norm = lambda x: x.replace(",", "").replace("−", "-").rstrip(".")
num_rx = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?%?")
bad = 0; checked = 0
for sent in re.split(r"(?<=[.;:])\s+|\n", ms):
    ids = re.findall(r"\bE\d\d\b", sent)
    if not ids: continue
    ids = set(ids) | {f"E{i:02d}" for a, b in re.findall(r"E(\d\d)–E(\d\d)", sent) for i in range(int(a), int(b) + 1)}
    pool = " ".join(norm(" ".join(M[i][k] for k in ("claim", "value", "notes", "unit"))) for i in ids if i in M)
    pool_nums = set(norm(n).rstrip("%") for n in num_rx.findall(pool))
    for n in num_rx.findall(re.sub(r"\bE\d\d\b|E\d\d–E\d\d|20\d\d-\d\d-\d\d|\d\d:\d\d|§\s?\d[\d.]*|Section \d[\d.]*|Table \d\w?|[Ff]ig\. \d|p\. \d+|pp\. [\d, –]+|v\d\.\d|0\.4\.0", "", sent)):
        checked += 1
        v = norm(n).rstrip("%")
        if v in pool_nums or v in ("1", "2", "3", "4", "5", "0", "100", "30"): continue
        bad += 1; print(f"? {n:>10}  [{','.join(sorted(ids))}]  {sent.strip()[:150]}")
print(f"ellenőrzött szám: {checked}, nem talált: {bad}")
