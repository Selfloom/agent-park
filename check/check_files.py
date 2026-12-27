#!/usr/bin/env python3
"""Second examination of a board (Park protocol 0.1, part 1): what happens to its files. It starts and kills the board itself.

    python3 check_files.py --start './run.sh {port} {dir}' [--new './run.sh new {dir}'] [--board board.txt] [--hide hide.txt] [--skip slow,full]

{dir} is a new folder under the temporary folder (or --in FOLDER); this program puts roster.tsv into it. --new is the command that makes a new
board, if --start does not do it for an empty folder. `slow` needs Linux and gcc, `full` needs a shell with `ulimit -f`; what cannot be tried is said, not passed.
Exit 0: all passed. 1: something failed. 2: the examination could not be done.
"""
import argparse, json, os, shutil, signal, socket, subprocess as sp, sys, tempfile, threading, time, urllib.error, urllib.parse, urllib.request

A = argparse.ArgumentParser(); A.add_argument("--start", required=True); A.add_argument("--new"); A.add_argument("--board", default="board.txt")
A.add_argument("--hide", default="hide.txt"); A.add_argument("--skip", default=""); A.add_argument("--in", dest="where"); a = A.parse_args()
TOP = tempfile.mkdtemp(prefix="board-files-", dir=a.where); ROSTER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "roster.tsv")
B, R, T = "Build@desk", "Review@laptop", "Test@desk"; result = []


class Board:
    def __init__(s, name, env=None, before="", roster=None):
        s.dir = f"{TOP}/{name}"; s.env, s.before = env or {}, before; os.mkdir(s.dir)
        if a.new: sp.run(a.new.format(dir=s.dir, port=0), shell=True, check=True, stdin=sp.DEVNULL)
        else: s.start(); s.kill()                    # an empty folder: the start itself makes the new board
        s.put("roster.tsv", roster or open(ROSTER, "rb").read()); s.start()
    def path(s, name): return f"{s.dir}/{name}"
    def start(s):
        with socket.socket() as k: k.bind(("127.0.0.1", 0)); s.port = k.getsockname()[1]
        with open(s.dir + ".log", "ab") as log:
            s.proc = sp.Popen(s.before + "exec " + a.start.format(port=s.port, dir=s.dir), shell=True, stdin=sp.DEVNULL, stdout=log, stderr=log, env={**os.environ, **s.env}, start_new_session=True)
        for _ in range(100):
            try: s.http("GET", "n=1", t=2); return
            except OSError: time.sleep(.1)
        s.kill(); print("the board did not start; see", s.dir + ".log"); sys.exit(2)
    def kill(s):
        try: os.killpg(s.proc.pid, signal.SIGKILL)
        except ProcessLookupError: pass
        s.proc.wait()
    def http(s, method, q="", body=None, seat=None, t=40):
        h = {"Content-Type": "text/plain; charset=utf-8", **({"X-Seat": seat} if seat else {})}
        try:
            with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{s.port}/board" + ("?" + q if q else ""), data=body, headers=h, method=method), timeout=t) as r: return r.status, r.read().decode()
        except urllib.error.HTTPError as e: return e.code, e.read().decode()
    def get(s, q, t=40): return s.http("GET", q, t=t)
    def say(s, text, who=B, t=40): return s.http("POST", "", text.encode(), who, t)
    def file(s):
        with open(s.path(a.board), "rb") as f: return f.read()
    def put(s, name, data):
        with open(s.path(name + ".new"), "wb") as f: f.write(data)
        os.replace(s.path(name + ".new"), s.path(name))
    def rows(s):
        out, at = [], 0
        while True:
            d = json.loads(s.get(f"since={at}&limit=2000&format=json")[1]); out += d["rows"]
            if not d["rows"] or out[-1]["line"] >= d["total"]: return out
            at = out[-1]["line"]


def bare(text): return [l for l in text.split("\n") if l and not l.startswith("#")]        # without the remarks and the total
def L(words): return f"{T}|{words}|no"                # a line that calls somebody and wants nothing
def show(name, ok, seen=""): result.append(ok); print("ok    " if ok else "FAILED", name, "" if ok else f"\n         {seen}", flush=True)


def files():
    b = Board("files")
    for t in (L("one"), f"{R}|two|yes", f"{T}|see #1|no", L("four")): b.say(t)
    before = b.get("line=2")[1]; b.put(a.hide, b"1\n"); time.sleep(2); bad = []
    for q in ("line=1", "since=0", "n=5000"):
        s, x = b.get(q); y = [l for l in x.split("\n") if l.startswith("1\t")]; s2, z = b.get(q + "&format=json"); r = [r for r in json.loads(z)["rows"] if r["line"] == 1]
        if (s, s2) != (200, 200) or "|one|" in "".join(y) or B in "".join(y) or not r or r[0]["sealed"] is not True or not r[0]["at"] or "|one|" in json.dumps(r) or B in json.dumps(r) or [r[0].get(k) for k in ("sender_name", "to_names", "required_keys", "refs", "backlinks", "protocol_tag")] != [{}, [], [], [], [], ""]: bad.append((q, y, r))
    show("26 a hidden line is hidden in every kind of read, the others are not touched", not bad and bare(b.get("line=2")[1]) == bare(before), bad)
    def safe():
        c = []
        for q in ("line=1", "since=0", "n=5&format=json"): x = b.get(q); c.append(x[0] == 503 or x[0] == 200 and "|one|" not in x[1])
        return all(c)
    b.put(a.hide, b"1\nabc\n"); time.sleep(2); show("33 a damaged hide list: the line is not shown, writing goes on", safe() and b.say(L("writing goes on"))[0] == 200)
    os.rename(b.path(a.hide), b.path("away")); time.sleep(2); ok = safe(); b.kill(); b.start(); s, x = b.get("since=0"); show("33 the hide list is missing: not shown; after a new start 503", ok and s == 503, (ok, s))
    b.put(a.hide, b"1\n"); time.sleep(2); show("33 the list is there again: as before", bare(b.get("line=2")[1]) == bare(before) and "|one|" not in b.get("line=1")[1])

    old, f0 = b.get("since=0")[1], b.file(); n = f0.count(b"\n"); b.kill(); b.start(); x = b.say(L("after the kill"))[1]
    show("27 killed and started: same lines, next number", bare(b.get("since=0")[1])[:-1] == bare(old) and x.startswith(f"ok line {n+1}\n"), x)
    told = {}
    def storm(i):
        for k in range(300):
            try: s, x = b.say(L(f"storm {i}.{k}"), t=5)
            except Exception: return
            if s == 200: told[int(x.split()[2])] = L(f"storm {i}.{k}")
    ts = [threading.Thread(target=storm, args=(i,)) for i in range(20)]; [t.start() for t in ts]; at = time.time()
    while len(told) < 200 and time.time() - at < 20: time.sleep(.05)
    b.kill(); [t.join() for t in ts]; b.start()
    got = {r["line"]: r.get("text") for r in b.rows()}; lost = [(n, x, got.get(n)) for n, x in told.items() if got.get(n) != x]
    show(f"27 killed while 20 write: every 'ok line N' ({len(told)}) is there under N", told and not lost, lost[:2])
    b.kill(); f0 = b.file(); b.put(a.board, f0[:-5]); b.start(); x = b.say(L("alone"))[1]; l, o = b.file().split(b"\n"), f0.split(b"\n")
    show("28 the last 5 bytes are gone: the next line stands alone", l[-2].endswith(b"|alone|no") and l[:len(o) - 2] == o[:-2] and len(l) == len(o) + 1 and x.startswith(f"ok line {len(o)}\n"), x)
    f0, old = b.file(), b.get("n=50")[1]; b.put(a.board, b"\n".join(f0.split(b"\n")[:3]) + b"\n"); c = [b.get("n=5")[0], b.get("n=5&format=json")[0], b.say(L("x"))[0]]; b.put(a.board, f0)
    show("29 fewer lines than before: 503, then all as it was", c == [503] * 3 and b.get("n=50")[1] == old and b.file() == f0, c)
    os.rename(b.path(a.board), b.path("away2")); c = [b.get("n=5")[0], b.say(L("x"))[0], os.path.exists(b.path(a.board))]; os.rename(b.path("away2"), b.path(a.board))
    show("29 the file is missing: 503, and no new one is made", c == [503, 503, False], c)
    b.kill(); b.put(a.board, b"\n".join(f0.split(b"\n")[:3]) + b"\n"); b.start(); c = [b.get("n=5")[0], b.say(L("x"))[0]]; b.put(a.board, f0)
    show("29 an old copy put back while it was stopped: 503, then all as it was", c == [503] * 2 and b.get("n=50")[1] == old and b.file() == f0, c); b.kill()


def slow():
    so = TOP + "/slow.so"; flag = TOP + "/SLOW"
    src = f'#define _GNU_SOURCE\n#include <unistd.h>\n#include <sys/syscall.h>\nstatic void w(void){{if(access("{flag}",F_OK)==0)sleep(11);}}\nint fsync(int f){{w();return syscall(SYS_fsync,f);}}\nint fdatasync(int f){{w();return syscall(SYS_fdatasync,f);}}\n'
    try: sp.run(["gcc", "-shared", "-fPIC", "-x", "c", "-o", so, "-"], input=src.encode(), check=True, capture_output=True)
    except (OSError, sp.CalledProcessError): return print("NOT TRIED 34 slow disk (needs Linux and gcc)")
    b = Board("slow", {"LD_PRELOAD": so}); b.say(L("one")); open(flag, "w").close(); at, got, seen = time.time(), [], []
    t = threading.Thread(target=lambda: got.append((b.say(L("two"))[0], time.time() - at))); t.start()
    while t.is_alive() or time.time() - at < 9.5:
        try: s, x = b.get("n=5", 3); seen.append((round(time.time() - at, 1), s, L("two") in x))
        except OSError: pass
        time.sleep(.5)
    os.remove(flag); time.sleep(5)
    show("34 the disk needs 11 seconds: 202 after about 8", got[0][0] == 202 and 6 < got[0][1] < 10.5, got)
    show("34 the line is not shown before it is on the disk", not any(x[2] for x in seen), seen)
    x = b.say(L("three"))[1]; r = [r["text"] for r in b.rows()]; show("34 afterwards each line is there once", x.startswith("ok line 3\n") and r == [L("one"), L("two"), L("three")] and b.file().count(b"\n") == 3, (x, r)); b.kill()


def full():
    b = Board("full", before="ulimit -f 4 && "); old = b.file(); ok = []
    for i in range(12):                                  # blocks of 512 or 1024 bytes, as the shell counts them
        old = b.file(); s, x = b.say(L(chr(97 + i) * 700)); ok.append(s)
        if s != 200: break
    show("35 the disk is full: 503, and the file is as before", s == 503 and b.file() == old, (ok, x[:60], len(old), len(b.file())))
    n = old.count(b"\n"); r = [r["line"] for r in b.rows()]; show("35 reading goes on, the lines are the same", r == list(range(1, n + 1)), r)
    room = 4 * (1024 if len(old) > 2048 else 512) - len(old)
    if room < 60: print("NOT TRIED 35 a short line after it (no room left)")
    else: s, x = b.say(L("short")); show("35 a short line that still fits stands alone under the next number", s == 200 and x.startswith(f"ok line {n+1}\n") and b.file() == old + b.file()[len(old):] and b.file().endswith(b"|short|no\n"), (s, x))
    b.kill()


def lost():
    b = Board("lost", roster=b"key\tname\n"); s = b.say(L("one"))[0]
    c = [s] + [b.get(q)[0] for q in ("since=0", "line=1&format=json", "since=0&format=json", "since=1&format=json")]
    show("37 a damaged roster and no good copy: JSON 503, also with no line to show; text and writing go on", c == [200, 200, 503, 503, 503], c)
    b.put("roster.tsv", open(ROSTER, "rb").read()); time.sleep(2); c = [b.get(q)[0] for q in ("since=0&format=json", "since=1&format=json")]
    show("37 the roster is good again: so is JSON", c == [200, 200], c); b.kill()


for name in ("files", "slow", "full", "lost"):
    if name not in a.skip.split(","): globals()[name]()
print(f"\n{sum(result)} passed, {len(result) - sum(result)} failed. Files: {TOP}")
sys.exit(0 if all(result) else 1)
