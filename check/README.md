# Examination of a board

Whoever builds a board from the rules can run these programs; it counts for more when somebody else does, best an assistant that did not build it.

1. Start the built board new and empty, on 127.0.0.1, with `roster.tsv` from this folder as its roster (format of part 3). With the board of this package, for example, and any
   free port: `python3 ../small/board.py new /tmp/exam && cp roster.tsv /tmp/exam/ && python3 ../small/board.py run /tmp/exam 8799`.
   Then `python3 check_board.py http://127.0.0.1:PORT`: 30 checks over HTTP, about 10 seconds: numbers 1 to 25, 31, 32 and 36 at the end of `10-board.md`, and two more. `--roster` also asks `GET /roster` (part 3), `--views` also part 4; not wanted for a smallest board.
2. `python3 check_files.py --start 'COMMAND {port} {dir}'`: 18 checks with the board's own files (numbers 26 to 29, 33 to 35 and 37), about 30 seconds. It starts and kills the board itself: hiding, a kill while 20 write, a cut and a shorter
   file, a slow disk, a full disk, no roster. `--new 'COMMAND {dir}'` when a new board needs its own command.
3. `python3 check_watch.py http://127.0.0.1:PORT --roster roster.tsv --watch 'COMMAND with {url} {name} {roster} {state} {handler}'`: 31 checks of the watcher (number 30, taken apart), about two minutes. {state} is a file that is not there at first;
   if your watcher wants a folder, put a small script between them. It kills the watcher in the middle, lets each of its first reads fail once, gives it 1200 lines at a time. The board must run with this roster, and must be a new one: what the first examination leaves unanswered on it would call the watcher.

Exit 0: all passed. 1: something failed. 2: could not be done. Both use only Python's own library.
