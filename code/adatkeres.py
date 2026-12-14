#!/usr/bin/env python3 -I
"""
adatkeres.py — a védelmi (ŐR+KOORD) körök részletes bontása és a kiváltó incidensek.
 1. Védelmi körök kimeneti / bemeneti / cache tokenjei szolgáltató+modell szerint (CC jsonl + OC sqlite).
 2. Naplózott API-költség ugyanezekre (ahol van: OC cost mező; CC cost-state arányosítva a kimeneti tokenre).
 3. Emberi jelenlét dokumentált MINIMUMA a védelmi körökben: a felhasználó üzenetétől a KÖVETKEZŐ üzenetéig eltelt idő,
    30 percnél hosszabb szünet levágva (ennyi idő alatt biztosan a géppel foglalkozott; a gondolkodás és a kézi munka benne van).
 4. Kiváltó incidensek: a memória feedback_*.md fájljainak dátuma és „Why/Miért” sora, + a szabályzat-audit nevesített esetei.

v3 (2026-12-13): D1 CC-üzenet-dedup, D2 tükör-dedup (a tükrözött körök emberi ideje is csak egyszer), D3 eszköznév — naplo_kozos.py.
Argumentumok: --out, --cc-root, --oc-db, valamint --compat-v2 / --no-*. A tok["out_billed"] = OC output+reasoning | CC output.
"""
import json, os, re, glob, sqlite3, datetime, sys
from collections import defaultdict
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ado_sr05 as A   # ugyanazok a minták (GUARD/COORD/WRITE…), hogy a számok egyezzenek
import naplo_kozos as K, argparse

HOME=os.path.expanduser("~"); GAP_CAP=30*60
def fmt(t): return t.astimezone().strftime("%Y-%m-%d %H:%M") if t else ""

def rounds_cc(root):
    out=[]
    for path in sorted(glob.glob(os.path.join(root,"*","*.jsonl"))):
        sid=os.path.basename(path)[:-6]; cur=None; cost_snaps=[]; last_cost=0.0; out_total=0
        if A.F["d2"] and sid in A.MIRRORED: A.SKIPPED.append(sid); continue
        dd=K.CCMsgDedup(A.F["d1"])
        for line in open(path,encoding="utf-8",errors="replace"):
            try: d=json.loads(line)
            except Exception: continue
            t=d.get("type"); ts=A.tsiso(d.get("timestamp"))
            if t=="cost-state": last_cost=d.get("totalCostUSD",0.0) or 0.0; continue
            m=d.get("message")
            if not isinstance(m,dict): continue
            c=m.get("content")
            if t=="user":
                if d.get("isMeta"): continue
                if isinstance(c,list) and any(isinstance(b,dict) and b.get("type")=="tool_result" for b in c): continue
                txt=c if isinstance(c,str) else " ".join(b.get("text","") for b in c if isinstance(b,dict) and b.get("type")=="text")
                if any(x in txt for x in A.SYSTEM_INJECTED): continue
                if cur: cur["next_user"]=ts; out.append(cur)
                cur=dict(src="claude-code",sid=sid,start=ts,end=ts,next_user=None,kind=None,tok=defaultdict(int),model="",cost=0.0)
            elif t=="assistant" and cur:
                u=(m.get("usage") or {}) if dd.first(m.get("id")) else {}   # D1
                cur["end"]=ts or cur["end"]; cur["model"]="anthropic/"+(m.get("model") or "?").replace("claude-","")
                cur["tok"]["out_billed"]+=u.get("output_tokens",0) or 0
                cur["tok"]["out"]+=u.get("output_tokens",0) or 0; cur["tok"]["in"]+=u.get("input_tokens",0) or 0
                cur["tok"]["cache_w"]+=u.get("cache_creation_input_tokens",0) or 0; cur["tok"]["cache_r"]+=u.get("cache_read_input_tokens",0) or 0
                if isinstance(c,list):
                    for b in c:
                        if isinstance(b,dict) and b.get("type")=="tool_use":
                            k=A.classify_write(b.get("name",""),b.get("input"))
                            if k=="guard": cur["kind"]="guard"
                            elif k=="coord" and cur["kind"]!="guard": cur["kind"]="coord"
        if cur: out.append(cur)
        # CC költség: a session cost-state-jét a kimeneti tokenek arányában osztjuk a körökre
        ses=[r for r in out if r["sid"]==sid]; tot=sum(r["tok"]["out"] for r in ses) or 1
        for r in ses: r["cost"]=last_cost*r["tok"]["out"]/tot
    return out

def rounds_oc(db):
    out=[]; con=K.oc_connect(db); cur=None; prev=None
    for sid,typ,tc,data in con.execute("select session_id,type,time_created,data from session_message where type in ('user','assistant') order by session_id,time_created,seq"):
        ts=datetime.datetime.fromtimestamp(tc/1000,tz=datetime.timezone.utc) if tc else None
        if sid!=prev:
            if cur: out.append(cur)
            cur=None; prev=sid
        try: d=json.loads(data)
        except Exception: continue
        if typ=="user":
            if cur: cur["next_user"]=ts; out.append(cur)
            cur=dict(src="opencode",sid=sid,start=ts,end=ts,next_user=None,kind=None,tok=defaultdict(int),model="",cost=0.0); continue
        if not cur: cur=dict(src="opencode",sid=sid,start=ts,end=ts,next_user=None,kind=None,tok=defaultdict(int),model="",cost=0.0)
        mo=d.get("model") or {}; cur["model"]=f"{mo.get('providerID','?')}/{mo.get('id','?')}"; cur["end"]=ts or cur["end"]
        tk=d.get("tokens") or {}; ca=tk.get("cache") or {}
        cur["tok"]["out"]+=tk.get("output",0) or 0; cur["tok"]["in"]+=tk.get("input",0) or 0; cur["tok"]["reason"]+=tk.get("reasoning",0) or 0
        cur["tok"]["out_billed"]+=(tk.get("output",0) or 0)+(tk.get("reasoning",0) or 0)
        cur["tok"]["cache_w"]+=ca.get("write",0) or 0; cur["tok"]["cache_r"]+=ca.get("read",0) or 0; cur["cost"]+=float(d.get("cost") or 0)
        for p in d.get("content") or []:
            if isinstance(p,dict) and p.get("type")=="tool":
                k=A.classify_write(p.get("name",""),(p.get("state") or {}).get("input"))
                if k=="guard": cur["kind"]="guard"
                elif k=="coord" and cur["kind"]!="guard": cur["kind"]="coord"
    if cur: out.append(cur)
    return out

def human_seconds(r):
    """felhasználói jelenlét alsó becslése: üzenettől a következő üzenetig, max 30 perc"""
    if not r["start"]: return 0
    endp=r["next_user"] or r["end"]
    if not endp or endp<r["start"]: return 0
    return min((endp-r["start"]).total_seconds(), GAP_CAP)

def incidents():
    rows=[]
    for f in sorted(glob.glob(os.path.join(HOME,".claude/projects/*/memory/feedback_*.md"))):
        txt=open(f,encoding="utf-8",errors="replace").read()
        name=os.path.basename(f)
        dates=sorted(set(re.findall(r"20\d\d-\d\d-\d\d",txt)))
        mod=re.search(r"modified:\s*(\S+)",txt); desc=re.search(r"description:\s*(.+)",txt)
        why=re.search(r"\*\*(Why|Miért)[^*]*\*\*:?\s*(.+)",txt)
        rows.append(dict(file=name, first=dates[0] if dates else "", last=dates[-1] if dates else "", mod=(mod.group(1)[:10] if mod else ""),
                         desc=(desc.group(1).strip() if desc else "")[:110], why=(why.group(2).strip() if why else "")[:160]))
    return rows

def main():
    ap=argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)),"adatkeres_20261213.md"))
    ap.add_argument("--cc-root", default=A.CC_ROOT); ap.add_argument("--oc-db", default=A.OC_DB)
    K.add_flags(ap, reject=False)
    a=ap.parse_args(); A.F.update(K.flags(a)); out=a.out
    if A.F["d2"]: A.MIRRORED.update(K.mirrored_cc_sessions(a.oc_db))
    R=rounds_cc(a.cc_root)+rounds_oc(a.oc_db)
    D=[r for r in R if r["kind"]]
    NEW=any(A.F.values())
    md=[f"# Adatkérés — védelmi körök részletes bontása · {datetime.date.today().isoformat()}"+(f" · {K.flag_label(A.F)}" if NEW else "")+"\n"]
    if A.SKIPPED: md.append(f"D2: {len(A.SKIPPED)} Claude Code JSONL kihagyva (OpenCode `claude-agent` tükör).\n")
    # 1-2 modellenként
    md.append("## 1–2. Védelmi (ŐR+KOORD) körök tokenjei és naplózott költsége szolgáltató/modell szerint\n")
    md.append("| Szolgáltató / modell | Forrás | Körök | Kimeneti tok. | Bemeneti tok. | Cache-írás | Cache-olvasás | Gondolkodás (OC) | Naplózott költség |\n|---|---|---|---|---|---|---|---|---|")
    agg=defaultdict(lambda: defaultdict(float))
    for r in D:
        k=(r["model"],r["src"]); agg[k]["n"]+=1; agg[k]["cost"]+=r["cost"]
        for t,v in r["tok"].items(): agg[k][t]+=v
    tot=defaultdict(float)
    for (mdl,src),v in sorted(agg.items(), key=lambda kv:-kv[1]["out"]):
        for t in ("n","out","in","cache_w","cache_r","reason","cost"): tot[t]+=v[t]
        md.append(f"| {mdl} | {src[:2]} | {int(v['n'])} | {int(v['out']):,} | {int(v['in']):,} | {int(v['cache_w']):,} | {int(v['cache_r']):,} | {int(v['reason']):,} | ${v['cost']:.2f} |")
    md.append(f"| **Összesen** | | {int(tot['n'])} | **{int(tot['out']):,}** | {int(tot['in']):,} | {int(tot['cache_w']):,} | {int(tot['cache_r']):,} | {int(tot['reason']):,} | **${tot['cost']:.2f}** |")
    if NEW: md.append(f"\nÖsszevethető kimeneti token a védelmi körökben (out_billed): **{int(sum(r['tok']['out_billed'] for r in D)):,}**\n")
    md.append("\n> A Claude Code „naplózott költség” a session saját cost-state becslése (API-listaár), a körökre a kimeneti token arányában osztva; előfizetésnél nem számla. "
              "Az OpenCode költségmező csak API-kulcsos szolgáltatónál (Vertex, OpenRouter, xAI) nem nulla; a ChatGPT-fiókos OpenAI és a Claude-előfizetéses körök 0-val szerepelnek. "
              "A Claude Code bemeneti token a cache miatt kicsi: a kontextus zöme cache-olvasás.\n")
    # 3 emberi idő
    md.append("## 3. Emberi jelenlét dokumentált minimuma a védelmi körökben\n")
    md.append("Mérés: a felhasználó üzenetétől a következő üzenetéig eltelt idő, 30 percnél levágva (szünet). Ez alatt a felhasználó a géppel foglalkozott (olvasott, várt, gondolkodott, kézzel javított). Alsó becslés: a naplón kívüli munka (tervezés, fájlok kézi szerkesztése más programban, külső egyeztetés) nincs benne.\n")
    md.append("| Forrás | Vödör | Körök | Emberi jelenlét (óra) | ebből gépi futásidő (óra) |\n|---|---|---|---|---|")
    T=defaultdict(float)
    for src in ("claude-code","opencode"):
        for kind in ("guard","coord"):
            rs=[r for r in D if r["src"]==src and r["kind"]==kind]
            if not rs: continue
            h=sum(human_seconds(r) for r in rs)/3600; g=sum(((r["end"]-r["start"]).total_seconds() for r in rs if r["end"] and r["start"] and r["end"]>r["start"]))/3600
            T["h"]+=h; T["g"]+=g; T["n"]+=len(rs)
            md.append(f"| {src} | {'ŐR' if kind=='guard' else 'KOORD'} | {len(rs)} | {h:.1f} | {g:.1f} |")
    md.append(f"| **Összesen** | | {int(T['n'])} | **{T['h']:.1f}** | {T['g']:.1f} |")
    bym=defaultdict(float)
    for r in D: bym[(r["src"],fmt(r["start"])[:7])]+=human_seconds(r)/3600
    md.append("\n| Forrás | Hónap | Emberi jelenlét (óra) |\n|---|---|---|")
    for (src,ym),h in sorted(bym.items()): md.append(f"| {src} | {ym} | {h:.1f} |")
    # 4 incidensek
    inc=incidents()
    md.append("\n## 4. A fejlesztéseket kiváltó dokumentált incidensek — a memória feedback-fájljai\n")
    md.append(f"{len(inc)} feedback-fájl. A dátum a fájlban szereplő legkorábbi/legutolsó dátum; a „miért” sor a fájl saját indoklása. A részletes, 9 típusos besorolás: `../ai_onallo_hibak_szabalyzat_audit_20261212.md` (63 szabály, 38 nevesített dátumozott esettel).\n")
    md.append("| Fájl | Első dátum | Utolsó | Leírás | Miért (kiváltó eset) |\n|---|---|---|---|---|")
    for r in sorted(inc, key=lambda r:r["first"]):
        md.append(f"| `{r['file']}` | {r['first']} | {r['last']} | {r['desc'].replace('|','/')} | {r['why'].replace('|','/')} |")
    open(out,"w",encoding="utf-8").write("\n".join(md)+"\n"); print("Kész:",out)

if __name__=="__main__": main()
