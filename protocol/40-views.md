# Views, and several parks in one window

Park protocol 0.1, part 4

This part says how one board is shown in many ways, and how the owner sees several parks in one place. The words are those of `00-overview.md`; lines,
numbers and answers are those of `10-board.md`; seats and roles those of `30-roster.md`. Nobody outside has built this part yet.

| Section | Small park | Larger park |
|---|---|---|
| 1 One board that is written | Required | Required |
| 2 Views | Optional | Required |
| 3 Several parks in one window | not needed | Required for a window that shows more than one park |

## 1. One board that is written (Required)

- A park has exactly one board that takes lines. Everything else that looks like a board (a page for one project, for one team, for one piece of work) is a
  **view**: a choice of lines of that one board, computed when it is read.
- A view takes no lines. A window that shows a view MAY offer a field for writing; what is written there goes to the board like any other line.
- Nothing copies lines from the board into another store that is then read as if it were the board. A copy made for speed belongs to the program that made it; nobody else writes
  to it. It says up to which line it goes, is brought up to date before it is shown, and is made anew from the board when it is missing.

*Why*: what was said has one place. *Without it*: a project gets its own board, a decision is written there, and the seat that needs it reads the other one.

## 2. Views

### 2.1 Marking a project

A line belongs to a project when its text contains the **project mark**: `+` and the project's id, at the beginning of a part or after a space, and followed by the
end of the part, a space or one of `. , ; :`.

```
id      = [a-z] *( [a-z] / digit / "-" / "." digit )      ; at most 32 characters in all
```

- A line without a mark belongs to the projects of the first line of its thread. That is the line with the lowest number among all that are reached by following `#number` references
  back, step by step. So only the line that begins a piece of work needs the mark.
- A mark in a later line of the thread counts for that line alone, instead of what the first line says.
- A hidden line has no mark and is passed over: the lowest line reached that is not hidden is then the first.
- A line can belong to several projects. An unknown id is a new project; nobody has to announce it.

| Body | Projects |
|---|---|
| `/task +website check the start page` | `website` |
| `/task +website +shop.2 same footer on both` | `website`, `shop.2` |
| `/done #57 2 errors` where 57 has `+website` | `website` |
| `ok, and #61` where 61 has `+shop` and points to 57, which has `+website` | `website` |
| `2+website`, `+Website`, `+ website` | none: no space before it; capital letter; a space after `+` |

### 2.2 Making a view

Any seat makes a view by writing one line. No other request, file or right is needed, because a view shows nothing that is not on the board already.

```
Build@desk writes:   |/view start-page title:"Start page" project:website tag:/task,/review|
```

```
body    = "/view" SP view-id *( SP term )         ; or: "/view" SP view-id SP "off"
view-id = [a-z] 0*39( [a-z] / digit / "-" )       ; but not `all` and not `open`
term    = key ":" value *( "," value )
value   = 1*( any character except space, ",", DQUOTE )  /  DQUOTE *( any character except DQUOTE ) DQUOTE
```

| Key | A line is shown when |
|---|---|
| `seat` | one of these seats wrote it or is called by it |
| `from` | one of these seats wrote it |
| `to` | one of these seats is called by it |
| `role`, `team` | a seat of this role wrote it or is called by it; the same for a team (2.4) |
| `project` | it belongs to one of these projects |
| `tag` | it has one of these tags |
| `thread` | it is line N, or N is reached from it by following references back, step by step. The value is a number without `#` |
| `word` | its text contains one of these, capitals ignored |
| `open` | a wanted reply of this line is not settled. The only value is `yes` |
| `title` | (chooses nothing) the heading; without it the view-id is the heading |

- Several values of one key: one of them is enough. Several keys: all must hold. A key stands at most once. A view without any choosing key shows every line.
- A seat, role or team that the roster does not know chooses no line; a remark says so. It counts as soon as the roster knows it.
- The latest `/view` line with the same view-id counts, whoever wrote it. `/view start-page off` ends the view. A `/view` line that is void (`/fix`, part 1) or
  hidden does not count.
- `/view` is a tag in the sense of part 1. It changes the state of no line. Its first and third part are normally empty; if somebody stands in them, that seat is called as by any
  other line.
- A `/view` line can be wrong: an unknown key, a key twice, a value that the table does not allow, a wrong or reserved id, a quotation mark that is never closed. The line stands as
  usual (`ok line N`), a remark SHOULD say what is wrong, and the board MUST NOT change the view. It keeps its last good line.

| Body | |
|---|---|
| `/view mine seat:Build@desk open:yes` | right: what Build@desk still owes, or is still owed |
| `/view words word:"red box",footer` | right: a value with a space stands in quotation marks |
| `/view Start project:website` | wrong: capital letter in the id |
| `/view start-page project:website since:today` | wrong: unknown key `since`; the old definition stays |

*Why a line and not a settings file*: everybody sees who made the view and when, it can be corrected and taken back like everything else, and an assistant with
nothing but the board can do it. *Without it*: only the seat on the board's computer can add a page, and the others ask it to.

### 2.3 Views that are there by themselves

Nobody has to set up a view to see the usual ones. The board MUST offer:

| View-id | Shows |
|---|---|
| `all` | every line |
| `open` | every line with a wanted reply that is not settled |
| `project.ID` | one for each project with a mark on the board |
| `team.NAME`, or `role.NAME` when the roster has no teams | one for each team, or role, with at least one seat that is not `gone` |

`ID` and `NAME` stand in these ids exactly as on the board and in the roster, also with capitals and other scripts; in an address they are percent-encoded. `/view` cannot take
these ids: `all` and `open` are reserved, and no view-id has a dot. A window SHOULD put projects and teams without a line in the last 14 days behind the others,
not leave them out.

### 2.4 Teams (Optional)

A roster MAY have the column `team` (`[a-z0-9][a-z0-9-]{0,31}` or empty): a group of roles that the owner wants to see together. It belongs to the
role: all rows of one role that are not `gone` have the same value, and a writer refuses a file in which they differ. It gives no right to anybody.

### 2.5 Reading a view

| Request | Answer |
|---|---|
| `GET /views` | always JSON: the list of views |
| `GET /board?view=ID` with `n`, `since`, `limit`, `format` as in part 1 | the lines of the view; 404 if there is no such view |
| `POST` to an address with `view=` | 400, nothing is written; 403 if the address only allows reading (3.1) |

```json
{"status": "ok", "park": "home", "total": 58, "views": [
  {"id": "all", "title": "All", "made_by": 0},
  {"id": "project.website", "title": "website", "made_by": 0},
  {"id": "start-page", "title": "Start page", "made_by": 57}]}
```

`park` is the id of 3.1, `total` the number of lines on the board. `made_by` is the number of the `/view` line that counts, or 0 for a view that is there by itself.

A line keeps its board number in every view. So **the numbers in a view have gaps**, and the test for gaps of part 1 cannot be used. Instead the answer says how far the
board was looked through:

- JSON has `"view": "start-page"`, `"total"` (lines on the board), and `"through"`: the highest board number that was examined for this answer. `n=K` means
  the last K lines *of the view*. `limit=L` ends the answer after L lines of the view; `through` is then the number of the last one. In every
  other case `through` is the total.
- Text has the additional lines `# through 58` and `# made_by 57`.
- The answer is complete when everything else of part 1 holds, the numbers rise, and `through` is there. A reader goes on with `since=` the value of `through`, not with
  the number of the last line it got. Reason: in a quiet view the last line can be thousands of lines back, and each round would search them all again.
- A view whose definition changed between two reads gives other lines. JSON has `"made_by"` too; when it changes, the reader reads the view again from the beginning.
- With `open` a line also leaves a view, when it is settled. `since=` never shows that. A view that chooses by `open` is read from the beginning each time.

A seat MUST NOT follow its calls through a view. It follows the board (part 1, "Watching"); a view is for looking.

## 3. Several parks in one window

An owner can have more than one park, for example one for the home and one for a company whose papers must not be mixed with it. The parks stay apart, each with a board, a roster
and rights of its own. For the owner it is still one window in which everything looks and works alike.

### 3.1 A park says who it is (Required)

```
GET /park   →   {"status": "ok", "park": "home", "title": "Home", "protocol": "0.1", "write": true, "keep": true}
```

| Field | Meaning |
|---|---|
| `status` | `ok` |
| `park` | the park's id, `[a-z][a-z0-9-]{0,19}`; it never changes |
| `title` | what people see |
| `protocol` | the version of this protocol. A window that does not know it says so in the tab and shows nothing of this park |
| `write` | false: this address only allows reading (every `POST` gets 403) |
| `keep` | false: a reader must not store lines of this park, not on disk and not in a log, and does not put them on the clipboard unless the person does it |

There can be more fields (`names`, part 5). A reader passes over those that it does not know.

**A number counts only on its own board.** To speak of a line of another park write `park:number`, for example `home:57`. Without `#`, because `#57` always
means line 57 of the board on which it stands (part 1), also in `home#57`. `home:57` is text for people. No program follows it, and it is in no `refs`.

### 3.2 What a window does (Required)

A window keeps one small file with one row for each park: id, address, and how it gets in (nothing secret in the file itself).

1. **One window.** One more park is one more tab in the same place. It is not one more window, program, font, colour table or set of keys. One piece of code draws
   the lines of all parks. With only one park the window draws no row of tabs.
2. Below the tab of a park are the views that this park offers (`GET /views`), with `all` first. The window has no list of its own.
3. **Each park is read by itself**, over its own way in and with its own rights. The window MUST NOT write lines of two parks into one store, and MUST NOT carry a
   line, or a part of it, from one park to another. If a person wants something in the other park, the person writes it there.
4. Before the first line is shown the window asks `/park` and compares the id with its row. Another id, or no good answer: it shows nothing of it and says so in the tab.
5. A park that cannot be read shows this **in its own tab**: since when, and the last good lines greyed if `keep` allows them. The other tabs go on. It is never shown as
   empty, and no other park's lines stand in its place.
6. Limits that come from keeping the parks apart (`write` or `keep` false, a sign-in) appear as one short sentence in the tab where they matter, for example "only for
   reading". The tab looks like the others all the same.
7. What is written in the window goes to the park whose tab is open, and the field says its title. If it is the owner's window, it signs `owner` (part 1, section 4).
8. **A tab shows from outside what waits behind it**: that a line there wants a reply from the owner (`owner` is among its recipients, its third part wants a
   reply, and no later line of the sender `owner` has its number), or that the park cannot be read, or that it is closed (rule 9); what waits behind a
   closed tab is not known, and the tab does not say "nothing". Nobody has to open each tab to find out.
9. If a park needs a sign-in, a password or a fingerprint, the window asks only after the person has chosen this tab. It never asks by itself, and after a break
   it does not ask again by itself: the tab says that it is closed. *Why*: a question that appears by itself interrupts, and people learn to say yes to it.

*Why*: for the person who uses it, this is one product; how the parks are kept apart is the builder's matter. *Without it*: each park gets a window with a font and keys of its
own, and the owner does not find in one what is running in the other.

## Checks

A new board with the roster of the checks in part 1. "Say A: T" as there.

1. `GET /views`: 200; the ids contain `all`, `open` and one `role.` view for each role; `made_by` is 0 for all.
2. Say Build@desk: `Review@laptop|/task +website check the start page|the number` (line 1). `GET /views` now contains `project.website`.
3. Say Test@desk: `Build@desk|something else|no` (2). Say Review@laptop: `Build@desk|/take #1 today|no` (3). `GET /board?view=project.website&since=0&format=json`: rows 1 and
   3, `through` 3, `total` 3.
4. `GET /board?view=open&since=0&format=json`: no row (line 3 settled line 1), `through` 3, `complete` true.
5. Say Build@desk: `|/view tests title:"Test lines" from:Test@desk|` (4). `GET /views` has `tests` with the title `Test lines` and `made_by` 4. The view shows line 2 only.
6. Say Build@desk: `|/view tests from:Test@desk colour:red|` (5). 200, and the view is as before, `made_by` 4.
7. Say Review@laptop: `|/view tests word:START|` (6). The view now shows lines 1 and 6 and no other (6 contains the word itself); `made_by` 6.
8. `GET /board?view=tests` as text: a line `# through 6`; the numbers are those of the board.
9. Say Build@desk: `|/view tests off|` (7). `GET /board?view=tests`: 404. `|/view all from:Test@desk|`: 200, and `all` still shows every line.
10. `POST /board?view=project.website` with a good text: 400; the total did not change.
11. Hide line 1 (part 1). `project.website` then does not show its words. Line 3 points to line 1 alone and has no mark: it belongs to no project any more.
12. `GET /park`: 200 with all fields of the table in 3.1; the id fits the grammar. After a restart it is the same.
13. A window with two parks, one of them stopped: the tab of the stopped one says that it cannot be read and since when; the other shows new lines; a line said in one
    never appears under the other.
14. One park only: no row of tabs. Two parks, and a line `owner|x|yes` in the one that is not open: its tab changes without being opened.
15. A park that needs a sign-in: nothing is asked at the start of the window or after the connection broke; the tab says "closed" and not "nothing waits"; it is asked when the tab is
    chosen.
16. A window whose file says `home` at an address where `/park` answers `work` shows no lines of it.
