#!/usr/bin/env python3 -I
"""
naplo_kozos.py (v3, 2026-12-13) — közös olvasó-segédek a napló-elemzőkhöz.

Négy javítás, mindegyik külön kapcsolható (a régi v2 viselkedés: mind kikapcsolva = --compat-v2):

  D1  CC-üzenet-dedup: a Claude Code JSONL egy API-választ (message.id) tartalomblokkonként külön sorba ír,
      és MINDEN sorba ugyanazt a `usage`-t teszi. A tokeneket message.id-nként EGYSZER számoljuk.
  D2  Tükör-dedup: az OpenCode `claude-agent` szolgáltatója a Claude Agent SDK-n át fut, ami a
      ~/.claude/projects alá is ír egy JSONL-t ugyanarról a munkáról. A kapcsolat determinisztikus:
      az OpenCode-üzenet részeiben `native.sessionID` = a CC JSONL fájlneve, `native.messageID` = a CC sor uuid-ja.
      Szabály: egy API-válasz egyszer számít; a tükrözött CC-munkamenetet kihagyjuk, az OpenCode-rekord a kanonikus
      (az a felhasználó felülete; a CC-fájl a szállítóréteg mellékterméke).
  D3  Eszköznév-normalizálás: `mcp__opencode__<x>` → `<x>`; az OpenCode `shell` eszköze = `bash` (ellenőrző és író
      parancs is lehet). A v2 csak a `bash`/`Bash` nevet ismerte, a `shell` (a leggyakoribb eszköz) kimaradt.
  D4  OpenCode-visszautasítás: a „The user declined this tool call” (error.type=aborted) és a
      „The user rejected permission…” hiba visszautasítás (R), nem megszakítás (I) / nem eszközhiba.

Tokenkonvenció (nem hiba, hanem eltérő bontás): a CC `output_tokens` a gondolkodást TARTALMAZZA, az OpenCode
`tokens.output` NEM (külön `tokens.reasoning`). Ellenőrizve: 11 649 / 11 656 tükrözött üzenetben
OC output+reasoning == CC output_tokens. Összevethető mérték: out_billed = CC output | OC output+reasoning.
"""
import json, os, sqlite3

MIRROR_PREFIX = "mcp__opencode__"
OC_REJECT_MARKERS = ("The user declined this tool call", "The user rejected permission")

def oc_connect(dbpath):
    """Csak olvasó kapcsolat; írásvédett (pillanatkép-) mappában immutable=1, hogy ne kelljen -shm/-wal."""
    d = os.path.dirname(os.path.abspath(dbpath))
    q = "mode=ro" + ("" if os.access(d, os.W_OK) else "&immutable=1")
    return sqlite3.connect(f"file:{dbpath}?{q}", uri=True)

def mirrored_cc_sessions(dbpath):
    """A CC-munkamenet-azonosítók, amelyeket egy OpenCode-üzenet `native.sessionID`-ként hivatkoz (D2)."""
    out = set()
    if not dbpath or not os.path.isfile(dbpath): return out
    con = oc_connect(dbpath)
    for (data,) in con.execute("select data from session_message where type='assistant' and data like '%native%'"):  # előszűrő; a döntés a JSON-ból
        try: d = json.loads(data)
        except Exception: continue
        for p in d.get("content") or []:
            n = p.get("native") if isinstance(p, dict) else None
            if isinstance(n, dict) and n.get("sessionID"): out.add(n["sessionID"])
    con.close()
    return out

def norm_tool(name, enabled=True):
    """D3: eszköznév egységesítése az osztályozáshoz (a hurok-felismeréshez a nyers név marad)."""
    if not enabled or not name: return name or ""
    if name.startswith(MIRROR_PREFIX): name = name[len(MIRROR_PREFIX):]
    return "bash" if name == "shell" else name

def oc_tool_rejected(state):
    """D4: OpenCode eszközhívás felhasználói visszautasítása?"""
    if not isinstance(state, dict) or state.get("status") != "error": return False
    e = state.get("error")
    msg = (e.get("message") if isinstance(e, dict) else str(e or "")) or ""
    return any(m in msg for m in OC_REJECT_MARKERS)

class CCMsgDedup:
    """D1: egy CC-fájlon belül message.id → első előfordulás? (kikapcsolva mindig True)."""
    def __init__(self, enabled=True): self.enabled = enabled; self.seen = set()
    def first(self, mid):
        if not self.enabled or not mid: return True
        if mid in self.seen: return False
        self.seen.add(mid); return True

def add_flags(ap, mirror=True, toolnorm=True, reject=True):
    """Egységes kapcsolók minden elemzőhöz."""
    ap.add_argument("--compat-v2", action="store_true", help="a régi (v2) számolás reprodukálása: D1–D4 mind ki")
    ap.add_argument("--no-cc-msg-dedup", action="store_true", help="D1 ki")
    if mirror: ap.add_argument("--no-mirror-dedup", action="store_true", help="D2 ki")
    if toolnorm: ap.add_argument("--no-toolnorm", action="store_true", help="D3 ki")
    if reject: ap.add_argument("--no-oc-reject-fix", action="store_true", help="D4 ki")

def flags(a):
    v2 = getattr(a, "compat_v2", False)
    f = dict(d1=not (v2 or getattr(a, "no_cc_msg_dedup", False)),
             d2=not (v2 or getattr(a, "no_mirror_dedup", True)),
             d3=not (v2 or getattr(a, "no_toolnorm", True)),
             d4=not (v2 or getattr(a, "no_oc_reject_fix", True)))
    return f

def flag_label(f):
    on = [k.upper() for k, v in f.items() if v]
    return "v3 (" + ("+".join(on) if on else "semmi — v2-kompatibilis") + ")"
