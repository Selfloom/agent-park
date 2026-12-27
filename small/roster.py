"""The roster: who is who (Park protocol 0.1, part 3, sections 1 and 2).

One file, roster.tsv: one row for each seat, cells separated by TABs. This module reads it, checks it and changes it. The board only reads it.
"""
import contextlib, os, re, unicodedata
try:
    import fcntl
except ImportError:                                     # Windows
    fcntl = None
    import msvcrt

REQUIRED = ["key", "name", "role", "computer", "open"]
COMPUTER = r"[a-z0-9][a-z0-9-]{0,31}"
CELL = {"key": r"[a-z0-9][a-z0-9-]{0,39}", "computer": COMPUTER, "open": "yes|no|gone", "lead": "|yes", "wake": "letter|self",
        "request": "|[0-9a-f]{16}", "vendor": "|[a-z0-9-]{1,20}", "looks": "|[1-9][0-9]*"}
KEPT = ("all", "owner")                                 # words for recipients, never a role
CONTROL = re.compile("[\x00-\x1f\x7f\x85  ]")


class Bad(Exception):
    """This copy of the roster is not good, or this change is refused. The text says why."""


def is_role(text):
    return (0 < len(text) <= 32 and text not in KEPT + ("nobody",) and unicodedata.category(text[0])[0] == "L"
            and all(unicodedata.category(c)[0] in "LM" or c in "0123456789_-" for c in text))


def is_name(text):
    role, at, rest = text.partition("@")
    return bool(at) and is_role(role) and bool(re.fullmatch(COMPUTER + r"(\.([2-9]|[1-9][0-9]+))?", rest))


def parse(data, old=()):
    """The rows of a good copy, as dictionaries. `old` holds the rows of the last good copy: none of them may be missing or be another seat now."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise Bad("the roster is not UTF-8")
    lines = text[text.startswith("﻿"):].replace("\r\n", "\n").split("\n")
    if lines.pop() or len(lines) < 2:
        raise Bad("the roster has no rows, or its last line is cut")
    titles = lines[0].split("\t")
    if "" in titles or len(set(titles)) != len(titles) or set(REQUIRED) - set(titles) or any(CONTROL.search(t) or t != t.strip(" ") for t in titles):
        raise Bad("line 1: a title is empty, there twice, missing, or has a space or control character that does not belong there")
    rows, seen = [], {}
    for number, line in enumerate(lines[1:], 2):
        cells = line.split("\t")
        if len(cells) != len(titles):
            raise Bad(f"line {number}: {len(cells)} cells, but {len(titles)} titles")
        row = dict(zip(titles, cells))
        for title, cell in row.items():
            good = (title not in CELL or re.fullmatch(CELL[title], cell)) and not CONTROL.search(cell) and cell == cell.strip(" ")
            if title == "role":
                good = is_role(cell) and unicodedata.is_normalized("NFC", cell)
            if title == "name":
                good = is_name(cell) and unicodedata.is_normalized("NFC", cell)
            if title == "also":
                good = not cell or all(map(is_name, cell.split(",")))
            if title == "looks" and cell:
                good = good and row.get("wake", "self") == "self"
            if not good:
                raise Bad(f"line {number}, column {title}: {cell!r} is not allowed")
            if title in ("key", "name", "request") and cell:
                if seen.setdefault((title, cell.casefold()), number) != number:
                    raise Bad(f"line {number}, column {title}: {cell} is in line {seen[title, cell.casefold()]} already")
        rows.append(row)
    gone, heirs, written, groups = {r["name"] for r in rows if r["open"] == "gone"}, {}, {}, {}
    for number, r in enumerate(rows, 2):
        for n in also(r):
            if n not in gone:
                raise Bad(f"line {number}, column also: the seat {n} was not given up, or never was")
            if r["open"] != "gone" and heirs.setdefault(n, number) != number or also(r).count(n) > 1:
                raise Bad(f"line {number}, column also: {n} is there twice, or in line {heirs.get(n, number)} already")
        if written.setdefault(r["role"].casefold(), r["role"]) != r["role"]:
            raise Bad(f"line {number}, column role: this role is written {written[r['role'].casefold()]} further up")
        if r["open"] != "gone":
            groups.setdefault(r["role"], []).append((number, r.get("lead", "yes") == "yes"))
        elif r.get("lead"):
            raise Bad(f"line {number}, column lead: a seat that was given up cannot lead")
    for role, group in groups.items():
        if sum(leads for _, leads in group) != 1:
            raise Bad(f"line {', '.join(str(n) for n, _ in group)}, column lead: the role {role} needs exactly one lead")
    now = {r["key"]: (number, r) for number, r in enumerate(rows, 2)}
    for o in old:
        number, r = now.get(o["key"], (0, None))
        if not r:
            raise Bad(f"column key: the seat {o['name']} with the key {o['key']}, which was in the last good copy, is missing")
        for t in ("name", "role", "computer", "request"):
            if o.get(t, "") != r.get(t, ""):
                raise Bad(f"line {number}, column {t}: it was {o.get(t, '')!r} in the last good copy and never changes")
        if o["open"] == "gone" != r["open"]:
            raise Bad(f"line {number}, column open: the seat {o['name']} was given up and does not come back")
    return rows


def also(row):
    return [n for n in row.get("also", "").split(",") if n]


def find(rows, name):
    """The row to which a name leads, or None. A name is never guessed."""
    here = [r for r in rows if r["open"] != "gone"]
    return (next((r for r in here if r["name"] == name), None) or next((r for r in here if name in also(r)), None)
            or next((r for r in here if r["role"] == name and r.get("lead", "yes") == "yes"), None))


def known(rows, name):
    """The name was given out once, although perhaps nobody answers to it now."""
    return any(name in (r["name"], r["role"]) for r in rows)


def holders(rows, name):
    """The keys of all seats that ever stood for this name: any of them can have settled a call to it."""
    return {r["key"] for r in rows if name in (r["name"], r["role"]) or name in also(r)}


@contextlib.contextmanager
def locked(path, wait=True):
    """An exclusive lock on a file of its own, which is never removed. Not wait and taken: BlockingIOError."""
    with open(path, "a+b") as f:
        if fcntl:
            fcntl.flock(f, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        else:
            while True:
                f.seek(0)
                try:                                    # LK_LOCK gives up after ten seconds
                    msvcrt.locking(f.fileno(), msvcrt.LK_LOCK if wait else msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if not wait:
                        raise BlockingIOError(path)
        yield


def save(path, data):
    """The whole new file or the old one, never half of it."""
    with open(path + ".new", "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(path + ".new", path)


def load(folder):
    """The rows as they are now, or None before the first seat. Lost, damaged or older than the last good copy: Bad, never a new beginning."""
    path = lambda name: os.path.join(folder, name)
    try:
        with open(path("roster.good.tsv"), "rb") as f:
            good = parse(f.read())
    except (OSError, Bad):
        good = []
    try:
        with open(path("roster.tsv"), "rb") as f:
            return parse(f.read(), good)
    except FileNotFoundError:
        if good or os.path.exists(path("board.txt")) and os.path.getsize(path("board.txt")):
            raise Bad("it is not there any more, although somebody has come in before")
        return None


def change(folder, make):
    """One change: make(rows, titles) alters the rows and returns what the caller wants to know."""
    path = os.path.join(folder, "roster.tsv")
    with locked(os.path.join(folder, "roster.lock")):
        rows = load(folder) or []
        titles, old = list(rows[0]) if rows else list(REQUIRED), [dict(r) for r in rows]
        answer = make(rows, titles)
        text = "".join("\t".join(cells) + "\n" for cells in [titles] + [[r[t] for t in titles] for r in rows])
        parse(text.encode(), old)
        save(path, text.encode())
        return answer


def column(rows, titles, title):
    """Add a column that this file does not have yet, so that no old row changes its meaning."""
    if title in titles:
        return
    titles.append(title)
    for r in rows:
        r[title] = "yes" if title == "lead" and r["open"] != "gone" else ""


def add(folder, role, computer):
    """A new seat: the lowest free name, a key that nobody had. Returns its row."""
    role = unicodedata.normalize("NFC", role)
    if not is_role(role):
        raise Bad(f"{role!r} is not a role: one word that begins with a letter, at most 32 letters, digits, _ or -; not 'all', 'owner' or 'nobody'")
    if role.casefold() == "roster":
        raise Bad("the role Roster is only for a program that gives newcomers their seats; this park has none")

    def make(rows, titles):
        for r in rows:
            if r["role"] != role and r["role"].casefold() == role.casefold():
                raise Bad(f"this role is written {r['role']}")
        taken, number = {r["name"].casefold() for r in rows}, 1
        name = f"{role}@{computer}"
        while name.casefold() in taken:
            number += 1
            name = f"{role}@{computer}.{number}"
        second = any(r["role"] == role and r["open"] != "gone" for r in rows)
        if second:
            column(rows, titles, "lead")
        highest = max([int(r["key"][5:]) for r in rows if re.fullmatch(r"seat-[0-9]{1,30}", r["key"])] or [0])
        new = {"key": f"seat-{highest + 1}", "name": name, "role": role, "computer": computer, "open": "yes", "lead": "" if second else "yes", "wake": "self"}
        rows.append({t: new.get(t, "") for t in titles})
        return rows[-1]
    return change(folder, make)


def give_up(folder, name, to, lead=None):
    """The seat goes for ever. All its names lead to the seat `to` from now on, or, with 'nobody', to nobody. If it led others and `to` is none of them, `lead` says who
    leads now. Returns the row that takes over, or None."""
    def make(rows, titles):
        me = next((r for r in rows if r["name"] == name and r["open"] != "gone"), None)
        if not me:
            raise Bad(f"there is no seat {name}, or it was given up already")
        here = [r for r in rows if r is not me]
        heir = None if to == "nobody" else find(here, to) or next((r for r in here if r["open"] != "gone" and r["role"] == to), None)       # the lead itself goes
        if to != "nobody" and not heir:
            raise Bad(f"nobody is called {to}. Say to whom the name {name} leads from now on, or: nobody")
        others = [r for r in rows if r["role"] == me["role"] and r["open"] != "gone" and r is not me]
        led = me.get("lead", "yes") == "yes"
        leader = heir if not lead and heir in others else next((r for r in others if r["name"] == lead), None)
        if (led and others or lead) and not (led and leader):
            raise Bad(f"{name} leads {me['role']}. Say with --lead who leads from now on: {' or '.join(r['name'] for r in others)}" if led and others
                      else f"--lead is only for a seat that leads others, and {name} does not")
        me["open"] = "gone"
        if "lead" in titles:
            me["lead"] = ""
        if leader:
            leader["lead"] = "yes"
        if heir:
            column(rows, titles, "also")
            heir["also"] = ",".join(also(heir) + [name] + also(me))
        return heir
    return change(folder, make)
