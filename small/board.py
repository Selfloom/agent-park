#!/usr/bin/env python3
"""The board: one list of lines that every assistant of this park reads and writes (Park protocol 0.1, part 1).

    python3 board.py new FOLDER         make a new, empty board
    python3 board.py run FOLDER PORT    serve it on 127.0.0.1:PORT until it is stopped

In the folder: board.txt (the lines, only ever added to), hide.txt (numbers of lines that must not be shown any more), roster.tsv (who is who).
Python's own library only. `park.py` starts this program by itself; nobody has to.
"""
import calendar, html, json, os, re, sys, threading, time, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import roster as R

NO_REPLY = ("", "no", "no reply", "none")
TAGS = ("/task", "/take", "/review", "/ok", "/no", "/done", "/fix", "/fyi", "/drop", "/view")
WHITE = re.compile(r"[\s\x00-\x1f\x7f-\x9f]+")
STORED = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z) \| ([^|]+?) \| (.*)", re.S)
POINTS = re.compile(r"#([0-9]{1,18})(?![0-9A-Za-z_]|\.[0-9])")
TAG = re.compile(r"(/[A-Za-z]+)(?![\w\-/\\]|\.[^\W\d_])")
SLOW, SAME = 8, 600                                     # seconds: until the answer is "still writing"; in which the same words count as one line


class Lost(Exception):
    """The board, the hide list or the roster cannot be read now."""


def clean(text):
    return WHITE.sub(" ", text).strip()


def split(text):
    """The three parts of a text: the names, the body, the third part."""
    if "|" not in text:
        return [], text.strip(), ""
    to, _, rest = text.partition("|")
    body, bar, reply = rest.rpartition("|")
    if not bar:
        body, reply = rest, ""
    return [n.strip() for n in to.split(",") if n.strip()], body.strip(), reply.strip()


def wants(reply):
    return reply.rstrip(" .。").casefold() not in NO_REPLY


def corrects(later, row):
    """Its own sender took line `row` back with /fix and its number."""
    return not later["sealed"] and later["sender"] == row["sender"] and bool(re.match(r"/fix #0*%d(?![0-9A-Za-z_]|\.[0-9])" % row["line"], split(later["text"])[1], re.I))


def work(n, get, gone):
    """The piece of work to which line n belongs, with all corrections. get(number) gives a row as in JSON, gone are the keys of the seats that were given up.
    Returns: its newest wording; the /take that counts, or None; is it still in hand; the /take of a seat that left it unfinished, or None; did the one who asked
    end it.

    The first /take counts, until the holder or the one who asked writes /drop, or the holder is given up; then the next one counts. The holder's /done or /no, the
    /done of the one who asked and anybody's /ok end it, a later /no brings it back, and a later correction that wants an answer calls again. Corrected to something that wants no reply any more, it is called off."""
    first = get(n)
    while True:
        old = re.match("/fix #([0-9]{1,18})", split(first["text"])[1], re.I)
        old = get(int(old[1])) if old and int(old[1]) in first["refs"] else None
        if not old or not corrects(first, old):
            break
        first = old
    asks = [first]
    for row in asks:
        asks += [r for r in map(get, row["backlinks"]) if corrects(r, row)]
    numbers, said, last = [r["line"] for r in asks], [], {}
    for r in map(get, sorted({m for r in asks for m in r["backlinks"]})):
        if not r["sealed"] and r["sender_name"].get("keys") and not r.get("sender_gone"):
            last[r["sender_name"]["keys"][0]] = r["line"]
            if r["refs"][0] in numbers:
                said.append((r["sender_name"]["keys"][0], r["protocol_tag"], r))
    has, holder, going, closed = None, "", False, False
    for key, tag, r in said:
        asker = r["sender"] == first["sender"]
        again = r["line"] in numbers and wants(split(r["text"])[2])                 # corrected afterwards, and an answer is wanted
        closed = asker and tag in ("/ok", "/done") or closed and tag not in ("/take", "/drop", "/no") and not again
        if tag == "/take" and (not has or key == holder or holder in gone and last[holder] < r["line"]):
            has, holder, going = has if key == holder else r, key, True
        elif tag == "/drop" and (key == holder or asker):
            has, holder, going = None, "", False
        elif tag == "/ok" or tag == "/done" and (key == holder or asker) or tag == "/no" and key == holder:
            going = False
        elif tag == "/no" and has:                      # not passed: back to the one who took it
            going = True
    newest = max(asks, key=lambda r: r["line"])
    going = going and not (wants(split(first["text"])[2]) and not wants(split(newest["text"])[2]))
    return (newest, None, False, has if going else None, closed) if holder in gone else (newest, has, going, None, closed)


class Line:
    def __init__(self, number, raw):
        self.number, self.raw, self.back = number, raw, []
        m = STORED.fullmatch(raw)
        self.at, self.sender, self.text = m.groups() if m else ("", "", raw)
        self.to, self.body, self.reply = split(self.text) if m else ([], raw, "")
        tag = TAG.match(self.body) if m else None
        self.tag = tag[1].lower() if tag and tag[1].lower() in TAGS else ""
        self.points = list(dict.fromkeys(int(n) for n in POINTS.findall(self.text) if 0 < int(n) < number)) if m else []


class Board:
    """The files of one folder. Everything below is called with self.lock held."""

    def __init__(self, folder):
        self.path = lambda name: os.path.join(folder, name)
        self.lock, self.lines, self.stamp = threading.Lock(), [], None
        self.people, self.people_stamp, self.said = None, None, ""
        try:                                            # the last good copy of the roster, from before this start
            with open(self.path("roster.good.tsv"), "rb") as f:
                self.people = R.parse(f.read())
        except (OSError, R.Bad):
            pass
        try:                                            # how many lines there were before this start
            with open(self.path("count.txt"), encoding="utf-8") as f:
                self.had = int(f.read())
        except (OSError, ValueError):
            self.had = 0

    # ---- the lines

    def read(self):
        """All lines. The file is read again only when somebody else changed it."""
        try:
            s = os.stat(self.path("board.txt"))
            stamp = (s.st_ino, s.st_size, s.st_mtime_ns)
            if stamp != self.stamp:
                with open(self.path("board.txt"), "rb") as f:
                    raw = f.read().decode("utf-8", "replace").split("\n")
                if not raw[-1]:
                    raw.pop()
                if len(raw) < max(len(self.lines), self.had):
                    raise Lost(f"the board has fewer lines than it had, {len(raw)} and not {max(len(self.lines), self.had)}")
                self.lines = []
                for r in raw:
                    self.remember(r)
                self.stamp = stamp
                self.count()
        except OSError as e:
            raise Lost(f"the board cannot be read: {e.strerror}")
        return self.lines

    def count(self):
        """An older copy that is put back while the board is stopped would give the same number to two lines."""
        if len(self.lines) > self.had:
            self.had = len(self.lines)
            try:
                R.save(self.path("count.txt"), f"{self.had}\n".encode())
            except OSError:                             # the line itself is safe; the next one brings the number up to date
                pass

    def remember(self, raw):
        line = Line(len(self.lines) + 1, raw)
        self.lines.append(line)
        for n in line.points:
            self.lines[n - 1].back.append(line.number)

    def add(self, sender, text):
        """The new line is on the disk before anybody sees it. Returns it."""
        number = len(self.read()) + 1
        rows = self.roster(False)
        if rows and any(r["name"] == sender and r["open"] == "gone" for r in rows):
            with open(self.path("gone.txt"), "a", encoding="utf-8") as f:       # it counts only for a line of this sender
                f.write(f"{number} {sender}\n")
        raw = f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} | {sender} | {text}"
        fd = os.open(self.path("board.txt"), os.O_RDWR | os.O_APPEND)
        try:
            size = os.fstat(fd).st_size
            if size:
                os.lseek(fd, size - 1, os.SEEK_SET)
            data = (b"\n" if size and os.read(fd, 1) != b"\n" else b"") + raw.encode() + b"\n"
            try:
                if os.write(fd, data) != len(data):
                    raise OSError("the disk is full")
                os.fsync(fd)
            except OSError as e:
                os.ftruncate(fd, size)
                raise Lost(f"not written: {e}")
            s = os.fstat(fd)
            self.stamp = (s.st_ino, s.st_size, s.st_mtime_ns)
        finally:
            os.close(fd)
        self.remember(raw)
        self.count()
        return self.lines[-1]

    def hidden(self):
        try:
            with open(self.path("hide.txt"), encoding="utf-8") as f:
                numbers = [x.strip() for x in f if x.strip()]
            if all(re.fullmatch("#?[0-9]{1,18}", x) for x in numbers):
                return {int(x.lstrip("#")) for x in numbers}
        except (OSError, ValueError):
            pass
        raise Lost("the hide list cannot be read, or has something else than one number on a line, so nothing is shown")

    # ---- who is who

    def roster(self, needed=True):
        """The rows of the last good copy. A bad copy never means that everybody has gone."""
        try:
            s = os.stat(self.path("roster.tsv"))
            if (s.st_ino, s.st_size, s.st_mtime_ns) != self.people_stamp:
                with open(self.path("roster.tsv"), "rb") as f:
                    data = f.read()
                self.people = R.parse(data, self.people or [])
                R.save(self.path("roster.good.tsv"), data)
                self.people_stamp, self.said = (s.st_ino, s.st_size, s.st_mtime_ns), ""
        except (OSError, R.Bad) as e:
            if self.said != str(e):
                self.said = str(e)
                print("The roster is not good, the last good copy stays in use:", e, file=sys.stderr, flush=True)
        if needed and self.people is None:
            raise Lost("the roster is not known")
        return self.people

    def look(self, name):
        """How a recipient is read."""
        if name in R.KEPT:
            return {"text": name, "status": "special", "keys": []}
        row = R.find(self.roster(), name)
        return {"text": name, "status": "ok" if row else "unregistered", "keys": [row["key"]] if row else []}

    def signed(self, line):
        """How a sender is read: only the name of a seat counts, also of one that has gone."""
        if line.sender == "owner":
            return {"text": "owner", "status": "special", "keys": []}
        keys = [r["key"] for r in self.roster() if r["name"] == line.sender]
        return {"text": line.sender, "status": "ok" if keys else "unregistered", "keys": keys}

    def gone(self):
        try:
            with open(self.path("gone.txt"), encoding="utf-8") as f:
                return set(f.read().split("\n"))
        except OSError:
            return set()

    # ---- what a reader gets

    def row(self, line, hide, gone):
        if line.number in hide:
            return {"line": line.number, "at": line.at, "sealed": True, "sender": "", "text": "", "sender_name": {}, "to_names": [], "to_keys": [],
                    "required_keys": [], "protocol_tag": "", "refs": [], "backlinks": []}
        names = [self.look(n) for n in line.to]
        keys = list(dict.fromkeys(k for n in names for k in n["keys"]))
        row = {"line": line.number, "at": line.at, "sealed": False, "sender": line.sender, "text": line.text, "sender_name": self.signed(line),
               "to_names": names, "to_keys": keys, "required_keys": keys if wants(line.reply) else [], "protocol_tag": line.tag,
               "refs": line.points, "backlinks": [n for n in line.back if n not in hide]}
        if f"{line.number} {line.sender}" in gone:
            row["sender_gone"] = True
        return row

    def open(self, name):
        """What still wants a reply from this name. None: no such name."""
        rows = self.roster()
        me = R.find(rows, name)
        if not me:
            return [] if R.known(rows, name) and name not in R.KEPT else None
        hide, gone, found = self.hidden(), self.gone(), []
        for line in self.lines:
            if line.number in hide or not wants(line.reply):
                continue
            for called in line.to:
                if called in R.KEPT or R.find(rows, called) is not me:
                    continue
                holders, left = R.holders(rows, called), {r["key"] for r in rows if r["open"] == "gone"}
                answers = [self.lines[n - 1] for n in line.back if n not in hide]
                keys = {k for a in answers if f"{a.number} {a.sender}" not in gone for k in self.signed(a)["keys"]} & holders
                if keys and not keys & left:
                    continue
                _, _, _, took, closed = work(line.number, lambda n: self.row(self.lines[n - 1], hide, gone), left)
                if not closed and (not keys or took and took["sender_name"]["keys"][0] in holders):     # nobody answered, or the one who did left it unfinished
                    found.append({"line": line.number, "at": line.at, "sender": line.sender})
                    break
        return found


PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><meta http-equiv="refresh" content="5"><title>Park board</title>
<style>:root{color-scheme:light dark}body{font:15px/1.5 system-ui,sans-serif;max-width:60rem;margin:2rem auto;padding:0 1rem}p{margin:0;padding:.55rem 0;border-top:1px solid rgb(128 128 128 / .35);overflow-wrap:anywhere}small{opacity:.65}</style>
<h1>Park board</h1><p><small>%s. The newest line is on top. This page is only for looking; it renews itself.</small></p>%s"""


class Handler(BaseHTTPRequestHandler):
    timeout, board = 30, None

    def log_message(self, *_):
        pass

    def answer(self, status, body, kind="text/plain"):
        data = (json.dumps(body, ensure_ascii=False) + "\n" if isinstance(body, dict) else body).encode()
        self.send_response(status)
        self.send_header("Content-Type", ("application/json" if isinstance(body, dict) else kind) + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if status == 503:
            self.send_header("Retry-After", "5")
        try:
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)
        except OSError:                                 # the asker has gone; the line, if it was one, stands
            self.close_connection = True

    def ours(self):
        """Only for programs on this computer: a web page that found the address does not get in under another name."""
        host = urllib.parse.urlsplit("//" + self.headers.get("Host", "localhost")).hostname
        return host in ("127.0.0.1", "localhost")

    def refuse(self):
        self.answer(405, "only GET, HEAD and POST\n")

    def __getattr__(self, name):
        """Any other method, whatever it is called."""
        if name.startswith("do_"):
            return self.refuse
        raise AttributeError(name)

    def do_GET(self):
        try:
            if not self.ours():
                return self.answer(403, "this address is not for you\n")
            with self.board.lock:
                got = self.get()
            self.answer(*got)
        except Lost as e:
            self.answer(503, f"{e}\n")

    do_HEAD = do_GET

    def get(self):
        url, b = urllib.parse.urlsplit(self.path), self.board
        if url.path == "/owner-decides":
            try:
                with open(b.path("owner-decides.txt"), encoding="utf-8") as f:
                    return 200, f.read()
            except FileNotFoundError:
                return 404, "there is no such list\n"
            except (OSError, ValueError):
                raise Lost("owner-decides.txt cannot be read; is it UTF-8?")
        if url.path == "/":
            lines, hide = b.read(), b.hidden()
            show = [f"<p><small>#{x.number} &nbsp;{html.escape(x.at.replace('T', ' ')[:16])}</small><br><b>{html.escape(x.sender)}</b>"
                    + (" → " + html.escape(", ".join(x.to)) if x.to else "") + f"<br>{html.escape(x.body)}"
                    + (f"<br><small>wants a reply: {html.escape(x.reply)}</small>" if x.to and wants(x.reply) else "") for x in lines[-200:][::-1] if x.number not in hide]
            return 200, PAGE % (f"{len(lines)} lines", "\n".join(show)), "text/html"
        if url.path != "/board":
            return 404, "use /board\n"
        pairs = urllib.parse.parse_qsl(url.query, keep_blank_values=True)
        q = dict(pairs)
        chosen = [k for k in ("n", "since", "line", "name") if k in q]
        as_json = q.get("format") == "json"
        if len(pairs) != len(q) or len(chosen) > 1 or set(q) - {"n", "since", "line", "name", "open", "format", "limit"}:
            return 400, "a parameter that this board does not know, one that is there twice, or two that contradict each other\n"
        if q.get("format", "text") not in ("json", "text") or ("name" in q) != (q.get("open") == "1") or "open" in q and "name" not in q:
            return 400, "format is json or text; name goes with open=1\n"
        if any(not re.fullmatch("[0-9]{1,18}", q[k]) for k in ("n", "since", "line", "limit") if k in q):
            return 400, "not a number\n"
        if "limit" in q and not (as_json and "since" in q):
            return 400, "limit goes with since and format=json\n"
        lines = b.read()
        total = len(lines)
        whole = {"status": "ok", "complete": True, "total": total}
        if "name" in q:
            rows = b.open(q["name"])
            return (400, "nobody has this name\n") if rows is None else (200, {**whole, "count": len(rows), "rows": rows})
        first, last = total - min(max(int(q.get("n", 100)), 1), 5000) + 1, total
        if "since" in q:
            first = int(q["since"]) + 1
        if "line" in q:
            first = last = int(q["line"])
            if not 1 <= first <= total:
                return 404, "there is no such line\n"
        if "limit" in q:
            last = min(total, first - 1 + min(max(int(q["limit"]), 1), 2000))
        hide, some = b.hidden(), lines[max(first, 1) - 1:last]
        if as_json:
            b.roster()                                  # without it nobody knows whom a line calls, also when there is no line to show
            if len(some) > 2000:
                return 400, "more than 2000 lines: use since and limit\n"
            if first > total + 1:
                whole.update(complete=False, reason="since_past_end")
            gone = b.gone()
            return 200, {**whole, "count": len(some), "rows": [b.row(x, hide, gone) for x in some]}
        shown = [x.raw if x.number not in hide else f"{x.at} | [withheld] | line {x.number} is hidden" for x in some]
        return 200, f"# board of {b.path('')}\n# total {total}\n" + "".join(f"{x.number}\t{t}\n" for x, t in zip(some, shown))

    def do_POST(self):
        size = self.headers.get("Content-Length", "")
        if not re.fullmatch("[0-9]{1,9}", size):
            return self.answer(400, "Content-Length is needed\n")
        try:
            data = self.rfile.read(min(int(size), 1 << 20))
        except OSError:
            return
        done = []

        def work():
            try:
                done.append(self.take(data, int(size)))
            except Lost as e:
                done.append((503, f"{e}\n"))
            except Exception as e:                      # also when the file could not be cut back
                done.append((500, f"not known whether it was written: {e}\n"))
        t = threading.Thread(target=work)
        t.start()
        t.join(SLOW)
        self.answer(*(done[0] if done else (202, "still writing\n")))

    def take(self, data, size):
        url, b = urllib.parse.urlsplit(self.path), self.board
        if url.path != "/board":
            return 404, "use /board\n"
        if url.query:
            return 400, "a line goes to the board without parameters\n"
        if "Origin" in self.headers or not self.ours():
            return 403, "not for web pages\n"
        seats = self.headers.get_all("X-Seat") or [""]
        try:
            seat, text = clean(seats[0].encode("latin-1").decode("utf-8")), clean(data.decode("utf-8"))
        except UnicodeError:
            return 400, "not UTF-8\n"
        if len(seats) > 1 or "|" in seat or len(seat) > 80:
            return 400, "X-Seat: one name, without a separator, at most 80 characters\n"
        if len(data) != size or len(text) > 4000:      # that is never more than 16000 bytes
            return 400, "cut, or longer than 4000 characters: put it into a file and say where it is\n"
        if text.count("|") > 2:
            return 409, "more than two separators\n"
        names, body, _ = split(text)
        if not body:
            return 400, "there is no text\n"
        with b.lock:
            line = None
            if seat and self.headers.get("X-Repeat") != "1":
                before = next((x for x in reversed(b.read()) if x.sender == seat), None)
                if before and before.text == text and time.time() - calendar.timegm(time.strptime(before.at, "%Y-%m-%dT%H:%M:%SZ")) <= SAME:
                    line, remarks = before, ["the same words again: not written a second time"]
            if not line:
                line, remarks = b.add(seat or "unsigned@" + self.client_address[0], text), []
            people = b.roster(False)
            for n in names if people else []:
                if n not in R.KEPT and not R.find(people, n):
                    remarks.append(f"{n} was given up, nobody answers to this name" if R.known(people, n) else f"nobody is called {n}")
            if f"{line.number} {seat}" in b.gone():
                heir = R.find(people, seat)
                remarks.append(f"{seat} was given up; the name leads to {heir['name'] if heir else 'nobody'} now. This line settles nothing")
        return 200, f"ok line {line.number}\n" + "".join(r + "\n" for r in remarks)


def new(folder):
    os.makedirs(folder, mode=0o700, exist_ok=True)
    for name in ("board.txt", "hide.txt"):
        if os.path.exists(os.path.join(folder, name)):
            raise FileExistsError(f"there is a {name} in {folder} already")
    for name in ("board.txt", "hide.txt"):
        open(os.path.join(folder, name), "x").close()


def main(argv):
    if argv[:1] == ["new"] and len(argv) == 2:
        try:
            return new(argv[1])
        except OSError as e:
            return f"No new board: {e}"
    if argv[:1] != ["run"] or len(argv) != 3 or not argv[2].isdigit():
        return __doc__
    try:
        with R.locked(os.path.join(argv[1], "board.lock"), wait=False):
            Handler.board = Board(os.path.abspath(argv[1]))
            ThreadingHTTPServer.request_queue_size = 128
            server = ThreadingHTTPServer(("127.0.0.1", int(argv[2])), Handler)
            with open(os.path.join(argv[1], "board.pid"), "w") as f:
                f.write(f"{os.getpid()}\n")
            server.serve_forever()
    except BlockingIOError:
        return "This board is running already."
    except OSError as e:
        return f"The board did not start: {e}"
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
