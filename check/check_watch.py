#!/usr/bin/env python3
"""Third examination (Park protocol 0.1, part 1, section 7): the watcher, the program with which a seat follows the board by itself.

    python3 check_watch.py http://127.0.0.1:20000 --roster ROSTER_FILE --watch 'python3 watcher.py --board {url} --name {name} --roster {roster} --state {state} --handler {handler}'

The board must run with the roster of this folder; it need not be new. The watcher is started and killed many times. {state} is the file with {"line": ..., "at": ...}.
{handler} is a program of this examination: the watcher must run it once for each call, and give it the number of the line as first argument, as PARK_LINE in the
environment, or as "line" in JSON on its input. Exit 0 of the handler means handled. The watcher should look every 2 seconds. Takes about two minutes.
Exit 0: all passed. 1: something failed. 2: the examination could not be done.
"""
import argparse, http.server, json, os, shutil, signal, subprocess as sp, sys, tempfile, threading, time, urllib.error, urllib.parse, urllib.request

A = argparse.ArgumentParser(); A.add_argument("url"); A.add_argument("--watch", required=True); A.add_argument("--roster", required=True); a = A.parse_args()
TOP = tempfile.mkdtemp(prefix="board-watch-"); ME, B = "Review@laptop", "Build@desk"; LOG, HANDLER = TOP + "/handled", TOP + "/handler"; result = []
with open(HANDLER, "w") as f: f.write(f'''#!{sys.executable}
import json, os, sys, time
n = sys.argv[1] if sys.argv[1:] and sys.argv[1].isdigit() else os.environ.get("PARK_LINE") or str(json.load(sys.stdin)["line"])
with open({LOG!r}, "a") as f: f.write(n + "\\n")
if os.path.exists({TOP!r} + "/fail"): sys.exit(1)
if os.path.exists({TOP!r} + "/stop-" + n): open({TOP!r} + "/stopped", "w").close(); time.sleep(60)
''')
os.chmod(HANDLER, 0o755)


def http_(method, q="", body=None, who=None, base=None):
    r = urllib.request.Request((base or a.url).rstrip("/") + "/board" + ("?" + q if q else ""), data=body, method=method, headers={"Content-Type": "text/plain; charset=utf-8", **({"X-Seat": who} if who else {})})
    with urllib.request.urlopen(r, timeout=30) as x: return x.read().decode()
def js(q): return json.loads(http_("GET", q + "&format=json"))
def say(text, who=B): return int(http_("POST", "", text.encode(), who).split("\n")[0].split()[2])
def total(): return js("n=1")["total"]
def open_calls(): return {r["line"] for r in js(f"name={urllib.parse.quote(ME)}&open=1")["rows"]}


class Busy(http.server.BaseHTTPRequestHandler):
    """The same board, but the K-th read since the last reset fails once: 503, or a body that breaks off."""
    seen, at, cut, lock = 0, 0, False, threading.Lock()
    def log_message(self, *x): pass
    def do_GET(self):
        with Busy.lock: Busy.seen += 1; bad = Busy.seen == Busy.at
        try:
            with urllib.request.urlopen(a.url.rstrip("/") + self.path, timeout=30) as r: code, body = r.status, r.read()
        except urllib.error.HTTPError as e: code, body = e.code, e.read()
        if bad and not Busy.cut: code, body = 503, b"busy\n"
        self.send_response(code); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body[:len(body) // 2] if bad and Busy.cut else body); self.close_connection = True
proxy = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Busy); threading.Thread(target=proxy.serve_forever, daemon=True).start(); BUSY = f"http://127.0.0.1:{proxy.server_port}"


def handled():
    out = [int(x) for x in open(LOG).read().split()] if os.path.exists(LOG) else []; open(LOG, "w").close(); return out
def saved(name):
    try:
        with open(f"{TOP}/{name}") as f: return json.load(f)
    except (OSError, ValueError): return None
def save(name, line, at=None):
    with open(f"{TOP}/{name}", "w") as f: json.dump({"line": line, "at": at or js(f"line={line}")["rows"][0]["at"]}, f)
def start(name, url=None):
    cmd = a.watch.format(url=(url or a.url).rstrip("/"), name=ME, roster=os.path.abspath(a.roster), state=f"{TOP}/{name}", handler=HANDLER)
    return sp.Popen(cmd, shell=True, stdin=sp.DEVNULL, stdout=open(f"{TOP}/{name}.log", "ab"), stderr=sp.STDOUT, start_new_session=True)
def kill(p):
    try: os.killpg(p.pid, signal.SIGKILL)
    except ProcessLookupError: pass
    p.wait()
def run(name, until=None, limit=12, url=None):
    """Let the watcher run until until() is true or its number is the total (and a little longer), then kill it."""
    p, end = start(name, url), time.time() + limit; until = until or (lambda: (saved(name) or {}).get("line") == total())
    while time.time() < end and not until() and p.poll() is None: time.sleep(.2)
    time.sleep(.5); code = p.poll(); kill(p); return code
def show(name, ok, seen=""): result.append(bool(ok)); print("ok    " if ok else "FAILED", name, "" if ok else f"\n         {seen}", flush=True)


try: [say(f"|line {i}|") for i in range(6)]
except OSError as e: print("cannot reach the board:", e); sys.exit(2)
n = [say(f"{ME}|/task call {i}|yes") for i in range(3)]
run("first"); show("first start: every open call, the lowest first, then the total is saved", handled() == sorted(open_calls()) and (saved("first") or {}).get("line") == total(), saved("first"))

stopped = lambda: os.path.exists(TOP + "/stopped")
save("a", n[0] - 1); open(f"{TOP}/stop-{n[1]}", "w").close(); run("a", stopped); one = handled(); say(f"{B}|/done #{n[1]}|no", ME); os.remove(TOP + "/stopped"); os.remove(f"{TOP}/stop-{n[1]}"); run("a"); two = handled()
show("30 killed in the second call, which it had answered: only the third comes now", one == n[:2] and two == n[2:], (one, two))
m = [say(f"{ME}|/task again {i}|yes") for i in range(2)]; save("b", m[0] - 1); open(f"{TOP}/stop-{m[0]}", "w").close(); run("b", stopped); one = handled(); os.remove(TOP + "/stopped"); os.remove(f"{TOP}/stop-{m[0]}"); run("b"); two = handled()
show("30 killed in a call it had not answered: this one again, then the next", one == m[:1] and two == m, (one, two))

save("c", 6, "2020-01-01T00:00:00Z"); code = run("c", lambda: False, 5); log = open(TOP + "/c.log").read()
show("30 the saved line has another time: nothing is handled, the number stays, it says so", handled() == [] and saved("c") == {"line": 6, "at": "2020-01-01T00:00:00Z"} and (code or log.strip()), (saved("c"), code, log[-200:]))
save("d", total() + 500, "2026-01-01T00:00:00Z"); old = saved("d"); code = run("d", lambda: False, 5); log = open(TOP + "/d.log").read()
show("the total is below the saved number: the same", handled() == [] and saved("d") == old and (code or log.strip()), (saved("d"), code, log[-200:]))

for x in n[:1] + n[2:] + m[:1]: say(f"{B}|/done #{x}|no", ME)
t = m[1]; say(f"{B}|/take #{t}|no", ME); save("e", total()); run("e", lambda: os.path.getsize(LOG) > 0); h = handled(); show("a start with work that was begun and not finished: it comes back", h == [t], h)
for k in range(1, 5):
    for cut in (False, True):
        Busy.seen, Busy.at, Busy.cut = 0, k, cut; save("f", total()); run("f", lambda: os.path.getsize(LOG) > 0, 14, BUSY); h = handled()
        show(f"the same, and read {k} {'breaks off' if cut else 'gets 503'}: it comes back a little later", h == [t], h)
say(f"{B}|/done #{t}|no", ME); save("e", total()); run("e", lambda: False, 5); h = handled(); show("a start when that work is finished: nothing", h == [], h)

for i in range(2): say(f"{ME}|/task do not lose me {i}|yes")
c = open_calls()
for k in range(1, 7):
    for cut in (False, True):
        Busy.seen, Busy.at, Busy.cut = 0, k, cut; name = f"g{k}{int(cut)}"; run(name, limit=20, url=BUSY); h = handled()
        show(f"first start, read {k} {'breaks off' if cut else 'gets 503'}: no open call is lost", set(h) == c, (sorted(c), h, saved(name)))
for x in c: say(f"{B}|/done #{x}|no", ME)

z = total(); save("h", z); x = say(f"{ME}|/task 5 pieces|yes"); y = say(f"{ME}|/fix #{x} 6 pieces|yes"); run("h"); h = handled(); show("a call that its sender corrected: only the correction comes", h == [y], (x, y, h)); say(f"{B}|/done #{x} #{y}|no", ME)
z = total(); save("i", z); x = say(f"{ME}|/task far|yes"); [say(f"|fill {i}|") for i in range(1200)]; say(f"{B}|/done #{x}|no", ME); y = say(f"{ME}|/task near|yes"); run("i", limit=40); h = handled()
show("1200 lines at once, the first call answered at the end: only the open one comes", h == [y] and saved("i")["line"] == total(), (x, y, h)); say(f"{B}|/done #{y}|no", ME)
z = total(); save("j", z); open(TOP + "/fail", "w").close(); x = say(f"{ME}|/task the work fails|yes"); run("j", lambda: False, 5); one, at = handled(), saved("j")["line"]; os.remove(TOP + "/fail"); run("j"); two = handled()
show("the handler fails: the call does not count as handled and comes again", x in one and at < x and two == [x] and saved("j")["line"] == total(), (one, at, two)); say(f"{B}|/done #{x}|no", ME)
save("k", total()); p, q = start("k"), start("k"); time.sleep(3); x = say(f"{ME}|/task only once|yes"); time.sleep(6); kill(p); kill(q); h = handled(); show("two watchers for one seat: the call is handled once", h == [x], h); say(f"{B}|/done #{x}|no", ME)

print(f"\n{sum(result)} passed, {len(result) - sum(result)} failed. Files: {TOP}"); proxy.shutdown(); sys.exit(0 if all(result) else 1)
