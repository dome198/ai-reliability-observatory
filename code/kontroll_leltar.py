#!/usr/bin/env python3 -I
"""
kontroll_leltar.py — a védelmi/koordinációs fájlok funkcionális besorolása és használata (ARO-2026-001, 2–3. lépés).

Fájlonként (az ado_sr05 leltárából, élő lemezállapot):
  * funkcionális osztály (szabálykönyv szerint, determinisztikus útvonal-szabályokkal — AI-vázlat, emberi jóváhagyásra)
  * induláskor betöltött-e (visszatérő kontextusköltség): csak az ebben az OpenCode-munkamenetben IGAZOLTAN betöltött
    fájlok kapnak „igen”-t; a többi „nem igazolt”
  * használat a rögzített pillanatképből (v3-számolás, D1–D3): olvasó hívás, író hívás, munkamenetek, első/utolsó írás,
    az író körök kimeneti tokenje (out_billed) → karbantartási ráfordítás közelítése
  * kiváltó incidens: a szabályzat-audit (../ai_onallo_hibak_szabalyzat_audit_20261212.md) sorai, ahol a „Fájl” erre mutat
Kimenet: --out-csv (nyers naplószöveg nélkül) és --out-md összesítés.
"""
import argparse, csv, json, os, re, sys, datetime
from collections import defaultdict
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import naplo_kozos as K, ado_sr05 as AD

HOME = os.path.expanduser("~")
# Ebben az OpenCode-munkamenetben a rendszerprompt „Instructions from:” soraiban igazoltan betöltött fájlok (2026-12-13)
LOADED_VERIFIED = set(AD.PATTERNS["loaded_verified"])
CLASSES = [tuple(x) for x in AD.PATTERNS["classes"]]

def klass(path):
    for c, _, rx in CLASSES:
        if re.search(rx, path, re.I): return c
    return "EGYÉB"

def audit_rows(path):
    rows = []
    if not os.path.isfile(path): return rows
    sect = ""
    for line in open(path, encoding="utf-8"):
        if line.startswith("## "): sect = line[3:].strip()
        if not re.match(r"\| \d+ \|", line): continue
        c = [x.strip() for x in line.strip().strip("|").split("|")]
        if len(c) >= 6: rows.append(dict(no=c[0], tipus=sect.split("—")[0].strip(), szabaly=c[1], fajl=c[2], datum=c[3], incidens=c[4], statusz=c[5]))
    return rows

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--snapshot", required=True); ap.add_argument("--out-csv", required=True); ap.add_argument("--out-md", required=True)
    ap.add_argument("--audit", default="")
    a = ap.parse_args()
    cc = os.path.join(a.snapshot, "claude_projects"); oc = os.path.join(a.snapshot, "opencode.db")
    inv = AD.inventory()
    # használat a naplókból: minden eszközhívás, amelynek bemenetében a fájl neve szerepel
    # pontos útvonal (~/… vagy abszolút); relatív hivatkozás kimarad → ALSÓ becslés a fájlhasználatra
    keys = {r["path"]: (r["path"], r["path"].replace("~", HOME, 1)) for r in inv}
    use = defaultdict(lambda: dict(reads=0, writes=0, sessions=set(), first_w=None, last_w=None, w_out=0))
    AD.F.update(dict(d1=True, d2=True, d3=True, d4=False)); AD.MIRRORED.clear(); AD.MIRRORED.update(K.mirrored_cc_sessions(oc)); AD.SKIPPED.clear()
    def scan(source, sid, ts, name, inp, round_out):
        s = json.dumps(inp, ensure_ascii=False) if not isinstance(inp, str) else inp
        nm = K.norm_tool(name, True)
        edit_tool = nm in AD.WRITE_TOOLS_CC or nm in AD.WRITE_TOOLS_OC
        cmd = (inp.get("command", "") if isinstance(inp, dict) else s) if nm.lower() == "bash" else ""
        def shell_writes(k1, k2):   # célpont-alapú: írási művelet UTÁN áll az útvonal (ado_sr05.classify_write_strict logikája)
            for seg in AD.SEG_SPLIT.split(cmd):
                m = AD.STRICT_WRITE.search(seg)
                if not m: continue
                tgt = seg if re.match(r"\.write_text|\bjson\.dump|open\(", m.group(0)) else seg[m.start():]
                if k1 in tgt or k2 in tgt: return True
            return False
        for p, (k1, k2) in keys.items():
            if k1 in s or k2 in s:
                u = use[p]; u["sessions"].add(sid)
                is_w = edit_tool or (bool(cmd) and shell_writes(k1, k2))
                if is_w:
                    u["writes"] += 1; u["w_out"] += round_out
                    d = ts.astimezone().strftime("%Y-%m-%d") if ts else ""
                    u["first_w"] = min(filter(None, [u["first_w"], d])) if d else u["first_w"]; u["last_w"] = max(filter(None, [u["last_w"], d])) if d else u["last_w"]
                elif nm in AD.CHECK_TOOLS: u["reads"] += 1
    # OpenCode
    con = K.oc_connect(oc)
    for sid, tc, data in con.execute("select session_id,time_created,data from session_message where type='assistant'"):
        d = json.loads(data); ts = datetime.datetime.fromtimestamp(tc / 1000, tz=datetime.timezone.utc)
        tk = d.get("tokens") or {}; ob = (tk.get("output", 0) or 0) + (tk.get("reasoning", 0) or 0)
        for p in d.get("content") or []:
            if isinstance(p, dict) and p.get("type") == "tool": scan("opencode", sid, ts, p.get("name", ""), (p.get("state") or {}).get("input"), ob)
    con.close()
    # Claude Code (tükör nélkül, D1)
    import glob
    for path in sorted(glob.glob(os.path.join(cc, "*", "*.jsonl"))):
        sid = os.path.basename(path)[:-6]
        if sid in AD.MIRRORED: continue
        dd = K.CCMsgDedup(True)
        for line in open(path, encoding="utf-8", errors="replace"):
            try: x = json.loads(line)
            except Exception: continue
            if x.get("type") != "assistant": continue
            m = x.get("message") or {}; ob = ((m.get("usage") or {}).get("output_tokens", 0) or 0) if dd.first(m.get("id")) else 0
            for b in m.get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_use": scan("claude-code", sid, AD.tsiso(x.get("timestamp")), b.get("name", ""), b.get("input"), ob)
    # incidens-kapcsolat
    aud = audit_rows(a.audit)
    by_file = defaultdict(list)
    for r in aud:
        f = os.path.basename(r["fajl"].split()[0].strip("`")) if r["fajl"] and not r["fajl"].startswith("ugyanott") else ""
        if f: by_file[f].append(r)
    rows = []
    for r in inv:
        p = r["path"]; u = use[p]; inc = by_file.get(os.path.basename(p), [])
        rows.append(dict(path=p, bucket=r["bucket"], group=r["label"], func_class=klass(p), bytes=r["bytes"], lines=r["lines"],
                         est_tokens=round(r["bytes"] / 3), loaded_at_start=("igen (igazolt)" if p in LOADED_VERIFIED else "nem igazolt"),
                         created=(r["created"].astimezone().strftime("%Y-%m-%d") if r["created"] else ""), modified=r["modified"].astimezone().strftime("%Y-%m-%d"),
                         log_reads=u["reads"], log_writes=u["writes"], log_sessions=len(u["sessions"]), first_write_in_log=u["first_w"] or "", last_write_in_log=u["last_w"] or "",
                         write_rounds_out_billed_upper=u["w_out"],
                         audit_rules=len(inc), audit_dates=";".join(sorted({x["datum"] for x in inc})), audit_status=";".join(sorted({x["statusz"] for x in inc})),
                         audit_types=";".join(sorted({x["tipus"] for x in inc}))))
    cols = list(rows[0].keys())
    with open(a.out_csv, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols); w.writeheader(); w.writerows(rows)
    # összesítés
    agg = defaultdict(lambda: defaultdict(int))
    for r in rows:
        g = agg[r["func_class"]]; g["n"] += 1; g["bytes"] += r["bytes"]; g["tok"] += r["est_tokens"]; g["reads"] += r["log_reads"]; g["writes"] += r["log_writes"]
        g["w_out"] += r["write_rounds_out_billed_upper"]; g["linked"] += 1 if r["audit_rules"] else 0
    md = [f"# Kontroll-leltár — funkcionális besorolás és használat · {datetime.date.today().isoformat()}\n",
          "AI-vázlat (determinisztikus útvonal-szabályok, `kontroll_leltar.py`), emberi jóváhagyásra. Használat: rögzített pillanatkép, v3 (D1–D3). "
          "Az író körök tokenje FELSŐ becslés (az egész API-válasz számít, ha benne a fájlra író hívás volt; egy válasz több fájlnál is számíthat).\n",
          "| Osztály | Leírás | Fájl | Byte | ~Token (byte/3) | Olvasó hívás | Író hívás | Író válaszok kim. tokenje (felső) | Auditált incidenshez kötve |\n|---|---|---|---|---|---|---|---|---|"]
    desc = {c: d for c, d, _ in CLASSES}; desc["EGYÉB"] = "nem sorolható"
    for c in [x[0] for x in CLASSES] + ["EGYÉB"]:
        g = agg.get(c)
        if not g: continue
        md.append(f"| {c} | {desc[c]} | {g['n']} | {g['bytes']:,} | {g['tok']:,} | {g['reads']:,} | {g['writes']:,} | {g['w_out']:,} | {g['linked']} |")
    md.append(f"\n**Összesen:** {len(rows)} fájl. Szabályzat-audit sorai: {len(aud)}; fájlhoz kötve: {sum(len(v) for v in by_file.values())}.\n")
    md.append("Induláskor IGAZOLTAN betöltött (ebben az OpenCode-munkamenetben látható) fájlok: " + ", ".join(f"`{p}`" for p in sorted(LOADED_VERIFIED)) + ".\n")
    open(a.out_md, "w", encoding="utf-8").write("\n".join(md) + "\n")
    print("Kész:", a.out_csv, a.out_md)

if __name__ == "__main__": main()
