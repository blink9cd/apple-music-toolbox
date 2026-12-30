# play_count_baseline.py

Write Music.app's lifetime play count for every track in its library as one JSON file, a
listensmith baseline that validates against the contract's `baseline.schema.json`.
listensmith, the listen store this tool pairs with, is not yet published. The contract
it writes to ships here, as the copy under `play_count_baseline/contract/` (its schemas
included), so any store that implements that contract can load the file.
**Read-only**: it never writes to Music.app, never launches it, and never reads the
library's files. macOS only.

## Why it exists

The scrobbler records listens from the moment it is installed; what Music.app counted before
that is lost unless it is captured once. This tool captures it, as a snapshot listensmith
loads, so a later snapshot can tell "first played since" from "not in the library then". It
knows nothing about the store beyond the schema, and the store knows nothing about Apple.

## Its shape

- **One tool of its own**, in Python, reaching Music.app only through tag_refresh's
  `music_calls` seam.
- **What it reads:** every track, and every field AppleScript gives for it; a track never
  played is written with a play count of 0, and the tracks are sorted by persistent ID.
- **Where it writes or submits:** `--output FILE` writes atomically at mode 0600 (refused
  inside a git working tree or when the file exists already), or `--submit` POSTs changed
  snapshots to `listensmith store` over loopback HTTP (`127.0.0.1`) with an offline
  `pending/` spool.
- **Daily schedule:** `--mode install` installs a LaunchAgent via `Apple Music Toolbox
  Runner.app`, and `--mode status` reports schedule, snapshot freshness, backlog, and
  runner health.
- **The check:** every baseline is checked with `jsonschema` against the contract copy,
  which the toolbox's `contract` extra provides.

## Prerequisites

- **macOS**, where Music.app and `osascript` exist. Anywhere else a run exits `2` with one
  line before it reads anything.
- **Music.app already running.** The tool asks `application "Music" is running`, which
  answers without launching it, before it says anything else to Music; when Music is not
  running it exits `2`.
- **The automation permission** for the terminal that runs it, to control Music (System
  Settings > Privacy & Security > Automation). The first run asks for it.
- **The toolbox's `contract` extra** (`pip install ".[contract]"` from the project root),
  which holds `jsonschema`. Every baseline is checked with it before it is written and again
  after, so without it the run exits `2`, naming the extra, before Music is asked anything.

## Usage

```text
play_count_baseline.py [--mode export] (--output FILE | --submit) [--if-running]
play_count_baseline.py --mode install [--hour H] [--minute M] [--max-age-days D]
play_count_baseline.py --mode uninstall [--remove-config]
play_count_baseline.py --mode status [--format text|json]
```

| Option | Default | Description |
| --- | --- | --- |
| `--mode` | `export` | Operation mode: `export`, `install`, `uninstall`, or `status`. |
| `--output FILE` | none | Baseline file to write (mode `0600`; `export` mode, mutually exclusive with `--submit`). Refused, exit `2`, when it exists already (a dangling link included), its folder does not exist, or it lies inside a git tree. |
| `--submit` | off | Validate and POST changed snapshots (`tracks` SHA-256) to `http://127.0.0.1:<port>/1/submit-baseline` using `~/.config/listensmith/token` (`store_port` from `~/.config/listensmith/scrobbler.json`, default `47831`). Unchanged snapshots skip upload; unreachable/`5xx` responses spool offline. |
| `--if-running` | off | In `export` mode, exit `0` cleanly when Music.app is not running. |
| `--hour H` | `7` | Local hour (`0`–`23`) for `install` mode's daily LaunchAgent. |
| `--minute M` | `15` | Local minute (`0`–`59`) for `install` mode's daily LaunchAgent. |
| `--max-age-days D` | `7` | Maximum days since last successful submission before `status` flags attention. |
| `--remove-config` | off | In `uninstall` mode, also remove the saved `config.json`. |
| `--format` | `text` | Status output format (`text` or `json`) in `status` mode. |

Loading a file manually: `listensmith store import --path FILE`.

### Daily LaunchAgent, offline spool, and runner activation

- **Agent & state:** `--mode install` saves `config.json` (mode `0600`) and installs
  `local.music-play-count-baseline.daily` running `--mode export --submit --if-running`
  daily through `Apple Music Toolbox Runner.app`. State lives under
  `~/Library/Application Support/apple_music_toolbox/play_count_baseline/`: `config.json`,
  `state.json` (`last_hash`, `last_success_at`), and `pending/` (`0700` folder, `0600`
  validated `.json` files).
- **Offline `pending/` spool:** when the store is unreachable or returns `5xx`, `--submit`
  spools the validated baseline under `pending/`. Each subsequent `--submit` drains
  `pending/` oldest-first before sending a new snapshot, removing each file only on HTTP
  `200` or `201`; `4xx` stops and exits `1` without deleting the spooled file.
- **Runner allowlist activation:** add `"play_count_baseline/play_count_baseline.py"` to
  the `"scripts"` array in `runner/allowlist.json` (if not already present), then run
  `runner/runner.py install` before `play_count_baseline.py --mode install` so the signed
  runner bundle includes it.
- **Status (`--mode status`):** inspects `config.json`, `state.json` freshness, `pending/`
  backlog, and `runner.py locate`. Exits `0` when healthy, `1` when attention is needed
  (stale snapshot, pending backlog, never submitted, or runner mismatch), `2` when not
  installed or config/pending is unreadable, and `75` if only runner lookup timed out.

## What a run does

1. Refuses a non-macOS platform, then the target as above, then a missing `contract` extra.
2. Asks whether Music.app is running.
3. Notes the capture time, counts the library's tracks, lists them 1000 at a time (a
   progress line `tracks <first>-<last> of <total>` on stderr for each batch), then counts
   again. A count that changed, a batch that answered a different number of rows than it was
   asked for, or any row that could not be read is refused with exit `1`: a partial baseline
   is never written, since a track missing from it would later read as its first play.
   A row is twelve tab-separated fields ended by a linefeed. In its five text fields and
   its path, the script writes each U+001F, tab, linefeed and carriage return as a
   percent sign and that character's two hex digits (`%1F`, `%09`, `%0A`, `%0D`), and
   each percent sign as `%25`, and the parser undoes it, so a title or path holding one
   of them neither splits its row nor refuses the run, and reads back exactly.
   AppleScript's text search works on whole characters, so a control character
   followed by a combining mark is one character it does not match; the script
   therefore also checks the text's code points and escapes such a control from them.
   A percent sign fused with a following mark is left as it is, and the parser keeps
   a sign that begins no escape, so that text reads back too. The handler is shared
   with the other listing scripts (`../tag_refresh/src/script_text.py`), and a suite
   there runs it through `osascript`, with no Music.app, on each of these cases.
4. Maps the rows, one field at a time (`track_entry` in `src/baseline_map.py`), tracks
   sorted by persistent ID. A library
   where no track can be written (empty, or every track lacking a name or an artist) is
   refused, because the contract needs at least one track. The document is checked against
   the contract copy; a document with findings is refused and the first ten are printed,
   each as a path into the document and the rule it breaks, never the value.
5. Checks the target again, so a file made while Music.app was read is not replaced, then
   writes the document atomically, at mode 0600, as sorted, indented UTF-8 JSON: to a
   temporary file beside the target, hard-linked to it (`report_file.write_new`), so a
   reader never sees half a file and a file another process made after that check is
   refused, exit `2`, and left as it was. A folder on a file system without hard links
   cannot be written, exit `2`. Once the link is made the file is written: a temporary
   file that then cannot be removed is named in one line on stderr, and the run goes on.
   It then reads the file back and checks it again; a file that cannot be read back, or
   does not parse or validate, is reported unconfirmed, exit `1`.
6. Prints the summary and exits `0`.

A Music.app call that fails or times out, at any step, exits `2` with one line naming the
step (`the probe`, `the count`, `the list of tracks <first>-<last>`, or `the recount`),
whether it failed or timed out, and the AppleScript error number when there is one, such as
`Music.app failed at the count (error -1728)`. osascript's own message is never printed:
an AppleScript runtime error quotes the value it failed on, which can be a title or a path.

## The summary

On stderr, aggregates only, so it can be pasted into a bug report or a note without
carrying any library value:

```text
tracks read: <n>
tracks written: <n>
excluded, no name: <n>
excluded, no artist: <n>
missing <key>: <n>
```

with one `missing` line for each optional key a track may lack, in the order of
`baseline_map.OPTIONAL_KEYS` (`src/baseline_map.py`). No library value (a title, artist,
album, genre, or file path) is ever printed, and a refusal names only the `--output` path
given.

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Baseline written/submitted, skipped cleanly under `--if-running`, installed, uninstalled, or status healthy. |
| `1` | Refused or needs attention: library changed, batch/row unreadable, schema or read-back failure, store `4xx` rejection, stale submission, pending backlog, or runner mismatch. |
| `2` | Could not start or run: non-macOS, invalid options, `--output` refused, `contract` extra missing, Music.app not running, AppleScript error, missing config, or write/launchd error. |
| `75` | `--mode status` only: runner lookup timed out and nothing else is wrong. |
| `130` | Interrupted (Ctrl-C). Before the file is written, nothing is, and the line says `nothing written`; once it is, as the write finishes or during its read-back, the line says `--output was written but not confirmed`, and the file is left unconfirmed. |

## Tests

`test_play_count_baseline.py` runs every suite in `tests/`. All but one fake Music.app at
the `music_calls` runner seam with invented tracks (`tests/baseline_fixtures.py`) and write
only into a temporary folder outside any checkout, so none of them can reach Music.app or
the real library.

One suite does reach Music.app, and only when asked: `tests/test_baseline_live.py` runs the
whole tool with the real runner, after an `is running` probe that never launches Music, and
every call it makes only reads. It writes into a fresh temporary folder outside every
checkout and asserts validity alone: the run exits `0` and the file validates against the
contract copy. No title, artist, album, path, or count from the library is asserted,
printed, or kept. It skips unless `PLAY_COUNT_BASELINE_LIVE` is `1`, under
`APPLE_MUSIC_TOOLBOX_OFFLINE`, off macOS, and when Music.app is not running:

```bash
PLAY_COUNT_BASELINE_LIVE=1 python play_count_baseline/test_play_count_baseline.py
```

## The hand check

`samples/README.md` runs the tool against a fake `osascript` answering from four invented
tracks, so it never reaches the real Music.app and writes the same baseline everywhere but
for `captured_at`.
