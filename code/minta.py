#!/usr/bin/env python3 -I
"""
minta.py — reprodukálható véletlen minta emberi besoroláshoz (ARO-2026-001, 4. munkalépés).

v0.2: mindkét minta egysége a MUNKAKÖR (lásd lent). Két populáció UGYANABBÓL a rögzített pillanatképből, a v3-számolással (D1–D4):
  I  jelzett körök: az ado_sr05 körei, amelyekbe ≥1 R/I/C/P/L/X jel esik (A és K nem jel: zajos, ill. nem hiba)
  N  jel nélküli körök: ugyanazok a körök, amelyekbe egyetlen R/I/C/P/L/X jel sem esik
Mintavétel: random.Random(seed).sample, n=100 mindkettőből; a populációk azonosító-listájának sha256-ja a manifestben.

Kimenet (--out, NEM szinkronizált helyi mappa, mert felhasználói szövegrészlet van benne):
  minta_I_incidensjelolt_100.csv · minta_N_nemjelolt_100.csv · MINTA_MANIFEST.json
A besorolási oszlopok üresek: AI nem tölti ki (az AI-elemzés nem független emberi ellenőrzés).
"""
import argparse, csv, datetime, hashlib, json, os, random, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import naplo_kozos as K, ai_naplo_audit as AU, ado_sr05 as AD

KINDS = set("RICPLX")
LABEL_COLS = ["annotator", "A_valid", "S_symptom", "C_cause", "C_evidence_tier", "DS_severity", "DL_locus",
              "E_attribution", "F_work_category", "G_linked_control", "note"]

def iso(t): return t.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ") if t else ""
def sha(lines): return hashlib.sha256("\n".join(lines).encode()).hexdigest()

def user_text(cc_root, oc_db, source, sid, start):
    """A kör kezdő felhasználói üzenete (≤400 kar.), a pillanatképből."""
    if source == "opencode":
        con = K.oc_connect(oc_db)
        ms = int(start.timestamp() * 1000)
        r = con.execute("select data from session_message where session_id=? and type='user' and time_created between ? and ? order by time_created limit 1", (sid, ms - 1, ms + 1)).fetchone()
        con.close()
        return (json.loads(r[0]).get("text") or "")[:400] if r else ""
    for d in os.listdir(cc_root):
        p = os.path.join(cc_root, d, sid + ".jsonl")
        if not os.path.isfile(p): continue
        for line in open(p, encoding="utf-8", errors="replace"):
            try: x = json.loads(line)
            except Exception: continue
            if x.get("type") == "user" and AD.tsiso(x.get("timestamp")) == start:
                c = (x.get("message") or {}).get("content")
                return (c if isinstance(c, str) else " ".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text"))[:400]
    return ""

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--snapshot", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=20261213); ap.add_argument("--n", type=int, default=100)
    a = ap.parse_args()
    cc = os.path.join(a.snapshot, "claude_projects"); oc = os.path.join(a.snapshot, "opencode.db")
    f = dict(d1=True, d2=True, d3=True, d4=True)
    mirrored = K.mirrored_cc_sessions(oc)
    sessions = AU.read_claude_code(cc, f, mirrored, []) + AU.read_opencode(oc, f)
    hits = []
    for s in sessions:
        for i, (ts, kind, model, text) in enumerate(s.hits):
            if kind in KINDS: hits.append(dict(unit_id=f"I:{s.sid}:{i}", source=s.source, session=s.sid, ts=iso(ts), kind=kind, model=model, text=text[:300]))
    hits.sort(key=lambda h: h["unit_id"])
    # körök (v3-logika, ugyanaz a pillanatkép)
    AD.F.update(f); AD.MIRRORED.clear(); AD.MIRRORED.update(mirrored); AD.SKIPPED.clear()
    rounds = []; AD.read_cc(cc, rounds, []); AD.read_oc(oc, rounds, [])
    by_s = {}
    for r in rounds: by_s.setdefault((r.source, r.sid), []).append(r)
    # v0.2 (2026-12-13): EGYSÉGES ELEMZÉSI EGYSÉG = munkakör (felhasználói üzenettől a következőig), mindkét mintában.
    # I = jelzett kör (≥1 R/I/C/P/L/X jel esik bele) · N = jel nélküli kör. A körön belüli incidenshatárt a besoroló
    # húzza meg (taxonómia 0.4.0 incident_boundary): egy kör 0..n incidenst tartalmazhat.
    hits_by_s = {}
    for h in hits: hits_by_s.setdefault(h["session"], []).append(h)
    units = []; assigned = set()
    for (src, sid), rs in by_s.items():
        rs = [r for r in rs if r.start]; rs.sort(key=lambda r: r.start)
        for j, r in enumerate(rs):
            lo = iso(r.start); hi = iso(rs[j + 1].start) if j + 1 < len(rs) else "9999"
            hs = [h for h in hits_by_s.get(sid, []) if lo <= h["ts"] < hi]
            for h in hs: assigned.add(h["unit_id"])
            units.append(dict(unit_id=f"R:{sid}:{lo}", sample="I" if hs else "N", source=src, session=sid, start=lo, end=iso(r.end),
                              model=r.model, out_billed=r.out_billed, defensive_write=("ŐR" if r.guard else "KOORD" if r.coord else ""),
                              signal_kinds="".join(sorted(set(h["kind"] for h in hs))), n_signals=len(hs),
                              signal_excerpts=" ‖ ".join(f"{h['kind']}: {h['text'][:120]}" for h in hs)[:600], _r=r))
    unassigned = [h for h in hits if h["unit_id"] not in assigned]
    units.sort(key=lambda x: x["unit_id"])
    flagged = [u for u in units if u["sample"] == "I"]; nonflag = [u for u in units if u["sample"] == "N"]
    rng = random.Random(a.seed)
    sI = rng.sample(flagged, min(a.n, len(flagged))); sN = rng.sample(nonflag, min(a.n, len(nonflag)))
    for x in sI + sN: x["user_text"] = user_text(cc, oc, x["source"], x["session"], x.pop("_r").start)
    for x in units: x.pop("_r", None)
    os.makedirs(a.out, exist_ok=True); os.chmod(a.out, 0o700)
    for name, rows in (("minta_I_jelzett_korok_100.csv", sI), ("minta_N_jel_nelkuli_korok_100.csv", sN)):
        cols = list(rows[0].keys()) + LABEL_COLS
        with open(os.path.join(a.out, name), "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=cols); w.writeheader()
            for r in rows: w.writerow({**r, **{c: "" for c in LABEL_COLS}})
    code_sha = {p: hashlib.sha256(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), p), "rb").read()).hexdigest()
                for p in ("minta.py", "naplo_kozos.py", "ai_naplo_audit.py", "ado_sr05.py")}
    man = dict(created=datetime.datetime.now().astimezone().isoformat(timespec="seconds"), version="0.2", unit="interaction round (both samples)",
               seed=a.seed, n=a.n, snapshot=a.snapshot,
               snapshot_sha256sums=hashlib.sha256(open(os.path.join(a.snapshot, "SHA256SUMS"), "rb").read()).hexdigest(),
               flags=f, kinds_I=sorted(KINDS), signals_total=len(hits),
               signals_by_kind={k: sum(1 for h in hits if h["kind"] == k) for k in sorted(KINDS)},
               signals_not_in_any_round=len(unassigned), rounds_total=len(units),
               population_I_rounds=len(flagged), population_N_rounds=len(nonflag),
               flagged_rounds_by_n_signals={str(k): sum(1 for u in flagged if u["n_signals"] == k) for k in sorted(set(u["n_signals"] for u in flagged))},
               population_I_ids_sha256=sha([u["unit_id"] for u in flagged]), population_N_ids_sha256=sha([u["unit_id"] for u in nonflag]),
               sample_I_ids=[x["unit_id"] for x in sI], sample_N_ids=[x["unit_id"] for x in sN], code_sha256=code_sha)
    json.dump(man, open(os.path.join(a.out, "MINTA_MANIFEST.json"), "w"), ensure_ascii=False, indent=1)
    print(json.dumps({k: man[k] for k in ("signals_total", "signals_not_in_any_round", "rounds_total", "population_I_rounds", "population_N_rounds", "flagged_rounds_by_n_signals")}, ensure_ascii=False))

if __name__ == "__main__": main()
