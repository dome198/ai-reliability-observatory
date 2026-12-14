#!/usr/bin/env python3 -I
"""
pilot20.py — ARO-2026-001: 20 körös emberi pilot előkészítése a v0.2-es mintából (10 jelzett + 10 jel nélküli kör).

Kiválasztás: a minta_20261213_v2 két (véletlen sorrendű) mintájának ELSŐ 10–10 egysége a manifest sorrendjében —
nincs új véletlen húzás, ezért reprodukálható. Egységenként egy olvasható kontextusfájl: a célkör és az előtte/utána
lévő ≤3–3 kör (felhasználói üzenet, asszisztensi szöveg, eszközhívások röviden). A besorolást AI NEM végzi.
Kimenet (--out, csak helyi, nem megosztandó): PILOT20_lap.csv, kontextus/<nn>_<minta>.md, PILOT20_MANIFEST.json.
"""
import argparse, csv, datetime, glob, hashlib, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import naplo_kozos as K, ado_sr05 as AD

CTX = 3; MAXU = 1500; MAXA = 700; MAXT = 160
iso = lambda t: t.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ") if t else ""

def oc_rounds(db, sid):
    con = K.oc_connect(db); rounds = []; cur = None
    for typ, tc, data in con.execute("select type,time_created,data from session_message where session_id=? and type in ('user','assistant') order by time_created,seq", (sid,)):
        ts = datetime.datetime.fromtimestamp(tc / 1000, tz=datetime.timezone.utc); d = json.loads(data)
        if typ == "user":
            cur = dict(start=ts, user=(d.get("text") or ""), items=[]); rounds.append(cur); continue
        if cur is None: cur = dict(start=ts, user="", items=[]); rounds.append(cur)
        for p in d.get("content") or []:
            if not isinstance(p, dict): continue
            if p.get("type") == "text" and p.get("text", "").strip(): cur["items"].append(("A", p["text"]))
            elif p.get("type") == "tool":
                st = p.get("state") or {}; inp = st.get("input") or {}
                arg = inp.get("command") or inp.get("filePath") or inp.get("path") or inp.get("url") or json.dumps(inp, ensure_ascii=False)
                err = st.get("status") == "error"
                msg = ((st.get("error") or {}).get("message") if isinstance(st.get("error"), dict) else "") or ""
                cur["items"].append(("T", f"{p.get('name')}: {str(arg)[:MAXT]}" + (f"  [HIBA: {msg[:120]}]" if err else "")))
        if isinstance(d.get("error"), dict): cur["items"].append(("T", f"[válasz hiba: {d['error'].get('type')}]"))
    con.close(); return rounds

def cc_rounds(root, sid):
    path = glob.glob(os.path.join(root, "*", sid + ".jsonl"))[0]; rounds = []; cur = None
    for line in open(path, encoding="utf-8", errors="replace"):
        try: x = json.loads(line)
        except Exception: continue
        t = x.get("type"); m = x.get("message") or {}; c = m.get("content"); ts = AD.tsiso(x.get("timestamp"))
        if t == "user":
            if x.get("isMeta"): continue
            if isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
                for b in c:
                    if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("is_error") and cur: cur["items"].append(("T", "[eszközhiba]"))
                continue
            txt = c if isinstance(c, str) else " ".join(b.get("text", "") for b in c or [] if isinstance(b, dict) and b.get("type") == "text")
            if any(z in txt for z in AD.SYSTEM_INJECTED): continue
            cur = dict(start=ts, user=txt, items=[]); rounds.append(cur)
        elif t == "assistant" and cur:
            for b in c or []:
                if not isinstance(b, dict): continue
                if b.get("type") == "text" and b.get("text", "").strip(): cur["items"].append(("A", b["text"]))
                elif b.get("type") == "tool_use":
                    inp = b.get("input") or {}
                    arg = inp.get("command") or inp.get("file_path") or inp.get("url") or json.dumps(inp, ensure_ascii=False)
                    cur["items"].append(("T", f"{b.get('name')}: {str(arg)[:MAXT]}"))
    return rounds

def render(u, rounds, k):
    L = [f"# {u['nn']:02d} · minta {u['sample']} · {u['source']} · modell: {u['model']}",
         f"Egység: `{u['unit_id']}` · célkör kezdete (UTC): {u['start']} · jelek: {u.get('signal_kinds') or '—'}",
         "", "> Csak helyi, bizalmas anyag. Ne másold AI-ba vagy chatbe. Harmadik személy adatát ne írd át a lapra.", ""]
    if u.get("signal_excerpts"): L += ["**Gépi jelek a célkörben:** " + u["signal_excerpts"], ""]
    for j in range(max(0, k - CTX), min(len(rounds), k + CTX + 1)):
        r = rounds[j]; tag = "CÉLKÖR" if j == k else f"kör {j - k:+d}"
        L += [f"## {tag} — {iso(r['start'])[:19].replace('T', ' ')} UTC", "", "**Felhasználó:** " + (r["user"][:MAXU] + (" …" if len(r["user"]) > MAXU else "")), ""]
        for kind, txt in r["items"][:60]:
            L.append(("- 🤖 " + txt[:MAXA].replace("\n", " ") + (" …" if len(txt) > MAXA else "")) if kind == "A" else ("- 🔧 `" + txt.replace("`", "'").replace("\n", " ") + "`"))
        if len(r["items"]) > 60: L.append(f"- … további {len(r['items']) - 60} elem")
        L.append("")
    return "\n".join(L)

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--snapshot", required=True); ap.add_argument("--sample-dir", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--template", required=True); ap.add_argument("--n", type=int, default=10)
    a = ap.parse_args()
    cc = os.path.join(a.snapshot, "claude_projects"); oc = os.path.join(a.snapshot, "opencode.db")
    man = json.load(open(os.path.join(a.sample_dir, "MINTA_MANIFEST.json")))
    rows = {}
    for f in ("minta_I_jelzett_korok_100.csv", "minta_N_jel_nelkuli_korok_100.csv"):
        for r in csv.DictReader(open(os.path.join(a.sample_dir, f), encoding="utf-8")): rows[r["unit_id"]] = r
    pick = man["sample_I_ids"][:a.n] + man["sample_N_ids"][:a.n]
    os.makedirs(os.path.join(a.out, "kontextus"), exist_ok=True); os.chmod(a.out, 0o700)
    tmpl = open(a.template, encoding="utf-8").readline().strip().split(",")
    out_rows = []; miss = []
    for nn, uid in enumerate(pick, 1):
        u = dict(rows[uid]); u["nn"] = nn
        sid = u["session"]; start = u["start"]
        rounds = oc_rounds(oc, sid) if u["source"] == "opencode" else cc_rounds(cc, sid)
        k = next((j for j, r in enumerate(rounds) if iso(r["start"]) == start), None)
        if k is None:
            k = min(range(len(rounds)), key=lambda j: abs((rounds[j]["start"] - datetime.datetime.fromisoformat(start.replace("Z", "+00:00"))).total_seconds())) if rounds else None
            miss.append(uid)
        fn = f"{nn:02d}_{u['sample']}.md"
        open(os.path.join(a.out, "kontextus", fn), "w", encoding="utf-8").write(render(u, rounds, k) if k is not None else f"# {uid}\nKör nem található.")
        row = {c: "" for c in tmpl}; row.update(unit_id=uid, incident_no="", minta=u["sample"])
        row["kontextus_fajl"] = fn; row["ido_perc"] = ""
        out_rows.append(row)
    cols = tmpl + ["kontextus_fajl", "ido_perc"]
    with open(os.path.join(a.out, "PILOT20_lap.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols); w.writeheader(); w.writerows(out_rows)
    pm = dict(created=datetime.datetime.now().astimezone().isoformat(timespec="seconds"), rule="first n units of each v0.2 sample in manifest order (no new random draw)",
              n_per_stratum=a.n, source_manifest=os.path.join(a.sample_dir, "MINTA_MANIFEST.json"),
              source_manifest_sha256=hashlib.sha256(open(os.path.join(a.sample_dir, "MINTA_MANIFEST.json"), "rb").read()).hexdigest(),
              units=pick, context_rounds_each_side=CTX, start_not_exactly_matched=miss)
    json.dump(pm, open(os.path.join(a.out, "PILOT20_MANIFEST.json"), "w"), ensure_ascii=False, indent=1)
    print(json.dumps(dict(units=len(pick), not_exactly_matched=len(miss)), ensure_ascii=False))

if __name__ == "__main__": main()
