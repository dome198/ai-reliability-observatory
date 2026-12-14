#!/usr/bin/env python3 -I
"""
szabaly_koltseg.py — „Betöltötte a szabályt, nem tartotta be, rákérdeztek, újraolvasta, beismerte” — mérés.

Claude Code JSONL-naplókból, munkamenetenként:
  1. SZABÁLY-BETÖLTÉS: az `instructions` típusú csatolmány (CLAUDE.md + rules + rules-core + MEMORY.md
     stb.) mérete és hányszor került be (indulás + minden tömörítés után újra). Külön: skill-lista, meghívott
     skillek, hook-üzenetek (ezek is szabály-jellegű, minden körben fizetett tartalom).
  2. SZABÁLYFÁJL-ÚJRAOLVASÁS: Read/Grep/Bash eszközhívás, amely szabályfájlra mutat (rules, rules-core,
     rules-details, CLAUDE.md, MEMORY.md, memory/*.md, SKILL.md, rule-library, AGENTS.md), és a visszaolvasott
     szöveg mérete.
  3. SZ-ESEMÉNY (a kérdezett minta): a felhasználó rövid, saját üzenete szabályra hivatkozik („benne van a
     szabályzatban”, „nem olvastad?”, „le van írva”…), és a következő ≤3 asszisztensi körben vagy szabályfájl-
     újraolvasás, vagy hibabeismerés („igazad van”, „nem olvastam el”, „tényleg ott van”…) következik.
     Az esemény költsége = a felhasználói kör utáni asszisztensi kimeneti tokenek a következő felhasználói körig
     + az újraolvasott szabályszöveg tokenjei.

Tokenbecslés: karakter / 3 (magyar, ékezetes szövegre; megadható: --chars-per-token).
Árak: alapértelmezés Sonnet-osztályú publikus listaár (USD / 1M token): bemenet 3, cache-olvasás 0.30,
cache-írás 3.75, kimenet 15. FELTEVÉS, flaggel felülírható. Előfizetésnél ez nem számla, hanem a keret fogyása.

v3 (2026-12-13): D1 CC-üzenet-dedup a kimeneti tokenre; --oc-db megadásával a munkameneteket két csoportra bontja:
valódi Claude Code-munkamenet vs. OpenCode `claude-agent` SDK-tükör (naplo_kozos.py). Ez a mérés csak CC-naplót olvas,
ezért forrásközi dupla számolás itt nincs; a bontás a „Claude Code” címke pontosítása.
"""
import argparse, json, os, re, glob, datetime, sys
from collections import defaultdict
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import naplo_kozos as K

HOME=os.path.expanduser("~"); CC_ROOT=os.path.join(HOME,".claude","projects")
RULEFILE=re.compile(r"(rules|rules-core|rules-details|CLAUDE\.md|MEMORY\.md|/memory/[^\"]*\.md|SKILL\.md|rule-library|AGENTS\.md|RULES\.md|szabaly)", re.I)
USER_RULE_REF=re.compile(r"""(
 \bszab[aá]ly | \bmem[oó]ri[aá] | \bclaude\.md\b | \ble\s+van\s+[ií]rva\b | \bbenne\s+van\b | \bmeg\s+van\s+[ií]rva\b |
 \bolvastad\b | \bnem\s+olvasod\b | \bnem\s+olvastad\b | \butas[ií]t[aá]s(ban|ba)\b | \bskill(ben|be)\b | \bmi[eé]rt\s+nem\s+(k[oö]veted|tartod|alkalmazod|haszn[aá]lod)\b |
 \bmondtam\s+m[aá]r\b | \bh[aá]nyszor\b | \bmegint\s+nem\b | \bez\s+(m[aá]r\s+)?(le\s+van|benne\s+van|ott\s+van)
)""", re.I|re.X)
ADMIT_RULE=re.compile(r"""(
 \bigazad\s+van\b | \bnem\s+olvastam\b | \bt[eé]nyleg\s+(ott|benne)\s+van\b | \bval[oó]ban\s+(ott|benne)\s+van\b |
 \bott\s+van\s+a\s+szab[aá]ly | \bbenne\s+van\s+a\s+szab[aá]ly | \bnem\s+ellen[oő]riztem\b | \bnem\s+n[eé]ztem\s+meg\b |
 \bkihagytam\b | \bfigyelmen\s+k[ií]v[uü]l\s+hagytam\b | \bnem\s+alkalmaztam\b | \bnem\s+k[oö]vettem\b | \bnem\s+tartottam\s+be\b |
 \beln[eé]z[eé]st\b | \bhib[aá]ztam\b | \bt[eé]vedtem\b
)""", re.I|re.X)
SYSTEM_INJECTED=("<system-reminder>","<task-notification>","<command-name>","<pasted_content","This session is being continued","<local-command")

def txt_of(c):
    if isinstance(c,str): return c
    if isinstance(c,list):
        out=[]
        for b in c:
            if isinstance(b,dict):
                if b.get("type")=="text": out.append(b.get("text",""))
                elif b.get("type")=="tool_result": out.append(txt_of(b.get("content")))
        return "\n".join(out)
    return ""
def ts(d):
    t=d.get("timestamp")
    try: return datetime.datetime.fromisoformat(t.replace("Z","+00:00")) if t else None
    except Exception: return None
def fmt(t): return t.astimezone().strftime("%Y-%m-%d %H:%M") if t else ""

def analyze(path, cpt, d1=False):
    dd=K.CCMsgDedup(d1)
    r=dict(session=os.path.basename(path)[:-6], first=None, model="",
           instr_chars=0, instr_n=0, skill_chars=0, invoked_chars=0, hook_chars=0, hook_n=0,
           api_calls=0, out_tokens=0, cost_usd=0.0,
           rule_reads=0, rule_read_chars=0, sz_events=[], sz_out_tokens=0, sz_read_chars=0)
    pending={}  # tool_use id -> is rule read
    window=0; cur=None  # SZ-ablak állapot
    with open(path,encoding="utf-8",errors="replace") as fh:
        for line in fh:
            try: d=json.loads(line)
            except Exception: continue
            t=d.get("type"); when=ts(d)
            if when and not r["first"]: r["first"]=when
            if t=="attachment":
                a=d.get("attachment") or {}; at=a.get("type"); n=len(json.dumps(a,ensure_ascii=False))
                if at=="instructions": r["instr_chars"]+=n; r["instr_n"]+=1
                elif at=="skill_listing": r["skill_chars"]+=n
                elif at=="invoked_skills": r["invoked_chars"]+=n
                elif at in ("hook_additional_context","hook_success","hook_system_message"): r["hook_chars"]+=n; r["hook_n"]+=1
                continue
            if t=="api-request": r["api_calls"]+=1; continue
            if t=="cost-state": r["cost_usd"]=d.get("totalCostUSD",0.0) or 0.0; continue
            m=d.get("message")
            if not isinstance(m,dict): continue
            c=m.get("content")
            if t=="assistant":
                if m.get("model"): r["model"]=m["model"]
                ot=((m.get("usage") or {}).get("output_tokens",0) or 0) if dd.first(m.get("id")) else 0; r["out_tokens"]+=ot
                text=txt_of(c)
                if isinstance(c,list):
                    for b in c:
                        if isinstance(b,dict) and b.get("type")=="tool_use" and b.get("name") in ("Read","Grep","Bash","Glob"):
                            s=json.dumps(b.get("input"),ensure_ascii=False)
                            if RULEFILE.search(s): pending[b.get("id")]=True; r["rule_reads"]+=1
                            if cur is not None and RULEFILE.search(s): cur["reread"]=True
                if cur is not None:
                    cur["out"]+=ot; window+=1
                    if ADMIT_RULE.search(text): cur["admit"]=True; cur["admit_txt"]=ADMIT_RULE.search(text).group(0)
                    if window>3 and not (cur["admit"] or cur["reread"]): cur=None
            elif t=="user":
                if d.get("isMeta"): continue
                is_tr=isinstance(c,list) and any(isinstance(b,dict) and b.get("type")=="tool_result" for b in c)
                if is_tr:
                    for b in c:
                        if isinstance(b,dict) and b.get("type")=="tool_result" and b.get("tool_use_id") in pending:
                            n=len(txt_of(b.get("content"))); r["rule_read_chars"]+=n
                            if cur is not None: cur["read_chars"]+=n
                    continue
                text=txt_of(c)
                if any(tag in text for tag in SYSTEM_INJECTED): continue
                # előző SZ-ablak zárása
                if cur is not None:
                    if cur["admit"] or cur["reread"]:
                        r["sz_events"].append(cur); r["sz_out_tokens"]+=cur["out"]; r["sz_read_chars"]+=cur["read_chars"]
                    cur=None
                if len(text)<=600 and USER_RULE_REF.search(text):
                    mm=USER_RULE_REF.search(text); s=max(0,mm.start()-70)
                    cur=dict(ts=when, snippet=text[s:mm.end()+70].replace("\n"," ").strip(), out=0, read_chars=0, admit=False, reread=False, admit_txt=""); window=0
    if cur is not None and (cur["admit"] or cur["reread"]):
        r["sz_events"].append(cur); r["sz_out_tokens"]+=cur["out"]; r["sz_read_chars"]+=cur["read_chars"]
    return r

def main():
    ap=argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=CC_ROOT); ap.add_argument("--out", required=True)
    ap.add_argument("--chars-per-token", type=float, default=3.0)
    ap.add_argument("--p-in", type=float, default=3.0); ap.add_argument("--p-cache-read", type=float, default=0.30)
    ap.add_argument("--p-cache-write", type=float, default=3.75); ap.add_argument("--p-out", type=float, default=15.0)
    ap.add_argument("--oc-db", default="", help="OpenCode sqlite: a tükör-munkamenetek megjelöléséhez (bontás)")
    K.add_flags(ap, mirror=False, toolnorm=False, reject=False)
    a=ap.parse_args(); cpt=a.chars_per_token; f=K.flags(a)
    mirrored=K.mirrored_cc_sessions(a.oc_db) if a.oc_db else set()
    rows=[analyze(p,cpt,f["d1"]) for p in sorted(glob.glob(os.path.join(a.root,"*","*.jsonl")))]
    rows=[r for r in rows if r["api_calls"]>0]
    rows.sort(key=lambda r:r["first"] or datetime.datetime.min.replace(tzinfo=datetime.timezone.utc))
    T=lambda k: sum(r[k] for r in rows)
    tok=lambda ch: ch/cpt
    # szabály-tokenek jelenléte minden API-hívásban: egyszeri cache-írás + (hívás-1) cache-olvasás, betöltésenként
    rule_tok_per_inj=[(r["instr_chars"]/max(1,r["instr_n"]))/cpt for r in rows if r["instr_n"]]
    avg_rule_tok=sum(rule_tok_per_inj)/len(rule_tok_per_inj) if rule_tok_per_inj else 0
    carry_cost=0.0; carry_tok=0.0
    for r in rows:
        if not r["instr_n"]: continue
        per=(r["instr_chars"]/r["instr_n"])/cpt            # egy betöltés tokenje
        carry_tok+= per*r["api_calls"]                      # ennyi szabály-token ült a kontextusban hívásonként összesen
        carry_cost+= per*r["instr_n"]*a.p_cache_write/1e6 + per*max(0,r["api_calls"]-r["instr_n"])*a.p_cache_read/1e6
    hook_tok=tok(T("hook_chars")); skill_tok=tok(T("skill_chars")+T("invoked_chars"))
    reread_tok=tok(T("rule_read_chars")); reread_cost=reread_tok*a.p_in/1e6
    n_sz=sum(len(r["sz_events"]) for r in rows); sz_out=T("sz_out_tokens"); sz_read=tok(T("sz_read_chars"))
    sz_cost=sz_out*a.p_out/1e6 + sz_read*a.p_in/1e6
    n_admit=sum(1 for r in rows for e in r["sz_events"] if e["admit"]); n_reread=sum(1 for r in rows for e in r["sz_events"] if e["reread"])
    d0=min(r["first"] for r in rows if r["first"]); d1=max(r["first"] for r in rows if r["first"])
    md=[f"# Szabály-költség mérés — {datetime.date.today().isoformat()} · Claude Code naplók · {len(rows)} munkamenet · {fmt(d0)[:10]} → {fmt(d1)[:10]}"+(f" · {K.flag_label(f)}" if any(f.values()) or mirrored else "")+"\n",
        f"Tokenbecslés: {cpt:g} karakter/token. Árak (USD/1M, FELTEVÉS, Sonnet-osztály): bemenet {a.p_in}, cache-olvasás {a.p_cache_read}, cache-írás {a.p_cache_write}, kimenet {a.p_out}. Előfizetésnél nem számla, a keret fogyása.\n",
        "## 1. A szabályzat betöltése és hordozása\n",
        "| Mutató | Érték |\n|---|---|",
        f"| `instructions` csatolmány (CLAUDE.md+rules+rules-core+MEMORY…) betöltések száma | {T('instr_n')} ({len(rows)} indulás + tömörítés utáni újratöltések) |",
        f"| Egy betöltés átlagos mérete | {avg_rule_tok:,.0f} token |",
        f"| API-hívások összesen | {T('api_calls'):,} |",
        f"| Szabály-token a kontextusban, hívásonként összegezve | {carry_tok:,.0f} token |",
        f"| Ennek költsége (1× cache-írás betöltésenként + cache-olvasás minden további hívásnál) | ${carry_cost:,.2f} |",
        f"| Skill-lista + meghívott skillek szövege (szintén szabály-jellegű) | {skill_tok:,.0f} token |",
        f"| Hook-üzenetek ({T('hook_n'):,} db, minden körben beszúrva) | {hook_tok:,.0f} token |",
        "\n## 2. Szabályfájl-újraolvasás eszközhívással\n",
        "| Mutató | Érték |\n|---|---|",
        f"| Read/Grep/Bash hívás szabályfájlra | {T('rule_reads'):,} |",
        f"| Visszaolvasott szabályszöveg | {reread_tok:,.0f} token (${reread_cost:,.2f} bemeneti áron) |",
        f"| Ebből olyan szöveg, ami a betöltött `instructions`-ben már benne volt | nem különíthető el gépileg; a rules/rules-core/CLAUDE.md/MEMORY.md olvasások ilyenek |",
        "\n## 3. SZ-esemény: „benne van a szabályban” → újraolvasás / beismerés\n",
        "| Mutató | Érték |\n|---|---|",
        f"| SZ-esemény (felhasználó szabályra hivatkozik, és ≤3 körön belül újraolvasás vagy beismerés jön) | **{n_sz}** |",
        f"| ebből beismeréssel | {n_admit} |",
        f"| ebből szabályfájl-újraolvasással | {n_reread} |",
        f"| Az SZ-események asszisztensi kimeneti tokenjei (a következő felhasználói körig) | {sz_out:,} |",
        f"| Az SZ-eseményekben újraolvasott szabályszöveg | {sz_read:,.0f} token |",
        f"| SZ-események közvetlen költsége | ${sz_cost:,.2f} |",
        f"| Munkamenetek SZ-eseménnyel | {sum(1 for r in rows if r['sz_events'])} / {len(rows)} |",
        "\n> Az SZ-szám alsó becslés: csak ott számol, ahol a felhasználó szóban hivatkozott a szabályra. Ahol csak megszakított vagy újrakérte a feladatot, az a napló-audit I/C jele alatt van.\n",
        "\n## 4. SZ-események listája (helyi, a tulajdonosnak)\n",
        "| Idő | Munkamenet | Modell | Felhasználó (részlet) | Beismerés | Újraolvasás | Kim. token utána |\n|---|---|---|---|---|---|---|"]
    for r in rows:
        for e in r["sz_events"]:
            md.append(f"| {fmt(e['ts'])} | `{r['session'][:8]}` | {r['model'].replace('claude-','')} | {e['snippet'][:150]} | {e['admit_txt'] or '–'} | {'igen' if e['reread'] else '–'} | {e['out']:,} |")
    md.append("\n## 5. Munkamenetenként\n")
    md.append("| Kezdés | Munkamenet | Modell | API-hívás | Szabály-betöltés | Betöltés tok. | Szabályfájl-olvasás | SZ | Költség (cost-state) |\n|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        md.append(f"| {fmt(r['first'])} | `{r['session'][:8]}` | {r['model'].replace('claude-','')} | {r['api_calls']} | {r['instr_n']} | {r['instr_chars']/cpt:,.0f} | {r['rule_reads']} | {len(r['sz_events'])} | ${r['cost_usd']:.2f} |")
    if mirrored:
        md.append("\n## 6. Bontás: valódi Claude Code vs. OpenCode `claude-agent` SDK-tükör\n")
        md.append("| Csoport | Munkamenet | API-hívás | Szabály-betöltés | Szabály-token a kontextusban (hívásonként összegezve) | Kimeneti token |\n|---|---|---|---|---|---|")
        for lab,grp in (("valódi Claude Code",[r for r in rows if r["session"] not in mirrored]),("OpenCode SDK-tükör",[r for r in rows if r["session"] in mirrored])):
            ct=sum((r["instr_chars"]/r["instr_n"])/cpt*r["api_calls"] for r in grp if r["instr_n"])
            md.append(f"| {lab} | {len(grp)} | {sum(r['api_calls'] for r in grp):,} | {sum(r['instr_n'] for r in grp)} | {ct:,.0f} | {sum(r['out_tokens'] for r in grp):,} |")
    open(a.out,"w",encoding="utf-8").write("\n".join(md)+"\n"); print("Kész:",a.out)

if __name__=="__main__": main()
