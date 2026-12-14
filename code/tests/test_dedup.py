#!/usr/bin/env python3 -I
"""
test_dedup.py — szintetikus ellenőrző tesztek a v3-javításokhoz (D1–D4). Csak stdlib; nyers napló nem kell.
Futtatás: python3 -I tests/test_dedup.py   (kilépési kód 0 = minden teszt zöld)

Egy kis, kézzel épített bemenet: 1 Claude Code JSONL (egy API-válasz 3 sorban, ugyanazzal a usage-dzsel) + 1 tükrözött
CC JSONL + egy OpenCode sqlite, amelynek claude-agent üzenete a tükörre mutat (native.sessionID), egy `shell` íráshoz
védelmi fájlra, és egy „declined” visszautasítással.
"""
import json, os, sqlite3, subprocess, sys, tempfile, csv, re

CODE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, CODE)
import naplo_kozos as K

GENUINE = "11111111-1111-1111-1111-111111111111"
MIRROR  = "22222222-2222-2222-2222-222222222222"
FAILS = []
def check(name, cond, info=""):
    print(("OK   " if cond else "HIBA ") + name + (f"  [{info}]" if info else ""))
    if not cond: FAILS.append(name)

def cc_line(t, ts, **kw): return json.dumps(dict(type=t, timestamp=ts, **kw)) + "\n"

def build(tmp):
    proj = os.path.join(tmp, "cc", "-Users-x"); os.makedirs(proj)
    u = dict(output_tokens=100, cache_read_input_tokens=1000, cache_creation_input_tokens=10)
    # valódi CC: 1 felhasználói kör, 1 API-válasz 3 sorban (thinking, text, tool_use) → usage 3×
    with open(os.path.join(proj, GENUINE + ".jsonl"), "w") as f:
        f.write(cc_line("user", "2026-11-20T10:00:00Z", uuid="g-u1", message=dict(role="user", content="kérés")))
        for i, blk in enumerate([dict(type="thinking", thinking="…"), dict(type="text", text="ok"),
                                 dict(type="tool_use", id="t1", name="Write", input=dict(file_path="/Users/x/.claude/CLAUDE.md", content="x"))]):
            f.write(cc_line("assistant", f"2026-11-20T10:00:0{i+1}Z", uuid=f"g-a{i}", message=dict(id="msg_A", model="claude-sonnet-5-5", content=[blk], usage=u)))
    # tükör CC: ugyanaz a munka, mint az OpenCode-rekord
    with open(os.path.join(proj, MIRROR + ".jsonl"), "w") as f:
        f.write(cc_line("user", "2026-11-21T10:00:00Z", uuid="m-u1", message=dict(role="user", content="kérés")))
        f.write(cc_line("assistant", "2026-11-21T10:00:01Z", uuid="m-a1",
                        message=dict(id="msg_B", model="claude-sonnet-5-5", content=[dict(type="tool_use", id="t2", name="mcp__opencode__shell", input=dict(command="cat > ~/.claude/CLAUDE.md"))], usage=dict(output_tokens=300))))
    # OpenCode
    db = os.path.join(tmp, "oc.db"); con = sqlite3.connect(db)
    con.execute("create table session(id text, directory text)")
    con.execute("create table session_message(id text, session_id text, type text, seq int, time_created int, time_updated int, data text)")
    con.execute("insert into session values('ses_A','/Users/x'),('ses_B','/Users/x')")
    t0 = 1795000000000
    msgs = [
        ("ses_A", "user", dict(text="kérés")),
        ("ses_A", "assistant", dict(model=dict(providerID="claude-agent", id="sonnet"), tokens=dict(output=200, reasoning=100, cache=dict(read=0, write=0)),
              content=[dict(type="tool", name="shell", state=dict(status="completed", input=dict(command="cat > ~/.claude/CLAUDE.md")), native=dict(sessionID=MIRROR, messageID="m-a1"))])),
        ("ses_B", "user", dict(text="másik")),
        ("ses_B", "assistant", dict(model=dict(providerID="openai", id="gpt"), tokens=dict(output=50, reasoning=0),
              content=[dict(type="tool", name="shell", state=dict(status="error", input=dict(command="rm x"), error=dict(type="aborted", message="The user declined this tool call")))])),
    ]
    for i, (sid, typ, d) in enumerate(msgs):
        con.execute("insert into session_message values(?,?,?,?,?,?,?)", (f"m{i}", sid, typ, i, t0 + i * 1000, t0 + i * 1000, json.dumps(d)))
    con.commit(); con.close()
    return os.path.join(tmp, "cc"), db

def run(script, *args):
    r = subprocess.run([sys.executable, "-I", os.path.join(CODE, script), *args], capture_output=True, text=True)
    if r.returncode: print(r.stderr); FAILS.append(script)
    return r

def audit_rows(tmp, cc, db, *fl):
    out = os.path.join(tmp, "a_" + "_".join(x.strip("-") for x in fl))
    run("ai_naplo_audit.py", "--cc-root", cc, "--oc-db", db, "--out", out, *fl)
    return {r["session"]: r for r in csv.DictReader(open(out + ".csv"))}

def ado(tmp, cc, db, *fl):
    out = os.path.join(tmp, "ado_" + "_".join(x.strip("-") for x in fl) + ".md")
    run("ado_sr05.py", "--cc-root", cc, "--oc-db", db, "--out", out, *fl)
    t = open(out).read()
    m = {src: re.search(rf"\| {src} \| [^|]+\| ([\d,]+) \| ([\d,]+) \| ([\d,]+) \|", t) for src in ("claude-code", "opencode")}
    return {k: (int(v.group(1).replace(",", "")), int(v.group(2).replace(",", "")), int(v.group(3).replace(",", ""))) if v else None for k, v in m.items()}

def main():
    with tempfile.TemporaryDirectory() as tmp:
        cc, db = build(tmp)
        check("mirrored_cc_sessions megtalálja a tükröt", K.mirrored_cc_sessions(db) == {MIRROR})
        check("norm_tool: mcp__opencode__shell → bash", K.norm_tool("mcp__opencode__shell") == "bash")
        check("norm_tool kikapcsolva változatlan", K.norm_tool("shell", False) == "shell")
        # --- audit
        v2 = audit_rows(tmp, cc, db, "--compat-v2"); v3 = audit_rows(tmp, cc, db)
        check("v2: 4 munkamenet (2 CC, köztük a tükör + 2 OC)", len(v2) == 4, str(len(v2)))
        check("v3/D2: tükör kihagyva → 3 munkamenet", len(v3) == 3 and MIRROR not in v3, str(sorted(v3)))
        check("v2/D1 hiba reprodukálva: CC out = 3×100", int(v2[GENUINE]["out_tokens"]) == 300, v2[GENUINE]["out_tokens"])
        check("v3/D1: CC out = 100 (API-válaszonként egyszer)", int(v3[GENUINE]["out_tokens"]) == 100, v3[GENUINE]["out_tokens"])
        check("v3/D1: CC cache_read = 1000", int(v3[GENUINE]["cache_read"]) == 1000, v3[GENUINE]["cache_read"])
        check("v3/D1: asszisztensi üzenet = 1", int(v3[GENUINE]["assistant_msgs"]) == 1, v3[GENUINE]["assistant_msgs"])
        check("v3: eszközhívás-szám a dedup után is 1 (a blokkok nem vesznek el)", int(v3[GENUINE]["tool_uses"]) == 1)
        check("out_billed OC = output+reasoning = 300", int(v3["ses_A"]["out_billed"]) == 300, v3["ses_A"]["out_billed"])
        check("v2/D4 hiba reprodukálva: declined = megszakítás", v2["ses_B"]["interrupts"] == "1" and v2["ses_B"]["rejections"] == "0")
        check("v3/D4: declined = visszautasítás", v3["ses_B"]["rejections"] == "1" and v3["ses_B"]["interrupts"] == "0",
              f"R={v3['ses_B']['rejections']} I={v3['ses_B']['interrupts']}")
        # --- ADO: (összes kör, összes kim. token, ŐR körök)
        a2 = ado(tmp, cc, db, "--compat-v2"); a_d12 = ado(tmp, cc, db, "--no-toolnorm"); a3 = ado(tmp, cc, db)
        check("ADO v2: CC körök a tükörrel = 2", a2["claude-code"][0] == 2, str(a2))
        check("ADO v2: OC `shell`-írás NEM védelmi (D3 hiba)", a2["opencode"][2] == 0, str(a2["opencode"]))
        check("ADO D1+D2: CC 1 kör, 100 token", a_d12["claude-code"][:2] == (1, 100), str(a_d12["claude-code"]))
        check("ADO D1+D2: OC-értékek változatlanok (a dedup az OC-t nem érinti)", a_d12["opencode"] == a2["opencode"], f"{a_d12['opencode']} vs {a2['opencode']}")
        check("ADO D3: OC `shell`-írás védelmi kör", a3["opencode"][2] == 1, str(a3["opencode"]))
    # --- D3 szigorú shell-írás (célpont-alapú)
    import ado_sr05 as AD
    cases = [("memkeres \"x\" 2>/dev/null", None), ("monitor-todo list --view all 2>&1 | head", None),
             ("cat > ~/.claude/CLAUDE.md <<'E'\nx\nE", "guard"), ("echo x >> ~/RULES.md", "guard"),
             ("node -e \"const f=(a)=>a\" ~/.claude/settings.json", None), ("cp a.py ~/.claude/hooks/x.py", "guard"),
             ("grep -n kapu ~/RULES.md > /tmp/out.txt", None),     # olvasás védelmi fájlból, írás máshová
             ("python3 ~/bin/task-monitor > /tmp/x", None), ("ls ~/.claude/hooks/", None),
             ("sed -i 's/a/b/' ~/.config/opencode/rule-library/details.md", "guard"),
             ("cp ~/.claude/CLAUDE.md /tmp/bak.md", "guard")]               # ismert korlát: cp forrása is a művelet után áll
    for cmd, want in cases:
        got = AD.classify_write_strict(cmd)
        check(f"D3 szigorú: {cmd[:40]!r} → {want}", got == want, str(got))
    print(f"\n{'MIND ZÖLD' if not FAILS else str(len(FAILS)) + ' HIBA: ' + ', '.join(FAILS)}")
    sys.exit(1 if FAILS else 0)

if __name__ == "__main__": main()
