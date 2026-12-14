#!/usr/bin/env python3 -I
"""refs.py — a kéziratban hivatkozott BibTeX-kulcsokból References-listát készít (egyszerű szerző–év formátum), és jelzi a hiányzó kulcsokat."""
import re, sys
MS, BIB = sys.argv[1], sys.argv[2]
s = open(MS, encoding="utf-8").read(); b = open(BIB, encoding="utf-8").read()
cited = sorted(set(re.findall(r"@([a-z0-9]+[a-z0-9_]*)", s.split("## References")[0])))
ents = {}
for e in re.split(r"\n(?=@)", b):
    m = re.match(r"\s*@(\w+)\{([^,]+),", e)
    if not m: continue
    def clean(v):
        v = re.sub(r"\\url\{([^}]*)\}", r"\1", v)
        for a, c in (("{\\l}", "ł"), ("\\l ", "ł"), ('\\"o', "ö"), ('\\"u', "ü"), ('\\"a', "ä"), ("\\'e", "é"), ("\\'a", "á"), ("\\c{C}", "Ç"), ("\\c{c}", "ç"), ("\\~a", "ã"), ("\\~{a}", "ã"), ("--", "–")): v = v.replace(a, c)
        return re.sub(r"[{}\\]", "", v).strip()
    f = {}
    for fm in re.finditer(r"(\w+)\s*=\s*\{", e):
        i = fm.end(); depth = 1; j = i
        while j < len(e) and depth:
            depth += (e[j] == "{") - (e[j] == "}"); j += 1
        f.setdefault(fm.group(1).lower(), clean(e[i:j-1]))
    if not f.get("url"):
        um = re.search(r"\\url\{([^}]*)\}", e)
        if um: f["url"] = um.group(1)
    ents[m.group(2)] = (m.group(1), f)
missing = [k for k in cited if k not in ents]
def authors(a):
    ps = [x.strip() for x in a.split(" and ")]
    return ps[0] if len(ps) == 1 else (", ".join(ps[:-1]) + " and " + ps[-1] if len(ps) <= 6 else ps[0] + " et al.")
out = []
for k in sorted(cited, key=lambda k: (ents.get(k, ("", {}))[1].get("author", k).lower(), k)):
    if k not in ents: continue
    t, f = ents[k]
    venue = f.get("booktitle") or f.get("journal") or f.get("howpublished") or f.get("publisher") or f.get("institution") or ("arXiv preprint" if ("arxiv" in (f.get("url","")+f.get("eprint","")+f.get("note","")).lower() or f.get("eprint")) else "")
    if venue.startswith("http"): venue = ""
    ids = f.get("doi") and f"doi:{f['doi']}" or f.get("url") or (f.get("eprint") and f"arXiv:{f['eprint']}") or ""
    extra = ", ".join(x for x in (f.get("volume") and f"vol. {f['volume']}", f.get("number") and f"no. {f['number']}", f.get("pages") and f"pp. {f['pages']}") if x)
    parts = [x for x in (venue + (", " + extra if extra else ""), ids) if x]
    out.append(f"- **[{k}]** {authors(f.get('author','?'))} ({f.get('year','n.d.')}). *{f.get('title','?')}*." + ("".join(" " + x + "." for x in parts)))
s2 = s.split("## References")[0] + "## References\n\nGenerated from `BIBLIOGRAPHY.bib` (" + str(len(out)) + " cited entries). Status and access notes for each entry are in the BibTeX `note` fields and in `LITERATURE_MATRIX.csv`.\n\n" + "\n".join(out) + "\n"
open(MS, "w", encoding="utf-8").write(s2)
print("cited", len(cited), "written", len(out), "missing", missing)
