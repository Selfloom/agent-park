#!/usr/bin/env python3
"""Black-box examination of a board built from the Park protocol 0.1, parts 1, 3 and 4.

    python3 check_board.py http://127.0.0.1:20000

The board must be NEW (no lines) and have a roster with these three seats:
    Build@desk key build-1, Review@laptop key review-1, Test@desk key test-1  (roles Build, Review, Test)
Only HTTP is used. What needs the board's files (hide list, a cut file, a restart) is listed at the end as "by hand".
Uses nothing but Python's own library. Exit 0: all passed. 1: something failed. 2: the examination could not be done.
"""
import argparse, datetime, http.client, json, re, socket, sys, threading, time, urllib.parse

A = argparse.ArgumentParser(); A.add_argument("url"); A.add_argument("--views", action="store_true", help="also part 4")
A.add_argument("--roster", action="store_true", help="also GET /roster (part 3)")
a = A.parse_args(); U = urllib.parse.urlsplit(a.url); H, P = U.hostname, U.port or 80
B, R, T = "Build@desk", "Review@laptop", "Test@desk"
result = []


def http_(method, path, body=None, headers=None, timeout=40):
    c = http.client.HTTPConnection(H, P, timeout=timeout)
    try:
        c.putrequest(method, path, skip_accept_encoding=True)
        for k, v in headers or []: c.putheader(k, v if isinstance(v, bytes) else v.encode())
        if body is not None: c.putheader("Content-Length", str(len(body)))
        c.endheaders(); c.sock.sendall(body or b"") if body else None
        r = c.getresponse(); return r.status, r.read(), {k.lower(): v for k, v in r.getheaders()}
    finally: c.close()


def say(who, text, extra=()):
    raw = text if isinstance(text, bytes) else text.encode()
    head = [("Content-Type", "text/plain; charset=utf-8")] + ([("X-Seat", who)] if who else []) + list(extra)
    s, b, _ = http_("POST", "/board", raw, head)
    m = re.match(rb"ok line (\d+)(?:\n|$)", b) if s == 200 else None
    return s, int(m[1]) if m else None, b


def get(q): s, b, h = http_("GET", "/board" + ("?" + q if q else "")); return s, b, h
def js(q): s, b, _ = get(q + "&format=json"); return (s, json.loads(b)) if s == 200 else (s, {})
def total(): return js("since=0&limit=1")[1]["total"]
def row(n): s, d = js(f"line={n}"); return d["rows"][0]
def open_for(name): s, b, _ = get("name=" + urllib.parse.quote(name) + "&open=1"); return s, [r["line"] for r in json.loads(b)["rows"]] if s == 200 else []


def rows_of(b):
    out, tot = [], None
    text = b.decode()
    assert text.endswith("\n"), "the text answer does not end with a line feed"
    for l in text.split("\n")[:-1]:
        if l.startswith("#"):
            m = re.match(r"# total (\d+)$", l); tot = int(m[1]) if m else tot; continue
        n, tab, rest = l.partition("\t"); assert tab and n.isdigit(), f"not number, tab, line: {l[:60]!r}"
        out.append((int(n), rest))
    assert tot is not None, "no '# total N'"
    return out, tot


def check(name):
    def deco(f):
        try: f(); result.append((name, True, "")); print("ok    ", name)
        except Exception as e: result.append((name, False, f"{type(e).__name__}: {e}")); print("FAILED", name, "\n        ", f"{type(e).__name__}: {str(e)[:300]}")
        return f
    return deco


def same(got, want, what=""): assert got == want, f"{what} got {got!r}, expected {want!r}"


try: s, b, _ = get("since=0")
except OSError as e: print("cannot reach the board:", e); sys.exit(2)
if s == 200 and rows_of(b)[0]: print("the board is not empty; start a new one"); sys.exit(2)
N = {}


@check("1 empty board")
def _():
    same(s, 200); same(rows_of(b), ([], 0)); st, d = js("since=0"); same((st, d["complete"], d["total"], d["rows"]), (200, True, 0, []))

@check("2 first line")
def _():
    s, n, b = say(B, f"{R}|/task one|when done"); same((s, n), (200, 1), b[:80]); assert re.match(rb"ok line 1(\n|$)", b)

@check("3 its row")
def _():
    r = row(1); same(r["sender"], B); same(r["text"], f"{R}|/task one|when done"); same(r["to_keys"], ["review-1"]); same(r["required_keys"], ["review-1"]); same(r["protocol_tag"], "/task")
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", r["at"]), r["at"]
    t = datetime.datetime.strptime(r["at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc).timestamp(); assert abs(time.time() - t) < 30, r["at"]

@check("4 open lines")
def _(): same(open_for(R), (200, [1])); same(open_for(T), (200, [])); same(open_for("Nobody@moon")[0], 400)

@check("5 an unknown sender settles nothing")
def _(): same(say("Nobody@moon", f"{B}|see #1|no")[0], 200); same(open_for(R)[1], [1])

@check("6 an answer settles")
def _():
    n = say(R, f"{B}|/take #1|no")[1]; r = row(1); assert {n - 1, n} <= set(r["backlinks"]), r["backlinks"]; same(open_for(R)[1], []); same(r["required_keys"], ["review-1"])

@check("7 unknown name beside a known one; 'No.' wants nothing")
def _():
    s, n, _ = say(B, f"Nobody@moon, {R}|hi|No."); same(s, 200); r = row(n); same(r["to_keys"], ["review-1"]); same(r["to_names"][0]["status"], "unregistered"); same(r["required_keys"], []); s, n, _ = say(B, f"{R},{R}|twice|no"); r = row(n); same(len(r["to_names"]), 2); same(r["to_keys"], ["review-1"])

@check("8 two seats owe two answers")
def _():
    n = say(B, f"{R},{T}|two|both")[1]; say(T, f"{B}|mine #{n}|no"); assert n in open_for(R)[1]; assert n not in open_for(T)[1]

@check("9 a name in the body does not call")
def _(): same(row(say(B, f"{T}|ask @{R}|no")[1])["to_keys"], ["test-1"])

@check("10 all calls nobody by key")
def _(): r = row(say(B, "all|who has it?|please answer")[1]); same((r["to_keys"], r["required_keys"]), ([], []))

@check("11 nobody called")
def _(): s, n, _ = say(B, "|for the record|"); same(s, 200); same(row(n)["to_keys"], [])

@check("12 white space becomes one space")
def _(): n = say(B, f"{T}|a  b\tc\nd|no")[1]; same(row(n)["text"], f"{T}|a b c d|no")

@check("13 too many separators")
def _(): t = total(); same(say(B, f"{T}|a|b|no")[0], 409); same(total(), t)

@check("14 what is refused with 400")
def _():
    t = total()
    for what, body, who, extra in (("empty", b"", B, ()), ("spaces", b"   ", B, ()), ("not UTF-8", b"\xff\xfe", B, ()), ("4001 characters", "x" * 4001, B, ()),
                                   ("no body between two separators", f"{T}||no", B, ()), ("two X-Seat", "|a|", B, [("X-Seat", T)]), ("bar in X-Seat", "|a|", "a|b", ())):
        same(say(who, body, extra)[0], 400, what)
    same(total(), t)

@check("15 4000 characters")
def _(): x = "|" + "y" * 3998 + "|"; s, n, _ = say(B, x); same(s, 200); same(row(n)["text"], x)

@check("16 other scripts")
def _():
    x = f"{B}|頁面 🙂 готово|no"; n = say(B, x)[1]; same(row(n)["text"], x); got = [r for r in rows_of(get(f"since={n-1}")[1])[0] if r[0] == n]; assert got and got[0][1].endswith(f" | {B} | {x}"), got

@check("17 unsigned")
def _(): s, n, _ = say(None, "|who am I|"); same(s, 200); assert row(n)["sender"].startswith("unsigned@"), row(n)["sender"]

@check("18 a body cut short")
def _():
    t = total(); c = socket.create_connection((H, P), 10)
    c.sendall(f"POST /board HTTP/1.1\r\nHost: {H}:{P}\r\nX-Seat: {B}\r\nContent-Type: text/plain\r\nContent-Length: 50\r\n\r\n".encode() + b"|" + b"z" * 19); c.close(); time.sleep(2); same(total(), t)

@check("19 a web page may not write")
def _(): t = total(); same(say(B, "|from a page|", [("Origin", "http://example.org")])[0], 403); same(total(), t)

@check("20 references")
def _(): n = say(B, f"{T}|#1 #001 #0 #999999 #2a #3.1 x#2|no")[1]; same(sorted(row(n)["refs"]), [1, 2])

@check("21 tags")
def _():
    for body, want in (("/TASK x", "/task"), ("/ok, x", "/ok"), ("/tasks x", ""), ("/task.md", ""), ("see /task", "")): same(row(say(B, f"{T}|{body}|no")[1])["protocol_tag"], want, body)

@check("22 forty writers at once")
def _():
    t = total(); out = {}
    def one(i):
        try: out[i] = say(B, f"|writer {i}|")
        except Exception as e: out[i] = (0, None, repr(e))
    ts = [threading.Thread(target=one, args=(i,)) for i in range(40)]; [x.start() for x in ts]; [x.join() for x in ts]
    same({v[0] for v in out.values()}, {200}, "status"); same(sorted(v[1] for v in out.values()), list(range(t + 1, t + 41)))
    for i, v in out.items(): same(row(v[1])["text"], f"|writer {i}|")

@check("23 since and n as text")
def _():
    r, t = rows_of(get("since=5")[1]); same([x[0] for x in r], list(range(6, t + 1))); r, t = rows_of(get("n=3")[1]); same([x[0] for x in r], [t - 2, t - 1, t])

@check("24 reading in pieces")
def _():
    at, seen = 0, []
    while True:
        d = js(f"since={at}&limit=2")[1]; assert d["complete"] is True and d["count"] == len(d["rows"]); seen += [r["line"] for r in d["rows"]]
        if not d["rows"] or d["rows"][-1]["line"] == d["total"]: break
        at = d["rows"][-1]["line"]
    same(seen, list(range(1, d["total"] + 1)))

@check("25 since above the total")
def _():
    t = total(); d = js(f"since={t+5}")[1]; same(d["complete"], False); same(rows_of(get(f"since={t+5}")[1]), ([], t))

@check("+ a line that is not there, a value that is not a number")
def _(): same(get("line=999999")[0], 404); same(get("since=abc")[0], 400)

@check("+ no-store on every answer")
def _(): same(get("n=1")[2].get("cache-control"), "no-store"); assert "content-length" in get("n=1")[2]

if a.roster:
    @check("roster over the network")
    def _():
        s, b, h = http_("GET", "/roster"); same(s, 200); same(h.get("roster-state"), "current"); L = b.decode().split("\n"); same(L[-1], ""); c = L[0].split("\t")
        assert {"key", "name", "role", "computer", "open"} <= set(c), c; same({r.split("\t")[c.index("name")] for r in L[1:-1]} >= {B, R, T}, True)

@check("36 reading while others write")
def _():
    at, stop, told, wrong = total(), [], {}, []
    def reader():
        while not stop:
            L = [r["line"] for r in js(f"since={at}&limit=2000")[1].get("rows", [])]
            if L != list(range(at + 1, at + 1 + len(L))): wrong.append(L[-3:])
    def writer(i):
        for k in range(60): told[f"|w {i}.{k}|"] = say(B, f"|w {i}.{k}|")[1]
    rs = [threading.Thread(target=reader) for _ in range(4)]; ws = [threading.Thread(target=writer, args=(i,)) for i in range(4)]
    [t.start() for t in rs + ws]; [t.join() for t in ws]; stop.append(1); [t.join() for t in rs]
    got = {r["line"]: r["text"] for r in js(f"since={at}&limit=2000")[1]["rows"]}; miss = [(n, x, got.get(n)) for x, n in told.items() if got.get(n) != x]
    assert not miss, f"{len(miss)} of {len(told)} lines are not where the writer was told: {miss[:2]}"; assert not wrong, f"numbers with a gap or twice: {wrong[:3]}"; same(len(got), 240)

@check("32 numbers and parameters that are not allowed")
def _():
    for q in ("n=-1", "since=x", "since=1&n=2", "n=1&n=2", "format=xml", "limit=5", f"name={T}", "n=1&colour=red"): same(get(q)[0], 400, q)
    same(get("line=0")[0], 404); same(js("n=0")[1]["count"], 1); same(js("since=0&limit=0")[1]["count"], 1)

@check("31 empty names, all next to a name, a signature of spaces, a role as signature")
def _():
    n = say(B, f"{T},,{R}|x|no")[1]; same(len(row(n)["to_keys"]), 2); n = say(B, f"all,{T}|x|yes")[1]; same(len(row(n)["required_keys"]), 1)
    k = say("Test", f"|#{n}|")[1]; same(row(k)["sender_name"]["status"], "unregistered"); assert n in open_for(T)[1]
    s, b, _ = http_("POST", "/board", b"|x|", [("X-Seat", "  "), ("Content-Type", "text/plain")]); same(s, 200); assert row(int(b.split()[2]))["sender"].startswith("unsigned@")

if a.views:
    def views(): s, b, _ = http_("GET", "/views"); same(s, 200); return {v["id"]: v for v in json.loads(b)["views"]}
    def v(i, q="since=0"): return js(f"view={i}&{q}")

    @check("views there by themselves")
    def _(): x = views(); assert {"all", "open", "role.Build", "role.Review", "role.Test"} <= set(x), sorted(x); same(x["all"]["made_by"], 0)

    @check("a project")
    def _():
        n = say(B, f"{R}|/task +website check|the number")[1]; k = say(R, f"{B}|/take #{n} today|no")[1]; say(T, "|else|"); d = v("project.website")[1]
        same([r["line"] for r in d["rows"]], [n, k]); same(d["through"], d["total"]); assert "project.website" in views()

    @check("a view made by a line, kept, changed, ended")
    def _():
        n = say(B, f'|/view tests title:"Test lines" from:{T}|')[1]; x = views()["tests"]; same((x["title"], x["made_by"]), ("Test lines", n)); same({r["sender"] for r in v("tests")[1]["rows"]}, {T})
        say(B, f"|/view tests from:{T} colour:red|"); same(views()["tests"]["made_by"], n)
        m = say(R, "|/view tests word:FOOTERS|")[1]; same([r["line"] for r in v("tests")[1]["rows"]], [m]); assert re.search(rb"^# through \d+$", get("view=tests")[1], re.M)
        say(B, "|/view tests off|"); same(get("view=tests")[0], 404)

    @check("nobody writes to a view")
    def _(): t = total(); same(http_("POST", "/board?view=all", b"|x|", [("X-Seat", B), ("Content-Type", "text/plain")])[0], 400); same(total(), t)

    @check("who the park is")
    def _(): s, b, _ = http_("GET", "/park"); same(s, 200); d = json.loads(b); assert re.fullmatch(r"[a-z][a-z0-9-]{0,19}", d["park"]); assert {"title", "protocol", "write", "keep"} <= set(d)

bad = [r for r in result if not r[1]]
print(f"\n{len(result) - len(bad)} passed, {len(bad)} failed")
print("What needs the board's own files is in check_files.py. The watcher (30) is examined by check_watch.py.")
sys.exit(1 if bad else 0)
