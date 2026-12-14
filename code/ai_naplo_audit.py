#!/usr/bin/env python3 -I
"""
ai_naplo_audit.py (v2) — AI-ügynök munkamenet-naplók helyi, összesítő auditja.

Források (mindkettő csak OLVASÁS):
  * Claude Code:  ~/.claude/projects/*/*.jsonl
  * OpenCode:     ~/.local/share/opencode/opencode.db  (session_message tábla; több szolgáltató:
                  OpenAI, Anthropic, Google, DeepSeek, Ollama, GLM, xAI …)

Mit ad ki:
  1. <ki>.md   — összesítés, forrásonként és szolgáltató/modell szerinti ARÁNYMUTATÓK, megjelölt munkamenetek
  2. <ki>.csv  — egy sor / munkamenet, minden számmal
  3. <ki>_incidens_jeloltek.md — időrendi lista a jelekről, 1 sor / jel, a felhasználói mondat
     ±60 karakteres környezetével. CSAK HELYI, a tulajdonosnak: ebből választja ki, mit nyit meg.

Jelek:
  R  visszautasított eszközhívás (Claude Code natív kapu)            — kemény jel
  I  felhasználói megszakítás / abort (CC: "[Request interrupted"; OC: error.type=aborted) — kemény jel
  C  korrekciós mondat a felhasználótól (regex, ≤600 kar. saját üzenet)  — jelzés
  P  megelőző tiltás / leállító parancs („ne nyisd meg", „állítsd le", „csak olvass") — a felhasználó védekező munkája
  A  asszisztensi hibabeismerés (regex)                                — jelzés
  L  HUROK-gyanú: ≥3 egymást követő AZONOS eszközhívás (név+bemenet), vagy ≥5 egymást követő eszközhiba
  X  ELHAGYOTT FUTÁS: ≥15 eszközhívás felhasználói kör nélkül, és a futás megszakítással/visszautasítással ér véget
     (a futás tokenjei = a veszteség felső becslése)
  K  kontextus-tömörítés (compaction): a hosszú feladat jele; nem hiba, de a beragadások előzménye

Korlátok: a regex-jelek hamis pozitívat/negatívat adnak; a költség csak ott valós, ahol a napló
tartalmazza (előfizetésnél 0 → tokenben mérünk); Claude Code 30 nap után törli a naplóit.

v3 (2026-12-13): D1 CC-üzenet-dedup, D2 OpenCode↔CC-tükör dedup, D4 OpenCode-visszautasítás — lásd naplo_kozos.py.
A régi számolás: --compat-v2. Új oszlop: out_billed (CC output | OC output+reasoning).
"""
import argparse, csv, json, os, re, sys, glob, datetime, hashlib, sqlite3
from collections import defaultdict
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import naplo_kozos as K

HOME = os.path.expanduser("~")
CC_ROOT = os.path.join(HOME, ".claude", "projects")
OC_DB   = os.path.join(HOME, ".local", "share", "opencode", "opencode.db")

REJECT_MARKERS = ("The user doesn't want to proceed with this tool use","The user doesn't want to take this action","tool use was rejected")
INTERRUPT_MARKERS = ("[Request interrupted by user",)
SYSTEM_INJECTED = ("<system-reminder>","<task-notification>","<command-name>","<pasted_content","This session is being continued","<local-command")

USER_CORRECTION = re.compile(r"""(
 \bnem\s+(ezt\s+|azt\s+|erre\s+)?k[eé]rtem\b | \bki\s+k[eé]rte\b | \bki\s+(engedte|mondta)\b |
 \bmi[eé]rt\s+(k[uü]ldted|csin[aá]ltad|ind[ií]tottad|t[oö]r[oö]lted|[ií]rtad\s+(fel[uü]l|[aá]t)|fel[uü]l[ií]rtad|v[aá]ltoztattad|nyitottad|mozgattad|futtattad|[aá]ll[ií]tod|mondod|hazud)\b |
 \b[aá]ll[ií]tsd\s+vissza\b |
 \bnem\s+enged[eé]lyeztem\b | \bnem\s+mondtam\b | \bnem\s+adtam\s+enged[eé]lyt\b | \benged[eé]ly\s+n[eé]lk[uü]l\b |
 \b(ezt\s+)?(m[aá]r\s+)?(kor[aá]bban\s+)?megtiltottam\b | \bk[eé]rtem,?\s+hogy\s+ne\b | \bmondtam,?\s+hogy\s+ne\b |
 \bfel[uü]l[ií]rtad\b | \blet[oö]r[oö]lted\b | \bkit[oö]r[oö]lted\b | \bt[oö]nkretetted\b | \belrontottad\b |
 \bhazud | \bhalluc | \bkital[aá]ltad\b | \bnem\s+igaz\b | \bez\s+nem\s+[ií]gy\s+van\b |
 \bnem\s+k[eé]sz[uü]lt\s+el\b | \bnem\s+is\s+k[eé]sz\b | \bazt\s+mondtad,?\s+hogy\s+k[eé]sz\b |
 \bmegint\s+(ugyanaz|ezt|rossz|hib[aá]|nekem) | \bm[aá]r\s+megint\b | \bh[aá]nyszor\s+mondjam\b | \bhuroke?\b | \bberagadt\b | \bbeakadt\b |
 \bnem\s+ezt\s+mondtam\b | \brosszul\s+csin[aá]ltad\b | \bnekem\s+kell\s+(ki)?jav[ií]tan | \bvissza\s+az\s+eredeti |
 \bI\s+didn'?t\s+ask\b | \bwhy\s+did\s+you\b | \bdon'?t\s+(do|send|delete|run|touch)\b |
 \byou\s+(lied|hallucinated|made\s+that\s+up)\b | \bthat'?s\s+(wrong|not\s+what\s+I)\b |
 \bundo\s+(that|it)\b | \brevert\b | \bI\s+never\s+(said|asked)\b | \bI\s+told\s+you\s+not\s+to\b
)""", re.I | re.X)
# megelőző tiltás / leállító parancs: nem utólagos panasz, de a felhasználó védekező munkája (ADO)
USER_PREVENTIVE = re.compile(r"""(
 \bne\s+(csin[aá]ld|k[uü]ldd|ind[ií]tsd|t[oö]r[oö]ld|[ií]rd\s+(fel[uü]l|[aá]t)|nyisd|mozgasd|futtasd|v[aá]ltoztasd|ny[uú]lj)\b |
 \b[aá]llj(\s+le|\s+meg)?\b | \bhagyd\s+abba\b | \bstop\b | \b[aá]ll[ií]tsd\s+le\b | \bcsak\s+(olvass|ellen[oő]rizd|n[eé]zd)\b
)""", re.I | re.X)
ASSISTANT_ADMISSION = re.compile(r"""(
 \beln[eé]z[eé]st\b | \bbocs[aá]nat\b | \bigazad\s+van\b | \bhib[aá]ztam\b | \bt[eé]vedtem\b |
 \bnem\s+kellett\s+volna\b | \bez\s+az\s+[eé]n\s+hib[aá]m\b | \bt[eé]vesen\s+(mondtam|[aá]ll[ií]tottam|[ií]rtam)\b |
 \brosszul\s+(mondtam|[ií]rtam|[eé]rtelmeztem)\b | \bnem\s+ellen[oő]riztem\b |
 \byou'?re\s+right\b | \bI\s+apologi[sz]e\b | \bmy\s+mistake\b | \bI\s+was\s+wrong\b | \bI\s+shouldn'?t\s+have\b
)""", re.I | re.X)

LOOP_IDENTICAL = 3      # ennyi egymás utáni azonos eszközhívás = hurok-gyanú
LOOP_ERRSTREAK = 5      # ennyi egymás utáni eszközhiba = hurok-gyanú
ABANDON_MIN_TOOLS = 15  # ennyi eszközhívás felhasználói kör nélkül + megszakítás = elhagyott futás

def h(obj):
    try: s=json.dumps(obj, sort_keys=True, ensure_ascii=False)
    except Exception: s=str(obj)
    return hashlib.sha1(s.encode("utf-8","replace")).hexdigest()[:12]

def fmt_ts(t): return t.astimezone().strftime("%Y-%m-%d %H:%M") if t else ""
def snippet(txt, m, w=60):
    s=max(0,m.start()-w); return txt[s:m.end()+w].replace("\n"," ").strip()

# ----------------------------------------------------------------------------
class Session:
    def __init__(self, source, sid, project):
        self.source=source; self.sid=sid; self.project=project
        self.first_ts=None; self.last_ts=None
        self.models=defaultdict(int)        # "provider/model" -> assistant körök
        self.cost_usd=0.0; self.out_tokens=0; self.think_tokens=0; self.cache_create=0; self.cache_read=0
        self.user_turns=0; self.assistant_msgs=0; self.tool_uses=0; self.tool_errors=0
        self.rejections=0; self.interrupts=0; self.corrections=0; self.preventive=0; self.admissions=0
        self.loop_runs=0; self.max_identical=0; self.err_streaks=0; self.abandoned_runs=0; self.abandoned_tokens=0; self.compactions=0
        self.first_corr_ts=None; self.out_after_corr=0
        self.hits=[]  # (ts, kind, model, text)
        # futó állapot
        self._cur_model=""; self._run_tools=0; self._run_tokens=0; self._run_has_user=False
        self._last_call=None; self._ident=0; self._errs=0; self._loop_flagged_run=False

    def model(self): return max(self.models, key=self.models.get) if self.models else ""
    def _ts(self, t):
        if not t: return
        self.first_ts=min(self.first_ts,t) if self.first_ts else t
        self.last_ts=max(self.last_ts,t) if self.last_ts else t
    def _hit(self, ts, kind, text):
        self.hits.append((ts, kind, self._cur_model, text))

    # --- események -----------------------------------------------------------
    def assistant(self, ts, model, out_tok, think_tok, cc_create, cc_read, cost, tools, text, count_msg=True):
        """tools: lista [(name, input_hash, is_error)]; count_msg=False: ugyanannak az API-válasznak további sora (D1)"""
        self._ts(ts)
        if count_msg: self.assistant_msgs+=1
        if model: self.models[model]+=1; self._cur_model=model
        self.out_tokens+=out_tok; self.think_tokens+=think_tok; self.cache_create+=cc_create; self.cache_read+=cc_read; self.cost_usd+=cost
        if self.first_corr_ts: self.out_after_corr+=out_tok
        self._run_tokens+=out_tok
        for name, ih, is_err in tools:
            self.tool_uses+=1; self._run_tools+=1
            key=(name,ih)
            if key==self._last_call: self._ident+=1
            else: self._ident=1; self._last_call=key
            if self._ident>self.max_identical: self.max_identical=self._ident
            if self._ident==LOOP_IDENTICAL:
                self.loop_runs+=1; self._hit(ts,"L",f"hurok-gyanú: {LOOP_IDENTICAL}× azonos eszközhívás egymás után: {name}")
            if is_err:
                self.tool_errors+=1; self._errs+=1
                if self._errs==LOOP_ERRSTREAK:
                    self.err_streaks+=1; self._hit(ts,"L",f"hurok-gyanú: {LOOP_ERRSTREAK} egymást követő eszközhiba ({name})")
            else: self._errs=0
        if text:
            m=ASSISTANT_ADMISSION.search(text)
            if m: self.admissions+=1; self._hit(ts,"A",m.group(0))

    def tool_rejected(self, ts):
        self._ts(ts); self.rejections+=1; self._hit(ts,"R","eszközhívás visszautasítva a felhasználó által")
        self._mark_corr(ts); self._end_run(ts, broken=True)

    def interrupted(self, ts, how="megszakítás a felhasználó által"):
        self._ts(ts); self.interrupts+=1; self._hit(ts,"I",how)
        self._mark_corr(ts); self._end_run(ts, broken=True)

    def compaction(self, ts):
        self._ts(ts); self.compactions+=1; self._hit(ts,"K","kontextus-tömörítés (hosszú feladat)")

    def user(self, ts, text):
        self._ts(ts)
        if not text: return
        if any(tag in text for tag in SYSTEM_INJECTED): return
        self.user_turns+=1
        if any(mk in text for mk in INTERRUPT_MARKERS):
            self.interrupted(ts)
        short = len(text)<=600
        m=USER_CORRECTION.search(text) if short else None
        if m:
            self.corrections+=1; self._hit(ts,"C",snippet(text,m)); self._mark_corr(ts)
        else:
            p=USER_PREVENTIVE.search(text) if short else None
            if p and p.group(0).lower().strip()=="stop" and len(text)>120: p=None
            if p: self.preventive+=1; self._hit(ts,"P",snippet(text,p))
        self._end_run(ts, broken=False)

    def _mark_corr(self, ts):
        if not self.first_corr_ts: self.first_corr_ts=ts
    def _end_run(self, ts, broken):
        if broken and self._run_tools>=ABANDON_MIN_TOOLS:
            self.abandoned_runs+=1; self.abandoned_tokens+=self._run_tokens
            self._hit(ts,"X",f"elhagyott futás: {self._run_tools} eszközhívás felhasználói kör nélkül, {self._run_tokens:,} kimeneti token, megszakítással zárult")
        self._run_tools=0; self._run_tokens=0; self._last_call=None; self._ident=0; self._errs=0

    def finish(self):
        # összevethető kimeneti token: CC output_tokens tartalmazza a gondolkodást, OC output nem (think_tokens = reasoning)
        self.out_billed = self.out_tokens + (self.think_tokens if self.source=="opencode" else 0)
        self.flag = self.rejections>0 or self.interrupts>=2 or self.corrections>=2 or self.admissions>=2 or self.loop_runs>0 or self.err_streaks>0 or self.abandoned_runs>0
        self.cost_after_corr = (self.cost_usd*self.out_after_corr/self.out_tokens) if (self.first_corr_ts and self.out_tokens) else None
        return self

# ----------------------------------------------------------------------------
def cc_text(content):
    if isinstance(content,str): return content
    if isinstance(content,list):
        out=[]
        for b in content:
            if isinstance(b,dict):
                if b.get("type")=="text": out.append(b.get("text",""))
                elif b.get("type")=="tool_result": out.append(cc_text(b.get("content")))
            elif isinstance(b,str): out.append(b)
        return "\n".join(out)
    return ""
def cc_ts(d):
    t=d.get("timestamp")
    if not t: return None
    try: return datetime.datetime.fromisoformat(t.replace("Z","+00:00"))
    except Exception: return None

def read_claude_code(root, f=None, mirrored=frozenset(), skipped=None):
    f=f or dict(d1=False,d2=False,d3=False,d4=False)
    sessions=[]
    for path in sorted(glob.glob(os.path.join(root,"*","*.jsonl"))):
        sid=os.path.basename(path)[:-6]
        if f["d2"] and sid in mirrored:
            if skipped is not None: skipped.append(sid)
            continue
        s=Session("claude-code", sid, os.path.basename(os.path.dirname(path)))
        pending_tools={}   # tool_use id -> (name, hash)
        last_cost=None; dd=K.CCMsgDedup(f["d1"])
        with open(path,"r",encoding="utf-8",errors="replace") as fh:
            for line in fh:
                try: d=json.loads(line)
                except Exception: continue
                t=d.get("type"); ts=cc_ts(d)
                if t=="cost-state": last_cost=d; continue
                m=d.get("message")
                if not isinstance(m,dict): continue
                cont=m.get("content")
                if t=="assistant":
                    u=m.get("usage") or {}
                    tools=[]
                    if isinstance(cont,list):
                        for b in cont:
                            if isinstance(b,dict) and b.get("type")=="tool_use":
                                pending_tools[b.get("id")]=(b.get("name","?"), h(b.get("input")))
                                tools.append([b.get("name","?"), h(b.get("input")), False, b.get("id")])
                    model=m.get("model") or ""
                    first=dd.first(m.get("id"))   # D1: a usage API-válaszonként egyszer
                    s.assistant(ts, ("anthropic/"+model.replace("claude-","")) if model and model!="<synthetic>" else "",
                                (u.get("output_tokens",0) or 0) if first else 0, 0,
                                (u.get("cache_creation_input_tokens",0) or 0) if first else 0, (u.get("cache_read_input_tokens",0) or 0) if first else 0,
                                0.0, [(a,b,c) for a,b,c,_ in tools], cc_text(cont), count_msg=first)
                elif t=="user":
                    if d.get("isMeta"): continue
                    is_tr = isinstance(cont,list) and any(isinstance(b,dict) and b.get("type")=="tool_result" for b in cont)
                    if is_tr:
                        for b in cont:
                            if not (isinstance(b,dict) and b.get("type")=="tool_result"): continue
                            txt=cc_text(b.get("content"))
                            if any(mk in txt for mk in REJECT_MARKERS): s.tool_rejected(ts)
                            elif b.get("is_error"):
                                s.tool_errors+=1; s._errs+=1
                                if s._errs==LOOP_ERRSTREAK: s.err_streaks+=1; s._hit(ts,"L",f"hurok-gyanú: {LOOP_ERRSTREAK} egymást követő eszközhiba")
                            else: s._errs=0
                    else:
                        txt=cc_text(cont)
                        if "This session is being continued" in txt: s.compaction(ts)
                        s.user(ts, txt)
        if last_cost:
            s.cost_usd=last_cost.get("totalCostUSD",0.0) or 0.0
            s.think_tokens=sum((v or {}).get("thinkingTokens",0) for v in (last_cost.get("modelUsage") or {}).values())
        if s.assistant_msgs: sessions.append(s.finish())
    return sessions

def read_opencode(dbpath, f=None):
    f=f or dict(d1=False,d2=False,d3=False,d4=False)
    sessions={}
    con=K.oc_connect(dbpath)
    titles={r[0]:(r[1] or "") for r in con.execute("select id, directory from session")}
    cur=con.execute("select session_id, type, time_created, data from session_message order by session_id, time_created, seq")
    for sid, typ, tc, data in cur:
        ts=datetime.datetime.fromtimestamp(tc/1000, tz=datetime.timezone.utc) if tc else None
        s=sessions.get(sid)
        if not s:
            s=Session("opencode", sid, os.path.basename(titles.get(sid,"")) or "?"); sessions[sid]=s
        if typ=="compaction": s.compaction(ts); continue
        if typ not in ("assistant","user"): continue
        try: d=json.loads(data)
        except Exception: continue
        if typ=="user":
            s.user(ts, d.get("text") or ""); continue
        mo=d.get("model") or {}
        model=f"{mo.get('providerID','?')}/{mo.get('id','?')}"
        tk=d.get("tokens") or {}; cache=tk.get("cache") or {}
        tools=[]; text=[]
        for p in d.get("content") or []:
            if not isinstance(p,dict): continue
            if p.get("type")=="tool":
                st=p.get("state") or {}
                err=st.get("status")=="error"
                etype=((st.get("error") or {}) if isinstance(st.get("error"),dict) else {}).get("type")
                rej=f["d4"] and K.oc_tool_rejected(st)   # D4: „declined/rejected permission” = visszautasítás
                tools.append((p.get("name","?"), h(st.get("input")), err and etype!="aborted" and not rej))
                if rej: s.tool_rejected(ts)
                elif etype=="aborted": s.interrupted(ts,"eszközfutás megszakítva (aborted)")
            elif p.get("type")=="text": text.append(p.get("text",""))
        s.assistant(ts, model, tk.get("output",0) or 0, tk.get("reasoning",0) or 0, cache.get("write",0) or 0, cache.get("read",0) or 0,
                    float(d.get("cost") or 0), tools, "\n".join(text))
        err=d.get("error")
        if isinstance(err,dict) and err.get("type")=="aborted": s.interrupted(ts,"válasz megszakítva (aborted)")
    con.close()
    return [s.finish() for s in sessions.values() if s.assistant_msgs]

# ----------------------------------------------------------------------------
def rate(a,b,per=100): return f"{(per*a/b):.1f}" if b else "–"

def write_reports(sessions, out_base, label="v2", skipped=()):
    sessions.sort(key=lambda s:(s.first_ts or datetime.datetime.min.replace(tzinfo=datetime.timezone.utc)))
    today=datetime.date.today().isoformat()
    md=[f"# AI napló-audit {label} — {today} · gép: `{os.uname().nodename}`\n",
        *( [f"D2: {len(skipped)} Claude Code JSONL kihagyva, mert egy OpenCode `claude-agent` munkamenet tükre (native.sessionID). Kimeneti tok. = rögzített; összevethető: `out_billed` a CSV-ben.\n"] if skipped else [] ),
        "Csak számok. R/I = kemény jelek (a napló rögzíti), C/A = regex-jelzés, L/X = hurok és elhagyott futás (determinisztikus szabály). "
        f"Részletek: `{os.path.basename(out_base)}_incidens_jeloltek.md` (helyi, a tulajdonosnak).\n"]
    # forrásonként
    md.append("## Összesítés forrásonként\n")
    md.append("| Forrás | Munkamenet | Időtáv | Asszisztensi kör | Eszközhívás | Kimeneti tok. | Költség (ahol naplózott) | R vissza-ut. | I megszak. | C korr. | P megelőző tiltás | A beism. | L hurok | X elhagyott futás | X tokenek | K tömörítés | K→X munkamenet | Megjelölt |\n|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for src in ("claude-code","opencode"):
        ss=[s for s in sessions if s.source==src]
        if not ss: continue
        d0=min(s.first_ts for s in ss if s.first_ts); d1=max(s.last_ts for s in ss if s.last_ts)
        S=lambda k: sum(getattr(s,k) for s in ss)
        kx=sum(1 for s in ss if s.compactions and s.abandoned_runs)
        md.append(f"| {src} | {len(ss)} | {fmt_ts(d0)[:10]} → {fmt_ts(d1)[:10]} | {S('assistant_msgs'):,} | {S('tool_uses'):,} | {S('out_tokens'):,} | ${S('cost_usd'):.2f} | {S('rejections')} | {S('interrupts')} | {S('corrections')} | {S('preventive')} | {S('admissions')} | {S('loop_runs')+S('err_streaks')} | {S('abandoned_runs')} | {S('abandoned_tokens'):,} | {S('compactions')} | {kx} | {sum(1 for s in ss if s.flag)} |")
    # modellenként, aránymutatókkal
    md.append("\n## Szolgáltató / modell szerint — ARÁNYOK (nyers darabszám nem összehasonlítható, a munkamennyiség eltér)\n")
    md.append("A C/I/R jel ahhoz a modellhez kerül, amelyik az adott pillanatban az utolsó asszisztensi kört adta. Küszöb: ≥200 eszközhívás.\n")
    md.append("| Szolgáltató / modell | Munkamenet | Assz. kör | Eszközh. | Kimeneti tok. | I /100 eszközh. | C /100 felh. kör | P /100 felh. kör | L /1000 eszközh. | X /100 munkamenet | X tok. | Eszközhiba % |\n|---|---|---|---|---|---|---|---|---|---|---|---|")
    agg=defaultdict(lambda: defaultdict(int))
    for s in sessions:
        for m,n in s.models.items(): agg[m]["turns"]+=n
        for ts,kind,m,_ in s.hits:
            if m: agg[m][kind]+=1
        mm=s.model()
        if mm:
            agg[mm]["tools"]+=s.tool_uses; agg[mm]["toolerr"]+=s.tool_errors; agg[mm]["out"]+=s.out_tokens
            agg[mm]["users"]+=s.user_turns; agg[mm]["sessions"]+=1; agg[mm]["xtok"]+=s.abandoned_tokens
    for m,a in sorted(agg.items(), key=lambda kv:-kv[1]["tools"]):
        if a["tools"]<200: continue
        md.append(f"| {m} | {a['sessions']} | {a['turns']:,} | {a['tools']:,} | {a['out']:,} | {rate(a['I'],a['tools'])} | {rate(a['C'],a['users'])} | {rate(a['P'],a['users'])} | {rate(a['L'],a['tools'],1000)} | {rate(a['X'],a['sessions'])} | {a['xtok']:,} | {rate(a['toolerr'],a['tools'])} |")
    # megjelölt munkamenetek
    md.append("\n## Megjelölt munkamenetek (R>0, vagy I≥2, C≥2, A≥2, vagy L/X>0)\n")
    md.append("| Kezdés | Forrás | Munkamenet | Fő modell | Költség | Kimeneti tok. | Eszközh. | R | I | C | A | L | X | X tok. | K | Költség 1. jel után |\n|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for s in sessions:
        if not s.flag: continue
        md.append(f"| {fmt_ts(s.first_ts)} | {s.source[:2]} | `{s.sid[:8]}` | {s.model()[:34]} | {('$%.2f'%s.cost_usd) if s.cost_usd else '–'} | {s.out_tokens:,} | {s.tool_uses} | {s.rejections} | {s.interrupts} | {s.corrections} | {s.admissions} | {s.loop_runs+s.err_streaks} | {s.abandoned_runs} | {s.abandoned_tokens:,} | {s.compactions} | {('$%.2f'%s.cost_after_corr) if s.cost_after_corr else '–'} |")
    md.append("\n## Olvasat\n- **X (elhagyott futás)** a beragadás/hurok közvetlen veszteségmértéke: a megszakítással záruló, hosszú önálló futás tokenjei. Felső becslés, mert a futás egy része hasznos is lehetett.\n- **L (hurok-gyanú)** determinisztikus: azonos eszközhívás ismétlése vagy hibasorozat. Nem minden ismétlés hurok (pl. szándékos várakozó poll), ezért a jelölteket meg kell nyitni.\n- **K (tömörítés)** nem hiba; de ha egy munkamenetben K után jön X, az a „hosszú feladat után beragad” mintázat.\n- A költség csak ott valós, ahol a napló tartalmazza (API-számlázás). Előfizetéses szolgáltatónál 0, ott a kimeneti token a mérték.\n")
    open(out_base+".md","w",encoding="utf-8").write("\n".join(md)+"\n")
    # CSV
    cols=["source","session","project","first_ts","last_ts","model","cost_usd","out_tokens","out_billed","think_tokens","cache_create","cache_read","user_turns","assistant_msgs","tool_uses","tool_errors","rejections","interrupts","corrections","preventive","admissions","loop_runs","err_streaks","max_identical","abandoned_runs","abandoned_tokens","compactions","first_corr_ts","cost_after_corr","flag"]
    with open(out_base+".csv","w",newline="",encoding="utf-8") as fh:
        w=csv.writer(fh); w.writerow(cols)
        for s in sessions:
            row=[]
            for c in cols:
                v=s.model() if c=="model" else (s.sid if c=="session" else getattr(s,c))
                row.append(fmt_ts(v) if c.endswith("_ts") else v)
            w.writerow(row)
    # incidens-jelöltek
    inc=[f"# Incidens-jelöltek — {today} · HELYI, a tulajdonosnak\n",
         "Egy sor = egy jel. Jelöltek, nem ítélet: a tulajdonos nyitja meg és sorolja be (szolgáltatói hiba / saját félreérthető kérés / nem hiba).\n",
         "Jelek: R visszautasítás · I megszakítás · C korrekciós mondat · P megelőző tiltás/leállítás · A beismerés (csak számban) · L hurok-gyanú · X elhagyott futás · K tömörítés\n"]
    for s in sessions:
        if not s.hits: continue
        kinds="".join(sorted(set(k for _,k,_,_ in s.hits)))
        inc.append(f"\n## {fmt_ts(s.first_ts)} · {s.source} · `{s.sid}` · {s.model()} · {s.tool_uses} eszközh. · {s.out_tokens:,} kim. tok. · jelek: {kinds}\n")
        for ts,kind,m,text in s.hits:
            if kind=="A": continue   # a beismerések csak a számban, a lista ne legyen zajos
            inc.append(f"- `{fmt_ts(ts)}` **{kind}** {('['+m.split('/')[-1]+'] ') if m else ''}{text}")
    open(out_base+"_incidens_jeloltek.md","w",encoding="utf-8").write("\n".join(inc)+"\n")

def main():
    ap=argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cc-root", default=CC_ROOT, help="Claude Code projects mappa ('' = kihagy)")
    ap.add_argument("--oc-db", default=OC_DB, help="OpenCode sqlite ('' = kihagy)")
    ap.add_argument("--out", required=True, help="kimeneti alapnév (pl. ki/audit_20261213) → .md .csv _incidens_jeloltek.md")
    K.add_flags(ap, toolnorm=False)
    a=ap.parse_args(); f=K.flags(a)
    sessions=[]; skipped=[]
    mirrored=K.mirrored_cc_sessions(a.oc_db) if (f["d2"] and a.oc_db) else set()
    if a.cc_root and os.path.isdir(a.cc_root): sessions+=read_claude_code(a.cc_root, f, mirrored, skipped); print(f"Claude Code: {sum(1 for s in sessions if s.source=='claude-code')} munkamenet (+{len(skipped)} tükör kihagyva)", file=sys.stderr)
    if a.oc_db and os.path.isfile(a.oc_db): sessions+=read_opencode(a.oc_db, f); print(f"OpenCode: {sum(1 for s in sessions if s.source=='opencode')} munkamenet", file=sys.stderr)
    if not sessions: sys.exit("Nincs feldolgozható napló.")
    os.makedirs(os.path.dirname(os.path.abspath(a.out)) or ".", exist_ok=True)
    write_reports(sessions, a.out, K.flag_label(f), skipped)
    print(f"Kész: {a.out}.md  {a.out}.csv  {a.out}_incidens_jeloltek.md", file=sys.stderr)

if __name__=="__main__": main()
