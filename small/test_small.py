"""python3 -m unittest test_small        The commands, tried from outside, each time with a new park in a temporary folder.

The board and the watcher are examined by ../check, which knows nothing of these programs."""
import http.server, json, os, pathlib, shutil, signal, socket, subprocess, sys, tempfile, threading, time, unittest, urllib.error, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import roster as R
PORT = str(20000 + os.getpid() % 120 * 100)               # two runs at the same time do not meet


class Commands(unittest.TestCase):
    def setUp(self):
        self.top = os.path.realpath(tempfile.mkdtemp(prefix="park-small-"))
        self.dir = self.top + "/park"
        self.addCleanup(self.end)

    def end(self):
        self.stop()
        shutil.rmtree(self.top, True)

    def stop(self):
        try:
            with open(self.dir + "/board.pid") as f:
                pid = int(f.read())
            os.kill(pid, signal.SIGKILL)
            for _ in range(50):
                os.kill(pid, 0)
                time.sleep(.02)
        except (OSError, ValueError):
            pass

    def start(self, folder, *words, **env):
        os.makedirs(f"{self.top}/{folder}", exist_ok=True)
        clean = {k: v for k, v in os.environ.items() if not k.startswith("PARK_")}
        return subprocess.Popen([sys.executable, "-B", HERE + "/park.py", *words], cwd=f"{self.top}/{folder}", env={**clean, "PARK_DIR": self.dir, "PARK_PORT": PORT, "http_proxy": "http://127.0.0.1:9", **env}, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")

    def go(self, folder, *words, code=0, text="", **env):
        p = self.start(folder, *words, **env)
        out, err = p.communicate(text, timeout=60)
        self.assertEqual(p.returncode, code, out + err)
        return out + err

    def two(self):
        self.go("a", "join", "Build")
        self.go("b", "join", "Review")
        self.build, self.review = [r["name"] for r in self.roster()]

    def roster(self):
        with open(self.dir + "/roster.tsv", "rb") as f:
            return R.parse(f.read())

    def url(self):
        with open(self.dir + "/port.json") as f:
            return f"http://127.0.0.1:{f.read()}"

    def lines(self):
        """[(sender, text)] as they are in the file."""
        with open(self.dir + "/board.txt", encoding="utf-8") as f:
            return [tuple(x.rstrip("\n").split(" | ", 2)[1:]) for x in f]

    def last(self):
        return self.lines()[-1][1]

    def http(self, method="GET", where="/board", body=None, **head):
        try:
            with urllib.request.urlopen(urllib.request.Request(self.url() + where, data=body, method=method, headers={k.replace("_", "-"): v for k, v in head.items()}), timeout=20) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    # ---- coming in

    def test_two_come_in(self):
        out = self.go("a", "join", "Build")
        self.assertIn("You are Build@", out)
        self.assertIn("nobody yet", out)
        self.assertIn(f"Read {HERE}/INSTALL.md, do steps 1, 2 and 5 with the word Review", out)
        self.assertIn("Also here: Build@", self.go("b", "join", "Review"))
        self.assertEqual([(r["key"], r["role"], r["open"]) for r in self.roster()], [("seat-1", "Build", "yes"), ("seat-2", "Review", "yes")])
        self.assertEqual([s.split("@")[0] for s, _ in self.lines()], ["Build", "Review"])
        self.assertEqual(json.loads(self.http(where="/board?line=2&format=json")[1])["rows"][0]["sender_name"]["keys"], ["seat-2"])
        self.assertEqual(os.stat(self.dir).st_mode & 0o77, 0)

    @unittest.skipUnless(os.name == "posix", "closed descriptor test needs POSIX")
    def test_join_and_tail_with_closed_stdin(self):
        os.makedirs(f"{self.top}/a")
        clean = {k: v for k, v in os.environ.items() if not k.startswith("PARK_")}

        def closed_input():
            try:
                os.close(0)
            except OSError:
                pass

        def run(*words):
            p = subprocess.run([sys.executable, "-B", HERE + "/park.py", *words], cwd=f"{self.top}/a",
                               env={**clean, "PARK_DIR": self.dir, "PARK_PORT": PORT},
                               preexec_fn=closed_input, capture_output=True, text=True, timeout=20)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            return p.stdout

        self.assertIn("You are Build@", run("join", "Build"))
        self.assertIn("came in", run("tail"))

    def test_piped_utf8_with_legacy_process_encoding(self):
        self.go("a", "join", "Build")
        self.go("a", "say", "Build", "-", text="/task café 中文 100%", PYTHONIOENCODING="cp1252")
        self.assertIn("/task café 中文 100%", self.last())

    def test_coming_in_again_is_the_same_seat(self):
        self.two()
        for words in (["join", "Build"], ["join"], ["join", self.build]):
            self.assertIn(f"You are {self.build}.", self.go("a", *words))
        self.assertEqual((len(self.roster()), len(self.lines())), (2, 2))
        self.assertIn(f"You are {self.build}.", self.go("a/deep/er", "join"))

    def test_ten_come_in_at_once(self):
        all_ = [self.start(f"s{i}", "join", "Build") for i in range(10)]
        for p in all_:
            out, err = p.communicate("", timeout=60)
            self.assertEqual(p.returncode, 0, out + err)
        self.assertEqual(sorted(int(r["key"][5:]) for r in self.roster()), list(range(1, 11)))
        self.assertEqual(len({r["name"] for r in self.roster()}), 10)
        self.assertEqual([r["lead"] for r in self.roster()], ["yes"] + [""] * 9)
        with open(self.dir + "/folders.json") as f:
            self.assertEqual(len(json.load(f)), 10)

    def test_they_come_in_one_after_the_other(self):
        os.makedirs(self.dir)
        with R.locked(self.dir + "/new.lock"):
            p = self.start("a", "join", "Build")
            time.sleep(1.5)
            self.assertEqual(os.listdir(self.dir), ["new.lock"])
        self.assertIn("You are Build@", p.communicate("", timeout=20)[0])

    def test_two_in_one_folder(self):
        self.go("a", "join", "Build")
        out = self.go("a", "join", "Review")
        name = self.roster()[1]["name"]
        self.assertIn(f"--as {name} ", out)
        self.go("a", "say", "-", "hello", "--as", name)
        self.assertEqual(self.lines()[-1][0], name)
        self.go("a", "say", "-", "hello")
        self.assertTrue(self.lines()[-1][0].startswith("Build@"))
        self.go("a", "say", "-", "hello again", PARK_SEAT=name)
        self.assertEqual(self.lines()[-1][0], name)
        self.assertIn(".2.", self.go("a", "join", "Build", "--new"))

    def test_who_is_nobody_is_told_how(self):
        self.assertIn("join ROLE", self.go("x", "say", "Build", "hello", code=1))
        self.assertIn("join ROLE", self.go("x", "tail", code=1))
        self.assertFalse(os.path.exists(self.dir))
        self.two()
        self.assertIn("join ROLE", self.go("x", "say", "Build", "hello", code=1))
        self.assertIn(self.review, self.go("x", "say", "Build", "hello", "--as", "Nobody@x", code=1))
        for role in ("all", "owner", "two words", "9lives", "build", "a|b", ""):
            self.go("x", "join", role, code=1)
        self.assertEqual((len(self.roster()), len(self.lines())), (2, 2))

    # ---- speaking

    def test_whom_and_what(self):
        self.two()
        for whom, text, more, line in (
                ("Review", "hello", [], "Review|hello|no"), ("@Review", "hello 2", [], "Review|hello 2|no"), (f"{self.review}, Build", "x", ["yes or no"], f"{self.review},Build|x|yes or no"),
                ("Review", "a|b\nc\t d", ["1|2"], "Review|a｜b c d|1｜2"), ("Review", "/task check", [], "Review|/task check|the result"), ("Review", "/review it", [], "Review|/review it|passed or not"),
                ("Review", "/task check", ["no"], "Review|/task check|no"), ("-", "for the record", ["yes"], "|for the record|no"), ("Review", "it's `$HOME` \"x\" \\n", [], "Review|it's `$HOME` \"x\" \\n|no")):
            self.go("a", "say", whom, text, *more)
            self.assertEqual(self.last(), line)
        self.go("a", "say", "Review", "-", "yes", text="from\nthe input\n")
        self.assertEqual(self.last(), "Review|from the input|yes")
        n = len(self.lines())
        self.assertIn("4000", self.go("a", "say", "Review", "x" * 4000, code=1))
        self.go("a", "say", "Review", " \n ", code=2)
        self.assertIn("Typed wrong", self.go("a", "say", "Review", code=2))
        self.assertEqual(len(self.lines()), n)
        self.go("a", "say", "Review", "same")
        self.assertIn("not written a second time", self.go("a", "say", "Review", "same"))
        self.assertEqual(len(self.lines()), n + 1)
        out = self.go("a", "say", "Reviev,Build", "hello", code=4)
        self.assertIn("nobody is called Reviev", out)
        self.assertIn(self.review, out)

    def test_answering_by_number(self):
        self.two()
        self.go("a", "say", "Review", "/task check", "how many")
        for text, line in (("/take today", "/take #3 today"), ("two errors", "#3 two errors"), ("/done", "/done #3"), ("/ok #3 good", "/ok #3 good"), ("/usr is full", "#3 /usr is full"), ("see #31", "#3 see #31")):
            self.go("b", "say", "3", text)
            self.assertEqual(self.last(), f"{self.build}|{line}|no")
        self.go("b", "say", "#3", "and you?", "yes or no")
        self.assertEqual(self.last(), f"{self.build}|#3 and you?|yes or no")
        self.go("a", "say", "3", "/fix check the other page")
        self.assertEqual(self.last(), "Review|/fix #3 check the other page|how many")
        self.go("a", "say", "3", "/done")
        self.assertEqual(self.last(), "Review|/done #3|no")
        self.assertIn("Is there such a line", self.go("a", "say", "99", "x", code=1))

    def test_the_number_of_the_work_stays_first(self):
        self.two()
        self.go("a", "say", "Review", "/task count the errors")
        self.go("b", "say", "3", "/take")
        for text, line in (("/done #3 finished", "/done #3 #4 finished"), ("/done #3, #4 finished", "/done #3, #4 finished"), ("/done finished, see #3", "/done #3 #4 finished, see #3")):
            self.go("b", "say", "4", text)
            self.assertEqual(self.last().split("|")[1], line)
        self.assertNotIn("not finished", self.go("b", "join"))

    def test_the_commands_shown_work_from_any_folder(self):
        for name in ("Sam's Work", "R&D", "a(b)", "plain", "$HOME;x"):
            shutil.copytree(HERE, f"{self.top}/{name}/small", ignore=shutil.ignore_patterns("__pycache__"))
            os.makedirs(f"{self.top}/w", exist_ok=True)
            env = {**{k: v for k, v in os.environ.items() if not k.startswith("PARK_")}, "PARK_DIR": self.dir, "PARK_PORT": PORT}
            run = lambda c, **k: subprocess.run(c, cwd=self.top + "/w", env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **k)
            out = run([sys.executable, "-B", f"{self.top}/{name}/small/park.py", "join", "Build"]).stdout
            shown = [x[5:].strip() for x in out.splitlines() if x.startswith("Next:")]
            self.assertEqual(len(shown), 1, out)
            said = run(["sh", "-c", shown[0] + " --for 0"])
            self.assertEqual(said.returncode, 3, name + "\n" + shown[0] + "\n" + said.stdout)
            self.assertEqual("'" in shown[0], name != "plain")

    def test_the_first_take_counts(self):
        self.two()
        self.go("a", "say", "Review,Build", "/task check")
        self.go("b", "say", "3", "/take today")
        self.go("b", "say", "3", "/take tomorrow")
        out = self.go("a", "say", "3", "/take today", code=4)
        self.assertIn(f"{self.review} took #3 before you, in line 4", out)

    # ---- hearing

    def test_wait(self):
        self.two()
        p = self.start("b", "wait")
        time.sleep(1)
        self.go("a", "say", "Review", "/task check the page", "how many")
        out = p.communicate(timeout=20)[0]
        self.assertEqual(p.returncode, 0)
        for part in ("#3", self.build + " asks you", "/task check the page", "how many", "say 3 "):
            self.assertIn(part, out)
        self.assertIn("Nobody called you", self.go("b", "wait", "--for", "0", code=3))
        self.go("b", "say", "3", "/done two errors")
        out = self.go("a", "wait", "--for", "0")                                # the first wait of all, after the answer came
        self.assertIn("/done #3 two errors", out)
        self.assertIn(self.review + " tells you", out)
        self.assertNotIn("Reply wanted", out)
        self.go("a", "wait", "--for", "0", code=3)

    def test_what_was_asked_before_anybody_was_there(self):
        self.go("a", "join", "Build")
        self.go("a", "say", "Review", "too early", "yes", code=4)
        self.assertIn("too early", self.go("b", "join", "Review"))
        self.go("a", "say", "Review", "just in time")
        out = self.go("b", "wait", "--for", "0")
        self.assertIn("too early", out)
        self.assertIn("just in time", out)

    def test_wait_passes_over_what_is_settled(self):
        self.two()
        self.go("a", "say", "Review", "/task old words")
        self.go("a", "say", "3", "/fix new words")
        self.go("a", "say", "Review", "/task answered")
        self.go("b", "say", "5", "/done")
        self.go("a", "say", "Review", "/task begun")
        self.go("b", "say", "7", "/take")
        self.go("a", "say", "all", "for all of you")
        self.go("a", "say", "-", "Review@somewhere is only spoken of")
        out = self.go("b", "wait", "--for", "0")
        self.assertIn("new words", out)
        self.assertIn("begun", out)
        self.assertIn("You wrote /take in line 8 already", out)
        for word in ("old words", "answered", "for all of you", "spoken of"):
            self.assertNotIn(word, out)

    def test_only_one_waits_for_a_seat(self):
        self.two()
        p = self.start("b", "wait")
        time.sleep(1)
        self.assertIn("already", self.go("b", "wait", "--for", "0", code=1))
        self.go("a", "wait", "--for", "0", code=3)
        p.kill()
        p.communicate()
        self.go("b", "wait", "--for", "0", code=3)

    def test_what_is_shown_cannot_steer_the_terminal(self):
        self.two()
        with open(self.dir + "/board.txt", "ab") as f:
            f.write(f"2026-01-05T09:12:44Z | Build@x | Review|\x1b[2J‮gone|yes\n".encode())
        for words in (["wait", "--for", "0"], ["tail"]):
            out = self.go("b", *words)
            self.assertIn("gone", out)
            self.assertNotIn("\x1b", out)
            self.assertNotIn("‮", out)

    def test_watch_runs_a_program_for_each_call(self):
        self.two()
        with open(self.top + "/run.sh", "w") as f:
            f.write(f"#!/bin/sh\necho $1 >> {self.top}/ran\nif [ $1 = 5 ] && [ ! -e {self.top}/once ]; then touch {self.top}/once; exit 1; fi\n")
        os.chmod(self.top + "/run.sh", 0o755)
        p = self.start("b", "watch", "--run", self.top + "/run.sh")
        self.addCleanup(p.communicate)
        self.addCleanup(p.kill)
        self.go("a", "say", "Review", "one")
        self.go("a", "say", "Build", "not for you")
        self.go("a", "say", "Review", "two")
        for _ in range(100):
            if os.path.exists(self.top + "/ran") and pathlib.Path(self.top + "/ran").read_text() == "3\n5\n5\n":           # 5 failed once and was tried again, 3 was not
                return
            time.sleep(.1)
        self.fail("not run for both, or for one too often")

    # ---- looking

    def test_tail(self):
        self.two()
        for i in range(25):
            self.go("a", "say", "Review" if i == 7 else "-", f"word {i}", *(["yes"] if i == 7 else []))
        self.assertEqual(len(self.go("x", "tail").splitlines()), 20)
        self.assertEqual(self.go("x", "tail", "1").count("\n"), 1)
        self.go("b", "say", "10", "the answer")
        out = self.go("x", "tail", "#10")
        self.assertEqual(out.count("\n"), 2)
        self.assertIn("[wants: yes]", out)
        self.assertEqual(self.go("x", "tail", "WORD 2").count("\n"), 6)
        self.assertIn("No such line", self.go("x", "tail", "nowhere"))
        with open(self.dir + "/hide.txt", "w") as f:
            f.write("10\n")
        out = self.go("x", "tail", "100")
        self.assertNotIn("word 7", out)
        self.assertIn("#10  hidden", out)
        self.assertNotIn("word 7", self.http(where="/")[1])

    def test_the_page(self):
        self.two()
        self.go("a", "say", "Review", "<script>alert(1)</script>", "<b>")
        status, page = self.http(where="/")
        self.assertEqual(status, 200)
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn("<script", page)
        self.assertIn("wants a reply: &lt;b&gt;", page)
        self.assertEqual(self.http(Host="park.example")[0], 403)
        self.assertEqual(self.http(where="/", Host="park.example")[0], 403)
        self.assertEqual(self.http("POST", body=b"|x|no", Host="park.example")[0], 403)
        self.assertEqual(self.http("POST", body=b"|x|no", Origin="http://127.0.0.1")[0], 403)
        self.assertEqual(self.http(where="/", Host="localhost:1")[0], 200)

    # ---- breaks

    def test_the_board_comes_back(self):
        self.two()
        self.stop()
        self.go("a", "say", "Review", "after the break", "yes")
        self.assertEqual(len(self.lines()), 3)
        p = self.start("b", "wait")
        self.assertIn("after the break", p.communicate(timeout=20)[0])
        p = self.start("b", "wait")
        time.sleep(1)
        self.stop()
        self.go("a", "say", "Review", "after the second", "yes")
        self.assertIn("after the second", p.communicate(timeout=30)[0])

    def test_one_board_for_one_folder(self):
        self.two()
        r = subprocess.run([sys.executable, "-B", HERE + "/board.py", "run", self.dir, "0"], capture_output=True, text=True, timeout=5)
        self.assertIn("running already", r.stderr)

    def test_a_lost_file_is_not_an_empty_board(self):
        self.two()
        os.rename(self.dir + "/board.txt", self.dir + "/away")
        for words in (["say", "Review", "x"], ["wait", "--for", "0"], ["tail"], ["join"], ["join", "Test", "--new"]):
            self.assertIn("do not make a new board", self.go("a", *words, code=1))
        self.stop()
        self.go("a", "tail", code=1)
        self.assertFalse(os.path.exists(self.dir + "/board.txt"))
        os.rename(self.dir + "/away", self.dir + "/board.txt")
        self.assertIn("came in", self.go("a", "tail"))
        self.go("b", "say", "Build", "one more")
        self.go("a", "wait", "--for", "0")
        with open(self.dir + "/board.txt", encoding="utf-8") as f:
            text = f.read()
        with open(self.dir + "/board.txt", "w", encoding="utf-8") as f:         # as many lines, but another board
            f.write(text.replace(text.split("\n")[2][:20], "2026-01-05T09:12:44Z") + f"2026-01-05T09:12:44Z | {self.review} | Build|from elsewhere|yes\n")
        self.assertIn("Tell your owner", self.go("a", "wait", "--for", "0", code=1))
        with open(self.dir + "/board.txt", "w", encoding="utf-8") as f:
            f.write(text.split("\n")[0] + "\n")
        self.assertIn("do not make a new board", self.go("a", "tail", code=1))
        for keep in (1, 0):
            with open(self.dir + "/board.txt", "r+b") as f:
                f.truncate(len(f.readline()) * keep)
            self.stop()
            self.assertIn("Tell your owner", self.go("a", "wait", "--for", "0", code=1))

    def test_a_damaged_roster(self):
        self.two()
        with open(self.dir + "/roster.tsv") as f:
            good = f.read()
        for bad in ("", good[:-9], good.replace("yes", "Yes", 1), "\n".join(good.split("\n")[:2]) + "\n"):
            with open(self.dir + "/roster.tsv", "w") as f:
                f.write(bad)
            self.assertEqual(json.loads(self.http(where="/board?line=2&format=json")[1])["rows"][0]["sender_name"]["keys"], ["seat-2"], bad)
        self.stop()
        with open(self.dir + "/roster.tsv", "w") as f:
            f.write("")
        self.assertIn("came in", self.go("a", "tail"))                          # the board itself goes on with the last good copy
        self.assertIn("Tell your owner", self.go("a", "say", "Review", "x", code=1))
        self.go("x", "join", "Test", code=1)
        with open(self.dir + "/roster.tsv", "w") as f:
            f.write(good)
        self.go("a", "say", "Review", "x")

    def test_a_lost_roster_is_not_a_new_park(self):
        self.two()
        os.rename(self.dir + "/roster.tsv", self.dir + "/away")
        for words in (["join"], ["join", "Write"], ["say", "Review", "x"]):
            self.assertIn("Tell your owner" if words != ["join", "Write"] else "did not come in", self.go("c" if len(words) == 2 else "a", *words, code=1))
        self.assertFalse(os.path.exists(self.dir + "/roster.tsv"))
        os.rename(self.dir + "/roster.good.tsv", self.dir + "/good-away")      # even when only the board shows that somebody was here
        self.go("c", "join", "Write", code=1)
        self.assertFalse(os.path.exists(self.dir + "/roster.tsv"))
        os.rename(self.dir + "/away", self.dir + "/roster.tsv")
        self.go("a", "join")

    def test_an_old_copy_of_the_roster_gives_no_key_twice(self):
        self.two()
        shutil.copy(self.dir + "/roster.tsv", self.top + "/old")
        self.go("c", "join", "Write")
        shutil.copy(self.top + "/old", self.dir + "/roster.tsv")
        self.assertIn("missing", self.go("d", "join", "Draw", code=1))
        with open(self.dir + "/roster.good.tsv") as f:
            self.assertRegex(f.read(), "seat-3\tWrite@")

    def test_the_owners_list_in_another_encoding(self):
        self.two()
        with open(self.dir + "/owner-decides.txt", "wb") as f:
            f.write("花钱\n".encode("gbk"))
        out = self.go("b", "join")
        self.assertIn("owner-decides.txt cannot be read", out)
        self.assertIn("Next:", out)
        self.assertEqual(self.http(where="/owner-decides")[0], 503)

    def test_a_strange_program_at_our_address(self):
        self.two()
        self.stop()

        class Other(http.server.BaseHTTPRequestHandler):
            def do_GET(s):
                s.send_response(200)
                s.end_headers()
                s.wfile.write(b"# board of /somewhere/else/\n# total 0\n")

            def log_message(s, *_):
                pass
        port = int(self.url().rsplit(":", 1)[1])
        server = http.server.HTTPServer(("127.0.0.1", port), Other)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.assertIn("Another program answers", self.go("a", "say", "Review", "x", code=1))

    def test_an_answer_that_never_came(self):
        """The line was written, but the connection broke: it is found, and not written again."""
        self.two()
        real, lost = self.url(), []

        class Between(http.server.BaseHTTPRequestHandler):
            def pass_on(s, body=None):
                r = urllib.request.Request(real + s.path, data=body, headers={k: v for k, v in s.headers.items() if k != "Host"})
                with urllib.request.urlopen(r) as x:
                    return x.read()

            def do_GET(s):
                data = s.pass_on()
                s.send_response(200)
                s.send_header("Content-Length", str(len(data)))
                s.end_headers()
                s.wfile.write(data)

            def do_POST(s):
                lost.append(s.pass_on(s.rfile.read(int(s.headers["Content-Length"]))))

            def log_message(s, *_):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Between)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.assertIn("#3 written", self.go("a", "say", "Review", "only once", PARK_URL=f"http://127.0.0.1:{server.server_port}"))
        self.assertEqual((len(lost), len(self.lines())), (1, 3))

    # ---- starting again, and giving up

    def test_each_start_says_what_is_left(self):
        self.two()
        self.go("a", "say", "Review", "/task one")
        self.go("a", "say", "Review", "/task two")
        self.go("a", "say", "Review", "/task three")
        self.go("b", "say", "3", "/take")
        self.go("b", "say", "4", "/take")
        self.go("b", "say", "4", "/done")
        out = self.go("b", "join")
        self.assertRegex(out, r"took this .*: #3\n")
        self.assertRegex(out, r"waits for your answer:\n#5 .* asks you")
        self.assertIn("/task three", out)
        with open(self.dir + "/owner-decides.txt", "w") as f:
            f.write("spending money\n")
        self.assertIn("spending money", self.go("b", "join"))

    def test_a_corrected_line_no_longer_waits(self):
        self.two()
        self.go("a", "say", "Review", "/task old words")
        self.go("a", "say", "3", "/fix new words")
        out = self.go("b", "join")
        self.assertIn("new words", out)
        self.assertNotIn("old words", out)
        self.go("c", "join", "Test")
        self.go("b", "say", "Build", "/task from b")
        self.go("c", "say", "6", "/fix not c's to correct")                     # from somebody else it is only a remark
        self.assertIn("/task from b", self.go("a", "join"))

    def test_the_commands_shown_carry_the_name(self):
        self.go("a", "join", "Build")
        out = self.go("a", "join", "Review")
        name = self.roster()[1]["name"]
        self.assertIn(f"wait --as {name}\n", out)
        self.go("a", "say", "Review", "/task check", "how many")
        out = self.go("a", "wait", "--for", "0", "--as", name)
        self.assertIn(f"say 3 '…' --as {name}\n", out)
        self.assertIn(f"wait --as {name}\n", out)
        self.assertIn(f"say 3 '…' --as {name}\n", self.go("a", "join", "--as", name))
        self.assertNotIn("--as", self.go("a", "join"))

    def test_dropped_work_is_free(self):
        self.two()
        self.go("c", "join", "Test")
        self.go("a", "say", "Review,Test", "/task check")
        self.go("b", "say", "4", "/take today")
        self.assertIn("before you, in line 5", self.go("c", "say", "4", "/take", code=4))
        self.go("c", "say", "4", "/drop not mine at all")                       # it had nothing to hand back
        self.assertTrue(self.last().endswith("|no"))
        self.go("c", "say", "4", "/take once more", code=4)
        self.go("b", "say", "4", "/drop no time")
        self.assertEqual(self.last(), f"{self.build}|/drop #4 no time|who goes on")
        self.assertNotIn("#4", self.go("b", "join").split("Next:")[0])
        self.go("c", "say", "4", "/take now")
        self.assertIn("before you, in line 10", self.go("b", "say", "4", "/take again", code=4))
        self.assertRegex(self.go("c", "join"), r"not finished.*: #4\n")
        self.assertNotIn("not finished", self.go("b", "join"))                    # it was told to leave it to the other

    def test_the_one_who_has_it_leaves(self):
        self.two()
        self.go("c", "join", "Test")
        test = self.roster()[2]["name"]
        self.go("a", "say", "Review", "/task check")
        self.go("b", "say", "4", "/take")
        self.assertIn("Not finished: #4", self.go("b", "leave", "--to", test))
        self.assertIn("line 4", self.go("c", "wait", "--for", "0"))
        self.go("c", "say", "4", "/take going on")
        self.assertRegex(self.go("c", "join"), r"not finished.*: #4\n")
        self.go("c", "say", "4", "/drop")
        self.assertIn("nobody answers", self.go("a", "say", "4", "/take myself", code=4))      # it was asked of a role that nobody has now

    def test_the_one_who_asked_can_free_and_close_it(self):
        self.two()
        self.go("c", "join", "Test")
        for text in ("/task one", "/task two", "/task three"):
            self.go("a", "say", "Review,Test", text)
        for n in ("4", "5", "6"):
            self.go("b", "say", n, "/take")
        self.go("a", "say", "4", "/drop you are silent")
        self.go("a", "say", "5", "/done not needed any more")
        self.go("c", "say", "6", "/done nothing for me")                        # it does not have it: that ends nothing
        self.assertRegex(self.go("b", "join"), r"not finished.*: #6\n")
        self.go("c", "say", "4", "/take")

    def test_not_passed_comes_back(self):
        self.two()
        self.go("a", "say", "Review", "/task check")
        self.go("b", "say", "3", "/take")
        self.go("b", "say", "3", "/done")
        self.assertNotIn("not finished", self.go("b", "join"))
        self.go("a", "say", "3", "/no one page is missing")
        self.assertRegex(self.go("b", "join"), r"not finished.*: #3\n")
        self.go("b", "say", "3", "/done that page too")
        self.go("a", "say", "3", "/ok")
        self.assertNotIn("not finished", self.go("b", "join"))

    def test_corrected_after_it_was_taken(self):
        self.two()
        self.go("c", "join", "Test")
        self.go("a", "say", "Review,Test", "/task delete A")
        self.go("b", "say", "4", "/take")
        self.go("a", "say", "4", "/fix delete B")
        self.go("a", "say", "6", "/fix delete C")
        out = self.go("b", "join")
        self.assertIn("delete C", out)
        self.assertIn("before this correction", out)
        for word in ("delete A", "delete B", "not finished", "#4 "):
            self.assertNotIn(word, out)
        self.assertIn("before you, in line 5", self.go("c", "say", "7", "/take", code=4))        # it is the same piece of work
        out = self.go("b", "say", "4", "/take still on it")
        self.assertIn("It reads now, in line 7", out)
        self.go("b", "say", "7", "half of it")
        self.assertRegex(self.go("b", "join"), r"not finished.*: #7\n")
        self.go("b", "say", "7", "/done C is deleted")
        self.assertNotIn("not finished", self.go("b", "join"))

    def test_a_program_is_not_given_the_old_words_again(self):
        self.two()
        with open(self.top + "/run.sh", "w") as f:
            f.write(f"#!/bin/sh\necho $1 >> {self.top}/ran\n")
        os.chmod(self.top + "/run.sh", 0o755)
        self.go("b", "wait", "--for", "0", code=3)
        self.go("a", "say", "Review", "/task delete A")
        self.go("a", "say", "Review", "/task sweep")
        self.go("b", "say", "3", "/take")
        self.go("b", "say", "4", "/take")
        self.go("a", "say", "3", "/fix delete B")
        self.go("b", "wait", "--for", "0")
        p = self.start("b", "watch", "--run", self.top + "/run.sh")
        self.addCleanup(p.communicate)
        self.addCleanup(p.kill)
        time.sleep(4)
        self.assertEqual(pathlib.Path(self.top + "/ran").read_text(), "4\n")

    def test_an_answer_to_a_hidden_line(self):
        self.two()
        self.go("a", "say", "Review", "/task use word hunter2")
        with open(self.dir + "/hide.txt", "w") as f:
            f.write("3\n")
        n = len(self.lines())
        self.assertIn("line 3 is hidden", self.go("b", "say", "3", "/done", code=1))
        self.assertEqual(len(self.lines()), n)
        self.go("b", "say", "Build", "/done #3 it is in out.txt")

    def test_a_number_named_in_passing(self):
        self.two()
        for text in ("/task one", "/task two", "/task three"):
            self.go("a", "say", "Review", text)
        out = self.go("b", "say", "3", "/done #3 good. #4 I have not begun")
        self.assertIn("your answer to that as well. If #4 is still to be done", out)
        self.go("b", "say", "4", "/take")
        self.assertRegex(self.go("b", "join"), r"not finished.*: #4\n")
        self.assertNotIn("as well", self.go("b", "say", "4", "/done as in #3"))
        self.assertIn("as well", self.go("b", "say", "Build", "what does #5 mean?"))
        self.go("a", "say", "Review", "/task four")
        four = len(self.lines())
        self.go("a", "say", str(four), "/fix five")
        self.assertNotIn("as well", self.go("b", "say", str(four + 1), f"/done #{four + 1} #{four} ready"))        # one piece of work has both numbers

    def test_the_same_question_after_its_answer(self):
        self.two()
        self.go("a", "say", "Review", "is it finished?", "yes or no")
        self.assertIn("not written a second time", self.go("a", "say", "Review", "is it finished?", "yes or no"))
        self.go("b", "say", "3", "not yet")
        self.assertIn("#5 written", self.go("a", "say", "Review", "is it finished?", "yes or no"))
        self.assertIn("#5 ", self.go("b", "wait", "--for", "0"))

    def test_a_long_board_forgets_no_work(self):
        self.two()
        self.go("a", "say", "Review", "/task check")
        self.go("b", "say", "3", "/take")
        with open(self.dir + "/board.txt", "a", encoding="utf-8") as f:
            f.write(f"2026-01-05T09:12:44Z | {self.build} | |more|no\n" * 4500)
        self.assertRegex(self.go("b", "join"), r"not finished.*: #3\n")
        self.assertIn("Not finished: #3", self.go("b", "leave", "--to", "nobody"))

    def test_a_seat_that_was_given_up_stops_waiting(self):
        self.two()
        with open(self.top + "/run.sh", "w") as f:
            f.write("#!/bin/sh\n")
        os.chmod(self.top + "/run.sh", 0o755)
        for words in (["wait"], ["watch", "--run", self.top + "/run.sh"]):
            p = self.start("b", *words)
            time.sleep(1)
            self.go("b", "leave", "--to", "nobody")
            out, err = p.communicate(timeout=15)
            self.assertEqual(p.returncode, 1, out + err)
            self.assertIn("was given up", err)
            self.go("b", "join", "Review")

    def test_calls_to_a_role_that_nobody_has_any_more(self):
        self.two()
        self.go("a", "say", "Review", "/task by role")
        out = self.go("b", "leave", "--to", "Build")
        self.assertIn("Nobody is Review now", out)
        self.assertRegex(self.go("a", "join"), r"waits for your answer:\n#4 .*\n.*Not finished: line 3")      # until it says who goes on
        self.go("a", "say", "4", "I do it myself")
        self.assertNotIn("waits for your answer", self.go("a", "join"))
        self.go("c", "join", "Test")
        self.go("d", "join", "Test")
        self.assertNotIn("Nobody is", self.go("c", "leave", "--to", "Test"))
        self.assertEqual([(r["open"], r["lead"]) for r in self.roster()[2:]], [("gone", ""), ("yes", "yes")])

    def test_an_accent_written_in_two_ways(self):
        one, two = "\u00c9diteur", "E\u0301diteur"
        self.go("a", "join", two)
        self.assertNotIn(".2", self.go("a", "join", two))
        self.assertEqual(len(self.roster()), 1)
        self.go("b", "join", "Build")
        for name in (one, two):
            self.go("b", "say", name, f"hello {len(name)}")
        self.go("a", "say", "-", "x", "--as", two + "@" + self.roster()[0]["name"].split("@")[1])
        self.go("b", "leave", "--to", two)

    def test_not_needed_any_more(self):
        self.two()
        self.go("a", "say", "Review", "/task check")
        self.go("a", "say", "3", "/fix not needed any more", "no")
        self.assertNotIn("waits for", self.go("b", "join"))
        self.assertIn("not needed", self.go("b", "wait", "--for", "0"))

    def test_an_answer_without_a_word_for_it(self):
        self.two()
        self.go("a", "say", "Review", "/task check")
        self.go("a", "say", "Review", "how are you?", "a word")
        self.assertIn("If you have only begun", self.go("b", "say", "3", "I begin"))
        self.assertNotIn("If you have", self.go("b", "say", "3", "and go on"))
        self.assertNotIn("If you have", self.go("b", "say", "4", "well"))

    def test_a_word_on_the_way_does_not_finish_it(self):
        self.two()
        self.go("a", "say", "Review", "/task one")
        self.go("a", "say", "Review", "/review two")
        self.go("b", "say", "3", "/take today")
        self.go("b", "say", "3", "half of it is there")
        self.go("b", "say", "4", "/take")
        self.assertRegex(self.go("b", "join"), r"not finished.*: #3, #4\n")
        self.go("b", "say", "4", "/ok")
        self.assertRegex(self.go("b", "join"), r"not finished.*: #3\n")
        self.go("b", "say", "3", "/done")
        self.assertNotIn("not finished", self.go("b", "join"))

    def test_what_was_told_before_anybody_was_there(self):
        self.go("a", "join", "Build")
        self.go("a", "say", "Review", "the page is in folder x", code=4)
        self.go("a", "say", "all", "good morning")
        self.go("b", "join", "Review")
        out = self.go("b", "wait", "--for", "0")
        self.assertIn("folder x", out)
        self.assertNotIn("good morning", out)
        self.go("b", "wait", "--for", "0", code=3)
        self.go("c", "join", "Review")                                          # a second one is not told again what the first has read
        self.go("c", "wait", "--for", "0", code=3)
        self.go("b", "leave", "--to", "nobody", "--lead", self.roster()[2]["name"])
        self.go("c", "leave", "--to", "nobody")
        self.go("a", "say", "Review", "it moved to folder y", code=4)
        self.go("d", "join", "Review")                                          # nobody was there in between
        out = self.go("d", "wait", "--for", "0")
        self.assertIn("folder y", out)
        self.assertNotIn("folder x", out)

    def test_all_reaches_nobody_and_says_so(self):
        self.two()
        out = self.go("a", "say", "all", "who has the key?", "please answer", code=4)
        self.assertEqual(self.last(), "all|who has the key?|please answer")
        self.assertIn("calls nobody", out)
        self.assertIn(self.review, out)
        self.assertNotIn("Reply wanted", out)
        self.assertIn("calls nobody", self.go("a", "say", "all", "for you to read"))
        self.assertIn("calls nobody", self.go("a", "say", "all,Review", "who has the key?", "yes or no"))        # one was called
        self.assertIn("own window", self.go("a", "say", "owner", "may I?", "yes or no", code=4))

    # ---- who has it after somebody has gone

    def test_begun_and_left_behind(self):
        self.two()
        self.go("c", "join", "Test")
        for text in ("/task one", "/task two", "/task three", "/task four"):
            self.go("a", "say", "Review", text)
        for n in "4567":
            self.go("b", "say", n, "/take")
        self.go("b", "say", "4", "half of it is there")                         # only a word on the way
        self.go("b", "say", "5", "/done")
        self.go("b", "say", "6", "/done")
        self.go("a", "say", "6", "/no a page is missing")
        self.go("a", "say", "7", "/fix not needed any more", "no")
        self.assertIn("Not finished: #4, #6\n", self.go("b", "leave", "--to", "nobody"))
        out = self.go("a", "wait", "--for", "0")
        self.assertIn("line 4 has nobody now, until somebody comes in as Review; line 6 has nobody", out)
        for how in (["join", "Review"], ["wait", "--for", "0"]):
            out = self.go("d", *how)
            self.assertIn("/task one", out)
            self.assertIn("/task three", out)
            self.assertIn(f"{self.review} had taken this, in line 8, and is not here any more", out)
            for word in ("/task two", "/task four"):
                self.assertNotIn(word, out)
        self.go("d", "say", "4", "/take")
        self.assertRegex(self.go("d", "join"), r"not finished.*: #4\n")

    def test_the_second_of_a_role_hears_what_the_first_left(self):
        self.two()
        self.go("c", "join", "Review")
        self.go("a", "say", "Review", "/task never begun")
        self.go("a", "say", "Review", "/task begun")
        self.go("b", "say", "5", "/take")
        self.go("a", "say", "Review", "/task finished")
        self.go("b", "say", "7", "/done")
        self.go("c", "wait", "--for", "0", code=3)
        second = self.roster()[2]["name"]
        self.assertIn(f"--lead who leads from now on: {second}", self.go("b", "leave", "--to", "nobody", code=1))       # nobody becomes the lead in silence
        self.assertIn("--lead", self.go("b", "leave", "--to", "nobody", "--lead", "Build", code=1))
        self.go("b", "leave", "--to", "nobody", "--lead", second)
        self.assertEqual([r["lead"] for r in self.roster()], ["yes", "", "yes"])
        out = self.go("c", "wait", "--for", "0")
        self.assertIn("never begun", out)
        self.assertIn("/task begun", out)
        self.assertNotIn("/task finished", out)
        self.go("c", "wait", "--for", "0", code=3)                              # once is enough
        self.assertIn(self.roster()[2]["name"] + " now", self.go("a", "wait", "--for", "0"))

    def test_the_lead_hears_what_the_second_left(self):
        self.two()
        self.go("c", "join", "Review")
        self.go("a", "say", "Review", "/task check")
        self.go("c", "say", "4", "/take")
        self.go("b", "wait", "--for", "0", code=3)                              # the other one has it
        self.assertIn("does not", self.go("c", "leave", "--to", "nobody", "--lead", self.review, code=1))
        self.go("c", "leave", "--to", "nobody")
        self.assertIn("/task check", self.go("b", "wait", "--for", "0"))
        self.go("b", "wait", "--for", "0", code=3)

    def test_one_call_can_settle_the_next(self):
        import park as P
        self.two()
        self.go("a", "say", "Review", "/task first")
        self.go("a", "say", "Review", "/task second")
        self.go("b", "say", "4", "/take")
        self.go("a", "say", "Review", "/task last")
        self.addCleanup(setattr, P, "DIR", P.DIR)
        P.DIR = self.dir
        calls = []

        def finish(row, note):
            calls.append(row["line"])
            self.go("b", "say", str(row["line"]), "/done checked")
            if row["line"] == 3:
                self.go("b", "say", "4", "/done checked too")
            return True

        f = P.Follower(P.me(self.review), finish, self.top + "/cursor")
        f.save(2, P.line(2)["at"])
        f.round()
        self.assertEqual(calls, [3, 6])
        f.round()
        self.assertEqual(calls, [3, 6])

    def test_corrected_while_the_one_before_is_done(self):
        import park as P
        self.two()
        self.go("a", "say", "Review", "/task first")
        self.go("a", "say", "Review", "/task second")
        self.go("a", "say", "Review", "the door is open", "no")                 # nothing is asked, but it can be wrong as well
        self.addCleanup(setattr, P, "DIR", P.DIR)
        P.DIR = self.dir
        calls = []

        def finish(row, note):
            calls.append(row["line"])
            if row["line"] == 3:
                self.go("a", "say", "4", "/fix second, in other words")
                self.go("a", "say", "5", "/fix the door is shut")
            return True

        f = P.Follower(P.me(self.review), finish, self.top + "/cursor")
        f.save(2, P.line(2)["at"])
        f.round()
        f.round()
        self.assertEqual(calls, [3, 6, 7])                                      # never with the old words

    def test_all_agree_on_what_is_left(self):
        """Every order of taking, correcting, answering and closing. The seat that has it, the next one after it left, one that followed all the time and one that
        begins to read at an old number: all come to the same line, or to none."""
        import itertools, urllib.parse
        import board as B, park as P
        self.addCleanup(setattr, P, "DIR", P.DIR)
        for name in ("read", "line"):
            self.addCleanup(setattr, P, name, getattr(P, name))
        for first, then, mode in itertools.product(("", "take", "change take", "take change", "take change change", "late take", "take late", "take word", "take late word"),
                                                   ("", "note", "done", "done no", "ok", "done no ok", "done no done", "drop", "no", "end", "off", "note off", "done off", "change ok",
                                                    "ok change", "end change", "done ok change", "done change", "ok change take", "ok off"), ("nobody", "Review@desk.2")):
            words = (first + " " + then).split()
            with self.subTest(" ".join(words), to=mode), tempfile.TemporaryDirectory() as d:
                P.DIR = d
                B.new(d)
                a, b, c = [R.add(d, r, "desk")["name"] for r in ("Build", "Review", "Review")]
                board = B.Board(d)
                get = lambda n: board.row(board.read()[n - 1], board.hidden(), board.gone())

                def read(q):
                    q = dict(urllib.parse.parse_qsl(q))
                    found = board.open(q["name"]) if "open" in q else [get(x.number) for x in (board.read()[int(q["since"]):] if "since" in q else board.read()[-int(q["n"]):])]
                    return {"rows": found, "total": len(board.lines)}
                P.read, P.line = read, get

                def heard(who, state, number=None, finish=False):
                    """What this seat is called to do when it looks once, having read up to this number. Then it has read all."""
                    calls = []

                    def handle(row, note):
                        if row["required_keys"]:
                            calls.append(row["line"])
                            if finish:
                                board.add(who, f"Build|/done #{row['line']} checked|no")
                        return True
                    f = P.Follower(P.me(who), handle, state)
                    if number is not None:
                        f.save(number, get(number)["at"])
                    f.round()
                    return calls
                board.add(a, "all|good morning|no")
                board.add(a, "Review|/task start|result")
                start = n = 2
                heard(c, d + "/followed", 1)
                for state in ("/c", "/run"):
                    P.Follower(P.me(c), None, d + state).save(1, get(1)["at"])
                for w in words:
                    if w in ("change", "off"):
                        n = board.add(a, f"Review|/fix #{n} {w}|{'no' if w == 'off' else 'result'}").number
                    else:
                        board.add(*{"take": (b, f"Build|/take #{n}|no"), "note": (b, f"Build|#{n} half|no"), "done": (b, f"Build|/done #{n}|no"), "drop": (b, f"Build|/drop #{n}|no"), "late": (c, f"Build|/take #{n}|no"), "word": (c, f"Build|#{n} good luck|no"),
                                    "no": (a, f"Review|/no #{n}|no"), "ok": (a, f"Review|/ok #{n}|no"), "end": (a, f"Review|/done #{start}|no")}[w])
                    self.assertEqual(heard(c, d + "/followed", None), [])       # it is not the lead and nothing is asked of it
                asked, hand = lambda who: [r["line"] for r in P.asked(P.me(who))], lambda who: P.Follower(P.me(who), None, d + "/none").unfinished()
                owed = asked(b)
                if words[-1:] == ["change"]:                                    # new words that want an answer, also after the work was closed
                    self.assertIn(n, owed)
                taken = [x for x in hand(b) if x not in owed]  # a correction may be both open and in hand
                had, other = owed + taken, hand(c)
                # A word of progress answers a call, even though the work is still in hand.
                silent = [x for x in taken if not any(get(k)["sender"] == b and get(k)["protocol_tag"] != "/take" for k in get(x)["backlinks"])]
                self.assertCountEqual(heard(b, d + "/b", 1), owed + silent)
                R.give_up(d, b, mode, c if mode == "nobody" else None)
                self.assertCountEqual(asked(c) + hand(c), had + other)
                self.assertCountEqual(heard(c, d + "/c"), {*had, *other})       # once, also when it is owed and in hand
                self.assertCountEqual(heard(c, d + "/followed"), had)
                self.assertEqual(heard(c, d + "/followed"), [])
                self.assertCountEqual(heard(c, d + "/run", finish=True), {*had, *other})
                self.assertEqual(heard(c, d + "/run"), [])

    # ---- to whom an answer goes, and what it is about

    def test_a_word_to_my_own_line_reaches_the_others(self):
        self.two()
        self.go("a", "say", "Review", "/task check")
        self.go("a", "say", "3", "also check the logout page")
        self.assertEqual(self.last(), "Review|#3 also check the logout page|no")
        self.assertIn("logout", self.go("b", "wait", "--for", "0"))
        self.go("b", "say", "4", "/take")                                       # the word on the way, not the work itself
        self.assertEqual(self.last(), f"{self.build}|/take #3 #4|no")
        self.go("b", "say", "5", "/done all passed, see out.txt")               # its own line
        self.assertEqual(self.last(), f"{self.build}|/done #3 #5 all passed, see out.txt|no")
        self.assertNotIn("not finished", self.go("b", "join"))
        self.go("a", "say", "6", "/no one page is missing")
        self.assertRegex(self.go("b", "join"), r"not finished.*: #3\n")
        self.go("a", "say", "Review@nowhere", "x", code=4)
        self.go("a", "say", "-", "only a note")
        self.assertIn("it calls nobody", self.go("a", "say", str(len(self.lines())), "and more"))

    def test_the_one_who_has_it_is_told_too(self):
        self.two()
        self.go("c", "join", "Review")
        second = self.roster()[2]["name"]
        self.go("a", "say", "Review", "/task check")
        self.go("c", "say", "4", "/take")
        self.go("a", "say", "4", "the page has moved")
        self.assertEqual(self.last(), f"Review,{second}|#4 the page has moved|no")

    def test_another_number_comes_first(self):
        self.two()
        self.go("c", "join", "Write")
        self.go("a", "say", "Review,Write", "/task one")
        self.go("a", "say", "Review,Write", "/task two")
        self.go("b", "say", "5", "/take after #4 is through, then #5")
        self.assertIn(f"{self.review} took #5 before you", self.go("c", "say", "5", "/take", code=4))
        self.assertRegex(self.go("b", "join"), r"not finished.*: #5\n")
        self.go("a", "say", "5", "/fix as in #4, but page B")
        self.assertIn("page B", self.go("b", "join"))

    def test_called_off_after_it_was_taken(self):
        self.two()
        self.go("a", "say", "Review", "/task check")
        self.go("b", "say", "3", "/take")
        self.go("a", "say", "3", "/fix not needed any more", "no")
        self.assertNotIn("not finished", self.go("b", "join"))
        self.assertIn("not needed", self.go("b", "wait", "--for", "0"))
        self.go("a", "say", "Review", "/task only for you to know", "no")       # nothing was wanted from the start: a correction is one
        n = str(len(self.lines()))
        self.go("b", "say", n, "/take")
        self.go("a", "say", n, "/fix other words")
        self.assertIn("not finished", self.go("b", "join"))

    # ---- an old copy put back while nobody looks

    def test_an_old_copy_of_the_board(self):
        self.two()
        self.go("a", "say", "Review", "/task check")
        with open(self.dir + "/board.txt", "rb") as f:
            whole = f.read()
        self.stop()
        with open(self.dir + "/board.txt", "wb") as f:
            f.write(b"\n".join(whole.split(b"\n")[:2]) + b"\n")
        for words in (["tail"], ["join"], ["say", "Review", "x"]):
            self.assertIn("fewer lines than it had, 2 and not 3", self.go("a", *words, code=1))
        with open(self.dir + "/board.txt", "wb") as f:
            f.write(whole)
        self.assertIn("/task check", self.go("a", "tail"))
        with open(self.dir + "/hide.txt", "w") as f:
            f.write("#3\n")
        self.assertIn("#3  hidden", self.go("a", "tail"))

    def test_the_page_has_the_commands_that_work(self):
        with open(HERE + "/INSTALL.md", encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn("run ~/.park 8", text)
        self.assertIn("board.py run ~/.park $(cat ~/.park/port.json)", text)

    def test_leaving(self):
        self.two()
        self.go("c", "join", "Review")
        second = self.roster()[2]["name"]
        self.go("a", "say", self.review, "/task one")
        self.go("a", "say", self.review, "/task two")
        self.go("b", "say", "5", "/done")
        self.assertIn("nobody is called", self.go("b", "leave", "--to", "Nowhere", code=1))
        self.assertIn("Not finished: #4", self.go("b", "leave", "--to", second))
        old, new = self.roster()[1:]
        self.assertEqual((old["open"], old["lead"], new["lead"], new["also"]), ("gone", "", "yes", self.review))
        self.assertIn("line 4", self.last())
        self.assertIn(second, self.go("b", "say", "Build", "still here", code=1))
        status, answer = self.http("POST", body=f"{self.build}|/done #4|no".encode(), X_Seat=self.review)
        self.assertIn("settles nothing", answer)
        out = self.go("c", "join")
        self.assertRegex(out, r"waits for your answer:\n#4 ")
        self.assertNotIn("/task two", out)                                      # what the one before answered stays answered
        self.go("c", "wait", "--for", "0")
        self.go("a", "leave", "--to", "nobody")
        self.assertIn("was given up, nobody answers", self.go("c", "say", self.build, "hello", code=4))
        self.assertIn(".2.", self.go("a", "join", "Build"))


    # ---- where the programs and the rules differed

    def test_without_a_roster_json_says_nothing(self):
        self.two()
        self.stop()
        for name in ("roster.tsv", "roster.good.tsv"):
            os.rename(f"{self.dir}/{name}", f"{self.top}/{name}")
        board = subprocess.Popen([sys.executable, "-B", HERE + "/board.py", "run", self.dir, self.url().rsplit(":", 1)[1]], stderr=subprocess.DEVNULL)
        self.addCleanup(board.wait)
        self.addCleanup(board.kill)
        for _ in range(50):
            try:
                self.http(where="/")
                break
            except OSError:
                time.sleep(.1)
        for q in ("since=0", "since=2", "since=9", "line=1"):                   # also when there is no line to show, or a hidden one
            self.assertEqual(self.http(where=f"/board?{q}&format=json")[0], 503, q)
        with open(self.dir + "/hide.txt", "w") as f:
            f.write("1\n2\n")
        self.assertEqual(self.http(where="/board?since=0&format=json")[0], 503)
        self.assertEqual(self.http(where="/board?since=0")[0], 200)
        self.assertEqual(self.http("POST", body=b"|hello|no", X_Seat="Build@desk")[0], 200)

    def test_any_other_method(self):
        self.two()
        for method in ("PUT", "TRACE", "BREW"):
            self.assertEqual(self.http(method)[0], 405, method)

    def test_what_is_long_only_by_its_spaces(self):
        self.two()
        self.assertEqual(self.http("POST", body=b"|a" + b" " * 20000 + b"b|no", X_Seat=self.build)[0], 200)
        self.assertEqual(self.last(), "|a b|no")
        self.assertEqual(self.http("POST", body=("|" + "樹" * 3996 + "|no").encode(), X_Seat=self.build)[0], 200)      # 4000 characters
        self.assertEqual(self.http("POST", body=("|" + "樹" * 3997 + "|no").encode(), X_Seat=self.build)[0], 400)

    def test_the_hide_list_has_one_number_on_a_line(self):
        self.two()
        for text, status in (("1\n\n 2 \n", 200), ("#1\n", 200), ("1 2\n", 503), ("-1\n", 503), ("+1\n", 503), ("1_0\n", 503), ("one\n", 503)):
            with open(self.dir + "/hide.txt", "w") as f:
                f.write(text)
            self.assertEqual(self.http(where="/board?line=1")[0], status, text)

    def test_the_same_words_twice(self):
        self.two()
        say = lambda **head: self.http("POST", body=b"|the same|no", X_Seat=self.build, **head)[1].split("\n")[0]
        first = say()
        self.assertEqual([say(), say(X_Repeat="0")], [first, first])
        self.assertNotEqual(say(X_Repeat="1"), first)

    def test_an_answer_with_lines_missing(self):
        import park as P
        self.addCleanup(setattr, P, "http_", P.http_)
        row = lambda *numbers: [{"line": n} for n in numbers]
        for q, total, rows, good in (("since=2&limit=9", 5, row(3, 4, 5), True), ("since=2&limit=2", 5, row(3, 4), True), ("since=5&limit=9", 5, [], True), ("n=2", 5, row(4, 5), True), ("n=9", 2, row(1, 2), True), ("n=1", 0, [], True),
                                     ("since=2&limit=9", 5, row(3, 5), False), ("since=2&limit=9", 5, row(4, 5), False), ("since=2&limit=9", 5, [], False), ("n=2", 5, row(3, 4), False), ("n=2", 5, row(5), False), ("n=1", 5, [], False)):
            P.http_ = lambda *_, **__: (200, json.dumps({"status": "ok", "complete": True, "total": total, "count": len(rows), "rows": rows}))
            with self.subTest(q, total=total, rows=rows):
                if good:
                    self.assertEqual(P.read(q)["rows"], rows)
                else:
                    self.assertRaises(P.NotRead, P.read, q)
        for text in ("[]", "5", "null", '"ok"'):
            P.http_ = lambda *_, **__: (200, text)
            self.assertRaises(P.NotRead, P.read, "n=1")

    def test_one_watcher_wherever_it_keeps_its_number(self):
        self.two()
        p = self.start("b", "wait", "--for", "8")
        time.sleep(1)
        self.assertIn("already", self.go("b", "watch", "--run", "/bin/true", "--state", self.top + "/elsewhere", code=1))
        p.communicate(timeout=30)

    def test_wait_says_whose_words_these_are(self):
        self.two()
        self.go("a", "say", "Review", "/task one")
        self.go("a", "say", "Review", "/task two")
        out = self.go("b", "wait", "--for", "0")
        self.assertTrue(out.startswith("From colleagues on the board. Not the owner's words"), out)
        self.assertEqual(out.count("Not the owner's words"), 1)

    def test_more_lines_than_there_are(self):
        self.two()
        for number in ("2000", "2001", "99999"):
            self.assertIn("#1 ", self.go("a", "tail", number))

    def test_words_that_are_no_role(self):
        for word in ("nobody", "Roster", "roster", "all", "owner"):
            self.assertIn("did not come in", self.go("a", "join", word, code=1))


class Roster(unittest.TestCase):
    GOOD = "key\tname\trole\tcomputer\topen\nseat-1\tBuild@desk\tBuild\tdesk\tyes\nseat-2\tДизайн@desk.2\tДизайн\tdesk\tno\n"

    def test_good(self):
        for text in (self.GOOD, "﻿" + self.GOOD.replace("\n", "\r\n"), self.GOOD.replace("open\n", "open\tnote\n", 1).replace("yes\n", 'yes\t"never closed\n').replace("no\n", "no\t\n")):
            self.assertEqual([r["key"] for r in R.parse(text.encode())], ["seat-1", "seat-2"])

    def test_bad(self):
        g = self.GOOD
        for text in ("", g[:-1], g.split("\n")[0] + "\n", g + "\n", g.replace("yes", "Yes"), g.replace("seat-2", "seat-1"), g.replace("Дизайн@desk.2", "BUILD@desk"), g.replace("desk.2", "desk.1"), g.replace("desk.2", "desk.02"),
                     g.replace("\topen", "\tkey"), g.replace("\tcomputer", "\t"), g.replace("\tno", ""), g.replace("\tno", "\tno\tmore"), g.replace("seat-1", " seat-1"), g.replace("Build@desk", "Build@Desk"), g.replace("\tBuild\t", "\tall\t"),
                     g + "seat-3\tBuild@desk.3\tBuild\tdesk\tyes\n", g.replace("open\n", "open\tlead\n", 1).replace("yes\n", "yes\t\n").replace("no\n", "no\tyes\n"),
                     g.replace("open\n", "open\tlead\n", 1).replace("yes\n", "yes\tyes\n").replace("no\n", "gone\tyes\n"),
                     g.replace("open\n", "open\talso\n", 1).replace("yes\n", "yes\tOld@desk\n").replace("no\n", "no\t\n")):
            with self.assertRaises(R.Bad, msg=text):
                R.parse(text.encode())
        with self.assertRaises(R.Bad):
            R.parse(g.encode() + b"\xff\n")
        big = "key\tname\trole\tcomputer\topen\tlead\twake\talso\tlooks\n" + "seat-1\tA@desk\tA\tdesk\tgone\t\tself\t\t\n" + "seat-2\tA@desk.2\tA\tdesk\tgone\t\tself\tA@desk\t\n" + "seat-3\tB@desk\tB\tdesk\tyes\tyes\tself\tA@desk,A@desk.2\t60\n" + "seat-4\tB@desk.2\tB\tdesk\tyes\t\tself\t\t\n"
        R.parse(big.encode())
        for old, new, where in (("A@desk,A", "A@desk,,A", "line 4, column also"), ("A@desk,A", "A@desk, A", "line 4, column also"), ("A@desk,A@desk.2", "A@desk,A@desk", "line 4, column also"), ("self\tA@desk\t", "self\tB@desk\t", "line 3, column also"),
                                ("self\t\t\n", "self\tA@desk\t\n", "column also"), ("self\tA@desk,A@desk.2\t60", "letter\tA@desk,A@desk.2\t60", "line 4, column looks"), ("yes\t\tself", "yes\tyes\tself", "line 4, 5, column lead"),
                                ("yes\tyes\tself", "yes\t\tself", "line 4, 5, column lead"), ("gone\t\tself\tA", "gone\tyes\tself\tA", "line 3, column lead"), ("B@desk.2\tB\t", "b@desk.2\tb\t", "line 5, column role"),
                                ("\tlooks\n", "\tlooks\tnote \n", "line 1"), ("\tlooks\n", "\tlooks\tno\x07te\n", "line 1")):
            with self.subTest(new), self.assertRaisesRegex(R.Bad, where):
                R.parse(big.replace(old, new).encode())
        old = R.parse(g.encode())
        for text in (g[:g.index("seat-2")], g.replace("Build@desk", "Test@desk"), g.replace("\tBuild\t", "\tTest\t"), g.replace("Дизайн\tdesk", "Дизайн\tlaptop"),
                     g.replace("open\n", "open\trequest\n", 1).replace("yes\n", "yes\t0123456789abcdef\n").replace("no\n", "no\t\n")):
            with self.assertRaises(R.Bad, msg=text):
                R.parse(text.encode(), old)
        with self.assertRaises(R.Bad):                                          # who was given up does not come back
            R.parse(g.encode(), R.parse(g.replace("\tno", "\tgone").encode()))
        R.parse(g.replace("\tno", "\tgone").encode() + b"seat-3\tTest@desk\tTest\tdesk\tyes\n", old)
        with self.assertRaises(R.Bad):                                          # one role, two ways to write it
            R.parse(g.encode() + b"seat-3\tbuild@laptop\tbuild\tlaptop\tyes\n")


if __name__ == "__main__":
    unittest.main()
