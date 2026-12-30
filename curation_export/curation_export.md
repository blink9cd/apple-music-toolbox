# curation_export.py

Export Music.app track curation (user star ratings, favorites, dislikes, and album-level
curation) and non-special user playlists (standard, folder, and smart playlists) into a
self-contained JSON snapshot. Read-only: it never launches Music.app, never modifies
library state, and never reads audio files. macOS only.

## Why it exists

Audio tags, cover art, and lyrics live inside the media files, and `play_count_baseline`
captures lifetime play counts. Ratings, favorites, dislikes, and playlist hierarchies exist
only in Music.app's database. `curation_export` captures that curation into dated JSON
snapshots on a daily schedule so a damaged or rebuilt library does not lose years of
organization.

## Modes and options

```text
curation_export.py --mode {export,install,uninstall,status} [options]
```

| Option | Default | Description |
| --- | --- | --- |
| `--mode` | `export` | Operation to run: `export`, `install`, `uninstall`, or `status`. |
| `--output FILE` | none | Write one snapshot to `FILE` (`export` mode, no-clobber; mutually exclusive with `--output-dir`). Refused if it exists, is a symlink, lacks a parent directory, or lies inside a git working tree. |
| `--format` | `text` | Output format for `status` mode: `text` (one line) or `json` (every problem, below). |
| `--output-dir DIR` | none | Directory for dated `music-curation-YYYY-MM-DD.json` snapshots (`export` and `install` modes; refused inside a git working tree). |
| `--use-config` | `false` | In `export` mode, read `--output-dir` and `--keep` from `config.json` (mutually exclusive with `--output` and `--output-dir`). |
| `--if-running` | `false` | In `export` mode, print a one-line notice and exit `0` if Music.app is not running. |
| `--keep N` | `30` | Newest dated snapshots retained in `--output-dir` (`0` disables pruning). |
| `--hour H` | `7` | Local hour (`0`-`23`) for the daily LaunchAgent (`install` mode). |
| `--minute M` | `0` | Local minute (`0`-`59`) for the daily LaunchAgent (`install` mode). |
| `--max-age-days D` | `7` | Maximum snapshot age in days before `status` reports attention (`install` mode). |
| `--remove-config` | `false` | In `uninstall` mode, also delete the saved schedule config file. |

## Prerequisites and scheduled activation

- **macOS** with Python 3.12 or later (zero third-party runtime dependencies).
- **Music.app already running** for `--mode export`. The tool checks `application "Music" is running` first and never launches it.
- **Automation permission** for your terminal (manual runs) or `Apple Music Toolbox Runner.app` (scheduled runs) under System Settings > Privacy & Security > Automation.
- **Activating the daily LaunchAgent (`local.music-curation-export.daily`):**
  1. Add `"curation_export/curation_export.py"` to the `"scripts"` array in `runner/allowlist.json` (if not already present), then re-seal the signed runner so its allowlist includes `curation_export.py`:

     ```bash
     python runner/runner.py install
     ```

  2. Install the daily schedule pointing at a backup folder outside any git repository:

     ```bash
     python curation_export/curation_export.py \
       --mode install --output-dir "$HOME/Backups/music-curation"
     ```

  3. Check health:

     ```bash
     python curation_export/curation_export.py --mode status
     ```

  Configuration is stored as `config.json` inside the per-user Application Support folder for `apple_music_toolbox` (`curation_export` subdirectory, mode 0600 inside a 0700 directory).

## JSON output schema (v1)

UTF-8 JSON with sorted keys, 2-space indentation, and a trailing newline:

- `schema_version`: integer `1`.
- `exported_at`: UTC ISO-8601 timestamp (`YYYY-MM-DDTHH:MM:SSZ`).
- `summary`: aggregate counts (`library_tracks_scanned`, `tracks_exported`, `tracks_rated`, `tracks_favorited`, `tracks_disliked`, `playlists_exported`, `folders_exported`, `smart_playlists_exported`).
- `tracks`: sorted by `persistent_id`, containing every track in `library playlist 1` with user curation (`rating`, `favorited`, `disliked`, `album_rating`, `album_favorited`, or `album_disliked`) or referenced by any exported non-folder playlist. Computed ratings are excluded (`rating` and `album_rating` are `1..100` only when their rating kind is `user`, else `null`).
- `playlists`: sorted by `persistent_id`, containing every `user playlist` whose `special kind is none`. Each record carries `persistent_id`, `name`, `kind` (`"standard"`, `"folder"`, or `"smart"`), `parent_persistent_id`, `description`, `favorited`, `disliked`, `rules_exported`, and `track_persistent_ids` (in exact playlist order; `[]` for folders).

## Smart playlist limitation

Music.app's scripting dictionary (`com.apple.Music.sdef`) exposes whether a playlist is
`smart` and its evaluated track list in order, not its rule predicates. Smart playlists are
therefore exported with `kind: "smart"`, `rules_exported: false`, and their current
`track_persistent_ids`.

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Exported and confirmed, skipped cleanly under `--if-running`, installed, uninstalled, or `status` healthy. |
| `1` | Refused or needs attention: library count changed mid-run, short batch, unparsed row, failed read-back validation, missing or stale snapshot in `status`, or runner allowlist mismatch in `status`. |
| `2` | Cannot start or run: non-macOS, invalid arguments, target inside a git tree, Music.app not running without `--if-running`, AppleScript failure or timeout, missing or unreadable config, or write/launchd error. |
| `75` | `status` only: asking the runner app (`runner.py locate`) ran out of time, and nothing else is wrong. |
| `130` | Interrupted (Ctrl-C). |

`status` makes every check whatever the others find. Its line is the first problem that
decides the exit code, `2` before `1`; `--format json` prints them all as one JSON object,
using `status_report`'s shared status JSON schema. Each non-timeout entry in `reasons` (without
`timed_out: true`) has a `cause`, a topic (`config`, `folder`, `runner`, or `snapshot`) and what
names the fault, which stays the same while the fault lasts: an old snapshot is named by its
date, not its age. `unchecked` lists the topics nothing was learned about, as `runner` when its
lookup ran late. The Apple Music Toolbox tray keeps an acknowledged problem quiet by both. It
sends no one to a terminal, so a runner to reinstall is worded in the JSON as reinstalling the
Runner from the Toolbox app.

Error messages from Music.app calls include only the stage, failure kind, and numeric
AppleScript error code (when present); raw `osascript` stderr is never printed so track
titles and paths cannot leak into logs.

## Tests and hand verification

Run the full suite (all unit, property, sample, and CLI tests use fakes and never contact
Music.app or `launchctl`):

```bash
python curation_export/test_curation_export.py -v
```

For an opt-in live read-only check against a running Music.app (writes only to a temporary
directory outside git and prints no library data):

```bash
CURATION_EXPORT_LIVE=1 python curation_export/test_curation_export.py -v
```

See `samples/README.md` for a runnable hand-verification example using `samples/fake_bin/osascript`.
