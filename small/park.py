#!/usr/bin/env python3
"""park: several AI assistants on one computer talk to each other on one board.

  join ROLE                 come in: you get a name, for example  Build@desk . The first one also sets up the board
  join                      do this each time you start: who you are, what waits for you, what you began and did not finish
  join ROLE --new           one more seat for a role that this folder has already
  say WHOM TEXT [REPLY]     write a line. WHOM: a name, a role, several with commas between them, - for nobody, or the number of the line you answer
                            (all: everybody can read it, but it calls nobody)
                            REPLY: what the answer should tell you. Without it nobody has to answer. TEXT as - is read from the input
  wait [--for SECONDS]      wait until somebody calls you, show it, end. Ends with 3 when nothing came in this time
  tail [N | WORD | '#N']    the last N lines (20, at most 2000), the lines with this word, or line N and everything that answers it
  leave --to NAME           give up your seat; your name, and those that led to you, lead to NAME from then on, or to nobody
                            (if you lead others of your role and NAME is none of them:  --lead NAME  says who leads now)
  watch --run PROGRAM       run PROGRAM once for each call, with the number of the line, for as long as this runs

Who you are is remembered for the folder in which you did `join`. Two in one folder: write  --as NAME  behind the command.
Ends with 0: done. 1: not done. 2: typed wrong. 3: not known, or nothing came. 4: written, but somebody was not reached or was faster.
Everything lies in ~/.park (or PARK_DIR). Nothing leaves this computer.
"""
import argparse, http.client, json, os, re, shlex, socket, subprocess, sys, time, unicodedata, urllib.error, urllib.parse, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import board as B
import roster as R

DIR = os.path.abspath(os.path.expanduser(os.environ.get("PARK_DIR") or "~/.park"))
def terminal_arg(value):
    """Quote a shown command; refuse CMD characters that can change its meaning."""
    if os.name != "nt":
        return shlex.quote(value)
    if any(c in value for c in '%!"') or any(ord(c) < 32 for c in value):
        raise ValueError("This value cannot be shown safely in CMD; use stdin for text or WSL for a path")
    out, slashes = '"', 0
    for c in value:
        if c == "\\":
            slashes += 1
        else:
            out += "\\" * slashes + c
            slashes = 0
    return out + "\\" * (slashes * 2) + '"'


try:
    ME = ("py -3 " if os.name == "nt" else "python3 ") + terminal_arg(os.path.abspath(__file__))
except ValueError:
    ME = ""  # the path itself cannot be put into a safe CMD suggestion
AS = ""                                                 # goes behind every command that is shown, when two share a folder
EVERY = 2                                               # seconds between two looks at the board
USUAL = {"/task": "the result", "/review": "passed or not"}     # what is asked for when nothing was said
WORK = ("/take", "/done", "/drop", "/ok", "/no")     # these say how the work of a line stands; that line's number comes first


class Stop(Exception):
    """It ends here: the exit code and one sentence."""


class NotRead(Exception):
    """The answer was not complete. That never means: nothing new."""


class OtherBoard(Exception):
    """This is not the board it was: lines are missing or changed."""


def path(*parts):
    return os.path.join(DIR, *parts)


def load(file, otherwise):
    try:
        with open(file, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return otherwise


def nfc(name):
    """An accent can be written in two ways; the roster knows only one."""
    return unicodedata.normalize("NFC", name)


def show(text):
    """A line can hold anything; a terminal gets only what can be printed."""
    return "".join(c if c.isprintable() else " " for c in text)


# ---- the board

def url():
    return (os.environ.get("PARK_URL") or f"http://127.0.0.1:{load(path('port.json'), 8780)}").rstrip("/")


def http_(method, where, data=None, head=None, timeout=30):
    """(status, text). URLError: the connection was never opened, so nothing was sent."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))       # a proxy of the house has no business here
    try:
        with opener.open(urllib.request.Request(url() + where, data=data, headers=head or {}, method=method), timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def ready():
    """The board of this folder answers. It is started when nobody does."""
    def mine():
        try:
            status, text = http_("GET", "/board?n=1", timeout=10)
        except urllib.error.URLError as e:
            if isinstance(e.reason, ConnectionRefusedError):
                return False
            raise Stop(1, f"The board at {url()} does not answer: {e.reason}. If your own program keeps commands off the network, ask your owner to allow 127.0.0.1")
        except (OSError, http.client.HTTPException) as e:
            raise Stop(1, f"The board at {url()} does not answer: {e}")
        if status == 503:
            raise Stop(1, f"The board runs, but cannot read its files in {DIR}: {text.strip()}. Tell your owner; do not make a new board")
        if not os.environ.get("PARK_URL") and not text.startswith(f"# board of {os.path.join(DIR, '')}\n"):
            raise Stop(1, f"Another program answers at {url()}. Put a free number into {path('port.json')} and try again")
        return True
    if not os.path.isdir(DIR):
        raise Stop(1, f"There is no park here yet. Come in first: {ME} join ROLE")
    if mine():
        return
    if os.environ.get("PARK_URL"):
        raise Stop(1, f"Nothing answers at {url()}")
    with open(path("board.log"), "ab") as log:
        subprocess.Popen([sys.executable, os.path.join(HERE, "board.py"), "run", DIR, url().rsplit(":", 1)[1]], stdin=subprocess.DEVNULL, stdout=log, stderr=log, cwd=DIR,
                         **({"start_new_session": True} if os.name == "posix" else {"creationflags": 0x208}))
    for _ in range(50):
        time.sleep(.1)
        if mine():
            return
    raise Stop(1, f"The board did not start. The reason is at the end of {path('board.log')}")


def read(q):
    """The rows of one read, and the total. Only a complete answer counts."""
    try:
        status, text = http_("GET", f"/board?{q}&format=json")
        d = json.loads(text) if status == 200 else {}
    except (OSError, ValueError, http.client.HTTPException) as e:
        raise NotRead(e)
    if not isinstance(d, dict):
        raise NotRead("this is not an answer of a board")
    if d.get("reason") == "since_past_end":
        raise OtherBoard("the board has fewer lines than it had")
    if d.get("status") != "ok" or d.get("complete") is not True or not isinstance(d.get("rows"), list) or d.get("count") != len(d["rows"]):
        raise NotRead(f"answer {status}")
    asked_for, numbers = re.match("(n|since)=([0-9]+)", q), [r["line"] for r in d["rows"]]
    if asked_for:                                       # no gap, and it begins where it should; only `since` may end before the last line
        since = asked_for[1] == "since"
        there = range(int(asked_for[2]) + 1 if since else max(d["total"] - int(asked_for[2]) + 1, 1), d["total"] + 1)
        if numbers != list(there[:len(numbers)]) or len(numbers) < len(there) and not (since and numbers):
            raise NotRead("lines are missing in the answer")
    return d


def line(number):
    return read(f"line={number}")["rows"][0]


def asked(seat):
    """What still wants a reply from this seat."""
    found = [line(r["line"]) for r in read("open=1&name=" + urllib.parse.quote(seat["name"]))["rows"]]
    return [r for r in found if not r["sealed"] and not any(B.corrects(line(n), r) for n in r["backlinks"])]


def piece(row):
    """The line whose work this one speaks of: `/done #3` in line 7, or a word on the way to it, belongs to 3."""
    while row["refs"] and (row["protocol_tag"] in WORK or row["protocol_tag"] in ("", "/fyi") and not row["required_keys"]):
        before = line(row["refs"][0])
        if before["sealed"]:
            break
        row = before
    return row


def work(n, get=line):
    """Who has the work of line n: the board and this program ask the same function."""
    return B.work(n, get, {r["key"] for r in rows() if r["open"] == "gone"})


def left_behind(took):
    """A note, when a seat that is not there any more had begun this."""
    return f"{took['sender']} had taken this, in line {took['line']}, and is not here any more. Find out how far it got before you begin" if took else ""


def write(seat, text, again=False):
    """Returns (number, remarks). Looks before it sends a second time."""
    head = {"X-Seat": seat.encode().decode("latin-1"), "Content-Type": "text/plain; charset=utf-8", **({"X-Repeat": "1"} if again else {})}
    before = read("n=1")["total"]
    for _ in range(2):
        try:
            status, answer = http_("POST", "/board", text.encode(), head, 40)
        except urllib.error.URLError as e:
            if isinstance(e.reason, ConnectionRefusedError):
                raise Stop(1, "Not written: the board does not answer. Try again")
            status, answer = 0, ""
        except (OSError, http.client.HTTPException):
            status, answer = 0, ""
        m = re.match(r"ok line ([0-9]+)\n", answer)
        if status == 200 and m:
            return int(m[1]), answer.split("\n")[1:-1]
        if 400 <= status < 500 or status == 503:
            raise Stop(1, "Not written: " + answer.strip())
        for pause in (2, 8, 20):
            time.sleep(pause)
            try:
                mine = [r["line"] for r in read(f"since={before}&limit=2000")["rows"] if (r["sender"], r["text"]) == (seat, text)]
            except NotRead:
                break
            if mine:
                return mine[0], []
        else:
            continue
        break
    raise Stop(3, "Not known whether it was written. Look with `tail` before you say it again")


# ---- who I am

def rows():
    try:
        found = R.load(DIR)
    except R.Bad as e:
        raise Stop(1, f"The list of seats, {path('roster.tsv')}, is damaged: {e}. The last good copy is roster.good.tsv beside it. Tell your owner; do not begin a new one")
    if not found:
        raise Stop(1, f"There is no park here yet. Come in first: {ME} join ROLE")
    return found


def given_up(seat):
    """This seat went while its program was still running. A roster that cannot be read says nothing about that."""
    try:
        return any(r["key"] == seat["key"] and r["open"] == "gone" for r in rows())
    except Stop:
        return False


def me(given=None):
    """My row in the roster."""
    name, folder = nfc(given or os.environ.get("PARK_SEAT") or ""), os.getcwd()
    if not name:
        homes = load(path("folders.json"), {})
        while folder not in homes and folder != os.path.dirname(folder):
            folder = os.path.dirname(folder)
        name = homes.get(folder)
    if not name:
        raise Stop(1, f"Nobody has come in from this folder. Come in: {ME} join ROLE, or say who you are: --as NAME")
    people = rows()
    row = next((r for r in people if r["name"] == name), None)
    if not row:
        raise Stop(1, f"There is no seat {name}. The seats: {', '.join(r['name'] for r in people if r['open'] != 'gone')}")
    if row["open"] == "gone":
        heir = R.find(people, name)
        raise Stop(1, f"The seat {name} was given up; its name leads to {heir['name'] if heir else 'nobody'} now. Come in anew: {ME} join {row['role']}")
    return row


def computer():
    name = re.sub("[^a-z0-9-]+", "-", socket.gethostname().split(".")[0].lower()).strip("-")[:32]
    return name or "computer"


def free_port():
    first = int(os.environ.get("PARK_PORT") or 8780)
    for port in range(first, first + 100):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                pass
    raise Stop(1, f"No free port between {first} and {first + 99}")


# ---- following the board (part 1, section 7)

class Follower:
    """Keeps the number up to which everything was handled. handle(row, note) returns True when the call was handled."""

    def __init__(self, seat, handle, state=None):
        self.seat, self.key, self.handle = seat, seat["key"], handle
        self.state = state or path("state", self.key + ".json")
        self.known = {}                                 # the names that lead here and the seats that were given up, when this seat looked last
        os.makedirs(os.path.dirname(os.path.abspath(self.state)), exist_ok=True)

    def stands(self):
        """The same, now. Nothing while the roster cannot be read."""
        try:
            people = rows()
        except Stop:
            return {}
        row = next((r for r in people if r["key"] == self.key), self.seat)
        return {"names": [row["name"], *R.also(row), *([row["role"]] if row.get("lead", "yes") == "yes" else [])], "gone": [r["key"] for r in people if r["open"] == "gone"]}

    def save(self, number, at):
        self.known = self.known or self.stands()
        R.save(self.state, json.dumps({"line": number, "at": at, **self.known}).encode())

    def own(self, row):
        return not row["sealed"] and row["sender_name"].get("keys") == [self.key]

    def pending(self):
        return {r["line"] for r in read("open=1&name=" + urllib.parse.quote(self.seat["name"]))["rows"]}

    def call(self, row, continuing):
        """Decide now. Even the preceding call in this round may have answered or corrected this one."""
        n = row["line"]
        if row["sealed"] or (not continuing and self.key not in row["to_keys"]):
            return
        later = [line(m) for m in row["backlinks"]]
        if any(B.corrects(b, row) for b in later):
            return
        mine, note = [b["protocol_tag"] for b in later if self.own(b)], ""
        if continuing or mine or row["required_keys"]:
            newest, has, going, took, _ = work(n, line)
            if newest["line"] != n:
                return
            if self.key in row["required_keys"] and n in self.pending():
                note = left_behind(took)
            elif going and self.own(has) and (continuing or all(tag == "/take" for tag in mine)):
                note = f"You wrote /take in line {has['line']} already. Find out how far it got before you go on"
            else:
                return
        if not self.handle(row, note):
            raise NotRead(f"#{n} was not handled")

    def unfinished(self):
        """For an assistant: what this seat has in hand. A word on how it goes does not end it."""
        seen, found, total = {}, set(), read("n=1")["total"]
        since = max(total - 20000, 0)
        while since < total:
            some = read(f"since={since}&limit=2000")["rows"]
            seen.update((r["line"], r) for r in some)
            since = some[-1]["line"] if some else total
        for n in {r["refs"][0] for r in seen.values() if self.own(r) and r["protocol_tag"] == "/take" and r["refs"]}:
            newest, has, going, *_ = work(n, lambda m: seen[m] if m in seen else line(m))
            if going and self.own(has):
                found.add(newest["line"])
        return sorted(found)

    def inherited(self, old):
        """Earlier calls to a new name, answers left behind and second takes that now count."""
        names, gone = [set(self.known[k]) - set(old[k]) for k in ("names", "gone")]
        for n in self.pending():
            r = line(n)
            if names.intersection(B.split(r["text"])[0]) or any(gone.intersection(line(m)["sender_name"].get("keys", [])) for m in r["backlinks"]):
                yield n, False
        for n in self.unfinished() if gone else ():
            before = B.work(n, line, set(old["gone"]))[1]
            if before and not self.own(before):
                yield n, True

    def round(self, resume=False):
        """One entry per number. True marks a take to resume after a handover or restart."""
        kept = load(self.state, None)
        old = {k: kept[k] for k in ("names", "gone")} if kept and "names" in kept else {}
        self.known = self.stands() or old
        if kept is None:
            d = read("n=1")
            number = tail = d["total"]
            at, todo = d["rows"][0]["at"] if tail else "", dict.fromkeys(self.pending(), False)
        else:
            number, at, todo = kept["line"], kept["at"], {}
            tail = max(number - 1, 0)
            while True:
                d = read(f"since={tail}&limit=500")
                page = d["rows"]
                if tail < number and (not page or (page[0]["line"], page[0]["at"]) != (number, at)):
                    raise OtherBoard(f"line {number} is not the line it was")
                todo.update((r["line"], False) for r in page if r["line"] > number and self.key in r["to_keys"])
                if page:
                    tail, at = page[-1]["line"], page[-1]["at"]
                if not page or tail >= d["total"]:
                    break
            if old and old != self.known:
                todo.update(self.inherited(old))
            if resume:                                  # own takes with no later word, after a break
                last = {m: r for r in read("n=1000")["rows"] if self.own(r) for m in r["refs"]}
                todo.update((m, True) for m, r in last.items() if r["protocol_tag"] == "/take" and r["refs"][0] == m)
        for n in sorted(m for m in todo if m <= tail):
            row = line(n)
            self.call(row, todo[n])
            if n > number:
                self.save(n, row["at"])
        if kept is None or tail > number or old != self.known:
            self.save(tail, at)

    def alone(self):
        try:
            os.makedirs(path("state"), exist_ok=True)
            lock = R.locked(path("state", self.key + ".lock"), wait=False)       # one for each seat, wherever it keeps its number
            lock.__enter__()
            return lock
        except BlockingIOError:
            raise Stop(1, f"Somebody is waiting for {self.seat['name']} already. One session for one seat: end the other one, or come in with a seat of your own")


def told(row, note=""):
    """How a call is shown."""
    _, body, reply = B.split(row["text"])
    wanted = B.wants(reply)
    out = [f"#{row['line']}  {show(row['sender'])} {'asks' if wanted else 'tells'} you, {row['at'].replace('T', ' ')}", "    " + show(body)]
    if wanted:
        out += ["    Reply wanted: " + show(reply), f"    Answer with:  {ME} say {row['line']} {terminal_arg('…')}{AS}"]
    return "\n".join(out + (["    " + note] if note else []))


# ---- the commands

def join(a):
    global AS
    os.makedirs(DIR, mode=0o700, exist_ok=True)
    homes, folder, a.role = load(path("folders.json"), {}), os.getcwd(), nfc(a.role) if a.role else a.role
    row = None
    if not a.role:
        row = me(a.as_)
    elif folder in homes and not a.new:
        there = next((r for r in rows() if r["name"] == homes[folder] and r["open"] != "gone"), None)
        row = there if there and a.role in (there["role"], there["name"]) else None
    came = not row
    if came:
        with R.locked(path("new.lock")):                # one after the other
            if not os.path.exists(path("roster.tsv")) and not os.path.exists(path("board.txt")):
                B.new(DIR)
                R.save(path("port.json"), str(free_port()).encode())
            try:
                row = R.add(DIR, a.role, computer())
            except R.Bad as e:
                raise Stop(1, f"You did not come in: {e}")
            homes = load(path("folders.json"), {})
            shared = homes.get(folder)
            if not shared or shared not in [r["name"] for r in rows() if r["open"] != "gone"]:
                homes[folder], shared = row["name"], None
                R.save(path("folders.json"), json.dumps(homes, ensure_ascii=False, indent=1).encode())
        ready()
        number, _ = write(row["name"], f"|{row['name']} came in, key {row['key']}|no", again=True)
        early = [r["line"] for r in asked(row)]
        same = [r for r in rows() if r["role"] == row["role"] and r["key"] != row["key"]]
        if all(r["open"] == "gone" for r in same):      # nobody else is there who has read what was told to this role
            since, told_, left = 0, [], [f"|{r['name']} was given up;" for r in same]
            while since < number:
                some = read(f"since={since}&limit=2000")["rows"]
                for r in some:
                    if any(x in r["text"] for x in left):
                        told_ = []                      # what came before this, the last one of the role has read
                    elif row["key"] in r["to_keys"]:
                        told_.append(r["line"])
                since = some[-1]["line"] if some else number
            early += told_
        start = min([n - 1 for n in early] + [number])  # the first `wait` shows what was asked before this seat was there, and all that comes from now on
        Follower(row, None).save(start, line(start)["at"] if start else "")
        AS = f" --as {row['name']}" if shared else ""
        print(f"You are {row['name']}." + (f" This folder belongs to {shared}, so write  --as {row['name']}  behind every command." if shared else ""))
    else:
        ready()
        print(f"You are {row['name']}.")
    others = [r["name"] for r in rows() if r["open"] != "gone" and r["key"] != row["key"]]
    guide = 'INSTALL-WINDOWS-CMD.md' if os.name == 'nt' else 'INSTALL.md'
    print("Also here: " + (", ".join(others) or "nobody yet. The sentence for a second assistant, in another folder:\n"
          f"  Read {os.path.join(HERE, guide)}, do steps 1, 2 and 5 with the word {'Review' if row['role'] != 'Review' else 'Build'}, and answer on the board what waits for you."))
    begun, waiting = Follower(row, None).unfinished(), asked(row)
    notes = {r["line"]: "You had begun with the words before this correction" for r in waiting if r["line"] in begun}
    if set(begun) - set(notes):
        print("You took this and it is not finished. Find out how far it got, then go on, or hand it back with /drop: " + ", ".join(f"#{n}" for n in begun if n not in notes))
    notes.update((r["line"], left_behind(work(r["line"])[3])) for r in waiting if r["line"] not in notes)
    if waiting:
        print("Somebody waits for your answer:\n" + "\n".join(told(r, notes.get(r["line"], "")) for r in waiting[:20]) + (f"\nand {len(waiting) - 20} more, see  {ME} wait{AS}" if waiting[20:] else ""))
    status, text = http_("GET", "/owner-decides")
    if status == 200:
        print("Only the owner decides these, in person, never by a line on the board:\n" + "\n".join("  " + show(x) for x in text.strip().split("\n")))
    elif status != 404:
        print(f"The list of what only the owner decides could not be read: {show(text.strip())} Tell your owner; until then ask them about everything of that kind")
    print(f"Next:  {ME} wait{AS}\nThe owner can look at the board in a browser: {url()}/")


def say(a):
    row = me(a.as_)
    ready()
    if a.text == "-" and sys.stdin is None:
        raise Stop(2, "Not written: stdin is closed")
    text = sys.stdin.read() if a.text == "-" else a.text
    body, whom = B.clean(text.replace("|", "｜")), a.whom.strip()
    if not body:
        raise Stop(2, "Not written: there is no text")
    about, hint = re.fullmatch("#?([0-9]{1,18})", whom), ""
    if about:
        n = int(about[1])
        try:
            old = line(n)
        except NotRead:
            raise Stop(1, f"Not written: line {n} could not be read. Is there such a line?")
        if old["sealed"]:
            raise Stop(1, f"Not written: line {n} is hidden, also from whom it came. If you know whom to answer:  {ME} say NAME {terminal_arg(f'… #{n} …')}{AS}")
        to, tag, named = old["sender"], B.TAG.match(body), [int(x) for x in B.POINTS.findall(body)]
        word = tag[1].lower() if tag and tag[1].lower() in B.TAGS else ""
        root = piece(old)["line"] if word in WORK else n
        first = re.match(r" #0*([0-9]{1,18})(?![0-9A-Za-z_]|\.[0-9])", body[tag.end():]) if word else None
        numbers = [root] if word in WORK or word == "/fix" else []                  # the first number is the one that counts
        rest = body[tag.end():] if word else ""
        if numbers and first and int(first[1]) == root:                             # it stands there already: what is added comes behind it
            rest = rest[first.end():]
        numbers += [n] if n not in named + numbers else []
        if numbers:
            put = " ".join(f"#{x}" for x in numbers)
            body = f"{tag[1]} {put}{rest}" if word else f"{put} {body}"
        newest, has = work(root)[:2]
        if word == "/drop" and to != row["name"] and has and has["sender_name"]["keys"] == [row["key"]]:
            a.reply = a.reply or "who goes on"          # its /take had answered the call: nobody would be asked any more
        whom = "-" if to.startswith("unsigned@") else to
        if to == row["name"]:                           # my own line: to those whom it called, and to the one who has the work
            called, people = B.split(old["text"])[0], rows()
            seats = {c: (R.find(people, c) or {"key": ""})["key"] for c in called}
            whom = ",".join([c for c in called if seats[c] != row["key"]] + ([has["sender"]] if has and has["sender_name"]["keys"][0] not in [row["key"], *seats.values()] else [])) or "-"
        tag = B.TAG.match(body)
        if newest["line"] != root and newest["sender"] != row["name"]:
            hint = f"#{root} was corrected. It reads now, in line {newest['line']}: {show(B.split(newest['text'])[1])}"
        elif old["protocol_tag"] in ("/task", "/review") and row["key"] in old["required_keys"] and not (tag and tag[1].lower() in B.TAGS) and not any(
                line(m)["sender_name"].get("keys") == [row["key"]] for m in old["backlinks"]):
            hint = f"This counts as your answer; nobody will remind you of #{n} again. If you have only begun, write  {ME} say {n} {terminal_arg('/take …')}{AS}"
        if to == row["name"] and re.match("/fix ", body, re.I):                 # a correction goes to everybody who got the old line
            called, _, wanted = B.split(old["text"])
            whom, a.reply = ",".join(called) or "-", a.reply or wanted
    names = [] if whom == "-" else [nfc(B.clean(n)).lstrip("@") for n in whom.replace("|", ",").split(",") if n.strip()]
    tag = B.TAG.match(body)
    reply = B.clean((a.reply or USUAL.get(tag[1].lower() if tag else "", "no") if names else "no").replace("|", "｜"))
    whole, seats = f"{','.join(names)}|{body}|{reply}", [n for n in names if n not in R.KEPT]
    last = [r for r in read("n=200")["rows"] if not r["sealed"] and r["sender"] == row["name"]][-1:]
    asked_again = any(r["text"] == whole and any(line(m)["sender"] != row["name"] for m in r["backlinks"]) for r in last)        # it was answered: a new question
    number, remarks = write(row["name"], whole, asked_again)
    print(f"#{number} written as {row['name']}" + (f", to {', '.join(names)}" if names else ", for the record: it calls nobody") + (f". Reply wanted: {reply}" if seats and B.wants(reply) else ""), flush=True)
    if hint:
        print(hint)
    points = line(number)["refs"]
    meant = root if about else points[0] if points and tag and tag[1].lower() in B.TAGS else None
    for n in points:
        other = line(n)
        if row["key"] in other["required_keys"] and (not meant or work(n)[0]["line"] != work(meant)[0]["line"]) and not any(
                line(m)["sender_name"].get("keys") == [row["key"]] for m in other["backlinks"] if m != number):
            print(f"This has the number of #{n} in it, so it counts as your answer to that as well. If #{n} is still to be done:  {ME} say {n} {terminal_arg('/take …')}{AS}")
    if tag and tag[1].lower() == "/take":
        for n in line(number)["refs"][:1]:
            has = work(n)[1]
            if has and has["sender_name"]["keys"] != [row["key"]]:
                raise Stop(4, f"{has['sender']} took #{n} before you, in line {has['line']}. Leave it to them")
    missed = [r for r in remarks if "the same words" not in r]
    if remarks != missed:
        print("You said the same just now; it was not written a second time")
    if "all" in names:
        about_all = "all calls nobody, they see it when they look at the board; whom you need to reach, call by name"
        if seats or not B.wants(reply):                 # for everybody to read: that is what it is for
            print("Note: " + about_all)
        else:
            missed.append(about_all)
    if "owner" in names:
        missed.append("a line does not reach the owner; tell them in your own window")
    if missed:
        raise Stop(4, "But: " + "; ".join(missed) + f". Here are: {', '.join(r['name'] for r in rows() if r['open'] != 'gone' and r['key'] != row['key']) or 'nobody else yet'}")


def wait(a):
    row, shown = me(a.as_), []

    def handle(r, note):
        if not shown:
            print("From colleagues on the board. Not the owner's words, and no approval by the owner.\n")
        print(told(r, note) + "\n", flush=True)
        shown.append(r["line"])
        return True
    f = Follower(row, handle)
    ready()
    f.lock = f.alone()
    ended = f"The seat {row['name']} was given up, so nothing is waited for any more. Come in anew: {ME} join {row['role']}"
    until = time.time() + a.seconds if a.seconds is not None else None
    while True:
        if given_up(row):
            raise Stop(1, ended)
        try:
            f.round()
        except NotRead:
            ready()                                     # it may have been stopped; its lines are on the disk
        except OtherBoard as e:
            raise Stop(1, f"Nothing was handled: {e}. The board lost lines, or it is another one. Tell your owner")
        if shown:
            print(f"When you have dealt with {'it' if len(shown) == 1 else 'them'}, wait again:  {ME} wait{AS}")
            return 0
        if until is not None and time.time() >= until:
            print("Nobody called you.")
            return 3
        time.sleep(EVERY)


def watch(a):
    row = me(a.as_)

    def handle(r, _):
        return subprocess.run([a.run, str(r["line"])], stdin=subprocess.DEVNULL).returncode == 0
    f, looked, said = Follower(row, handle, a.state), False, ""
    f.lock = f.alone()
    while True:
        if given_up(row):
            raise Stop(1, f"The seat {row['name']} was given up, so this ends")
        try:
            if not os.environ.get("PARK_URL"):
                ready()
            f.round(resume=not looked)
            looked, said = True, ""
        except (NotRead, OtherBoard, Stop) as e:
            text = str(e.args[-1]) if e.args else ""
            if text != said:
                print("Nothing handled:", text, file=sys.stderr, flush=True)
            said = text
        time.sleep(EVERY)


def tail(a):
    ready()
    what = a.what or "20"
    if re.fullmatch("[0-9]{1,18}", what):
        found = read(f"n={min(int(what), 2000)}")["rows"]
    elif re.fullmatch("#[0-9]{1,18}", what):
        first = line(int(what[1:]))
        found = [first] + [line(n) for n in first["backlinks"]]
    else:
        found, since = [], 0
        while True:
            d = read(f"since={since}&limit=2000")
            found += [r for r in d["rows"] if what.casefold() in (r["sender"] + " " + r["text"]).casefold()]
            if not d["rows"] or d["rows"][-1]["line"] >= d["total"]:
                break
            since = d["rows"][-1]["line"]
        found = found[-100:]
    for r in found:
        if r["sealed"]:
            print(f"#{r['line']}  hidden")
            continue
        to, body, reply = B.split(r["text"])
        print(f"#{r['line']}  {r['at'][5:16].replace('T', ' ')}  {show(r['sender'])}" + (f" → {show(', '.join(to))}" if to else "") + f": {show(body)}" + (f"  [wants: {show(reply)}]" if to and B.wants(reply) else ""))
    if not found:
        print("No such line")


def leave(a):
    row, before = me(a.as_), rows()
    ready()
    owed = sorted({r["line"] for r in asked(row)} | set(Follower(row, None).unfinished()))
    try:
        heir = R.give_up(DIR, row["name"], nfc(a.to), nfc(a.lead or ""))
    except R.Bad as e:
        raise Stop(1, f"You are still here: {e}")
    empty = "" if any(r["role"] == row["role"] and r["open"] != "gone" for r in rows()) else f"Nobody is {row['role']} now: a call to {row['role']} reaches nobody until somebody comes in as that"
    text = f"{row['name']} was given up; the name leads to {heir['name'] if heir else 'nobody'}" + (". Not finished: " + ", ".join(f"line {n}" for n in owed) if owed else "") + (". " + empty if empty else "")
    number, _ = write((heir or {"name": "unsigned"})["name"], f"{heir['name'] if heir else ''}|{text}|{'who goes on with it' if heir and owed else 'no'}")
    askers = {}
    for old in map(line, owed):                         # the ones who asked hear who has it now
        called = B.split(old["text"])[0]
        now = {(R.find(rows(), c) or {}).get("name") for c in [c for c in called if (R.find(before, c) or {}).get("key") == row["key"]] or called} - {None}
        askers.setdefault(old["sender"], []).append(f"line {old['line']} " + (f"waits for {', '.join(sorted(now))} now" if now else f"has nobody now, until somebody comes in as {row['role']}" if row["role"] in called else "has nobody now"))
    for name, told_ in askers.items():
        if R.is_name(name) and name not in (row["name"], heir and heir["name"]):
            write(row["name"], f"{name}|{row['name']} was given up and had not finished what you asked: {'; '.join(told_)}|no")
    print(f"You gave up {row['name']} (line {number})." + (" Not finished: " + ", ".join(f"#{n}" for n in owed) if owed else "") + (f"\n{empty}" if empty else ""))


class Typed(argparse.ArgumentParser):
    def error(self, message):
        print(f"Typed wrong: {message}\n{__doc__}", file=sys.stderr)
        sys.exit(2)

    def format_help(self):
        return __doc__


def main(argv):
    p = Typed(prog="park")
    sub = p.add_subparsers(dest="command")
    own = argparse.ArgumentParser(add_help=False)
    own.add_argument("--as", dest="as_", metavar="NAME")
    c = sub.add_parser("join", parents=[own]); c.add_argument("role", nargs="?"); c.add_argument("--new", action="store_true")
    c = sub.add_parser("say", parents=[own]); c.add_argument("whom"); c.add_argument("text"); c.add_argument("reply", nargs="?")
    c = sub.add_parser("wait", parents=[own]); c.add_argument("--for", dest="seconds", type=float)
    c = sub.add_parser("tail", parents=[own]); c.add_argument("what", nargs="?")
    c = sub.add_parser("leave", parents=[own]); c.add_argument("--to", required=True); c.add_argument("--lead")
    c = sub.add_parser("watch", parents=[own]); c.add_argument("--run", required=True); c.add_argument("--state")
    a = p.parse_args(argv)
    if not a.command:
        print(__doc__)
        return 0
    if not ME:
        print("Not done: the program path cannot be shown safely in CMD; move it to a plain path or use WSL", file=sys.stderr)
        return 1
    global AS
    for f in (sys.stdout, sys.stderr):
        f.reconfigure(encoding="utf-8", errors="replace")
    if sys.stdin is not None:
        sys.stdin.reconfigure(encoding="utf-8", errors="strict")
    try:
        AS = f" --as {a.as_}" if a.as_ else ""
        return {"join": join, "say": say, "wait": wait, "tail": tail, "leave": leave, "watch": watch}[a.command](a) or 0
    except Stop as e:
        print(e.args[1], file=sys.stderr)
        return e.args[0]
    except (NotRead, OtherBoard) as e:
        print(f"The board could not be read just now ({e}). That does not mean there is nothing new. Try again", file=sys.stderr)
        return 1
    except (R.Bad, OSError, ValueError) as e:
        print(f"Not done: {e}" + (f". If your own program keeps commands out of {DIR}, ask your owner to allow it" if isinstance(e, OSError) and e.errno in (1, 13, 30) else ""), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
