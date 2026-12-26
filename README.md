# apple-music-toolbox

Tools that work against Apple Music on macOS, through Music.app's own scripting
dictionary: what was added most recently, how many of an album's tracks are favorited,
making Music.app reread the tags another tool changed, and finding where a library folder and
Music.app disagree. One more, `phone_audit`, reads a Finder-synced iPhone over USB instead,
with Homebrew's libimobiledevice, to find tracks the phone lists with no file behind them.
Those are Python, with no server and no build step: each is run by hand. Three more are
signed Swift apps, each with a Python command line that builds, signs, and installs it:
`scrobbler`, a background app that records what Music.app plays for a listensmith store on
the same Mac, `runner`, a small app that launchd starts in front of a Python tool you
schedule, so that macOS lists the tool's permission to control Music under one stable
name instead of under the Python interpreter's, and `menubar`, a menu-bar tray app with a
five-tab native SwiftUI window (`Overview`, `Scrobbler`, `Config`, `Workflows`, and
`Doctor`) and a script-free five-tab HTML status report (`status.html`) covering
`scrobbler`, `curation_export`, `backup_check`, `play_count_baseline`, and `runner`.

![Apple Music Toolbox five-tab macOS window showing the Overview tab](docs/toolbox-window.webp)

The scrobbler and `play_count_baseline` pair with listensmith, a listen store that is not
yet published. The record contract they write ships here, as the copy under
`scrobbler/contract/` with its schemas, so any store that implements that contract works
with them. Some companion docs (`album_stats` and `recently_added`) also mention
`media_feeds`, an external companion project outside this export that imports them. The
other tools need no store or companion project.

## What this is

One folder per tool or shared library, each carrying its own code, companion doc, and tests:

| Folder | What it is |
| --- | --- |
| `recently_added/` | The library that asks Music.app for its most recently added albums, by its own "date added": the AppleScript query, the `AlbumRef` type, and the subprocess seam. `album_stats` imports it. No CLI, never run directly. |
| `album_stats/` | `album_stats.py` reports one album's track count, favorited-track count, and year tag, asked of Music.app. A CLI. |
| `tag_refresh/` | `tag_refresh.py` makes Music.app reread the tags of MP3s whose tags changed on disk: every file track of the library in batches (`--whole-library`), or only the MP3s named by `--track`, `--album`, or a list file (`--tracks-from`), such as one written by a tagger or lyrics tool. Every call to Music.app is bounded, it never launches Music.app itself (a call made after Music quits mid-run relaunches it), and `--dry-run` refreshes nothing. macOS only. A CLI; see `tag_refresh/tag_refresh.md`. |
| `library_audit/` | `library_audit.py` compares a library folder's audio files with Music.app's file tracks, read-only: files with no track, tracks whose file is gone, track-number gaps, and album folders whose files and tracks differ in count. It reads Music.app through `tag_refresh/src/`'s calls and never writes to it. macOS only. A CLI; see `library_audit/library_audit.md`. |
| `play_count_baseline/` | `play_count_baseline.py` writes Music.app's lifetime play count for every track as one listensmith baseline JSON file, checked against the contract copy under `scrobbler/contract/` before it is written and again after, read-only. It reads Music.app through `tag_refresh/src/`'s calls, never launches it, and never writes to it. macOS only. A CLI; see `play_count_baseline/play_count_baseline.md`. |
| `curation_export/` | `curation_export.py` writes Music.app's user track curation (star ratings, favorites, dislikes, and album-level curation) and non-special user playlists (standard, folder, and smart playlists) into a self-contained dated JSON snapshot, with optional daily LaunchAgent scheduling through `runner` and a single-line status check, read-only. It reads Music.app through `tag_refresh/src/`'s calls, never launches it, and never writes to it. macOS only. A CLI; see `curation_export/curation_export.md`. |
| `backup_check/` | `backup_check.py` checks watched music folders for iCloud Drive offloaded files (`SF_DATALESS` and `.<name>.icloud` placeholders), Time Machine exclusions, configured Time Machine destinations, and optional Time Machine backup recency, with optional daily LaunchAgent scheduling through `runner` and a single-line status check, read-only. It never launches Music.app and never opens watched files. macOS only. A CLI; see `backup_check/backup_check.md`. |
| `scrobbler/` | listensmith's Music.app adapter: a SwiftPM package under `scrobbler/app/` that watches what Music.app plays, queues each play as a listensmith record, and sends the queue to the listensmith store and relay on `127.0.0.1`, plus `scrobbler.py`, which builds, signs, installs, uninstalls, and reports on it through a LaunchAgent. It never controls playback, never launches Music.app, and sends nothing beyond the loopback address. `scrobbler/contract/` is a checked copy of the listensmith contract it writes to. macOS 14 or newer. See `scrobbler/scrobbler.md`. |
| `signed_app/` | The library of the generic steps behind the three signed apps: the release `swift build`, the `.app` bundle and its Info.plist, the signing identity read from a setting outside the checkout, codesign's sign and strict verify, private folders, and the bundle swap. The scrobbler, the runner, and the menu-bar tray build, sign, and install through it. No CLI, never run directly; see `signed_app/signed_app.md`. |
| `runner/` | Apple Music Toolbox Runner: a SwiftPM package under `runner/app/` that builds a small signed app, plus `runner.py`, which builds, signs, installs, uninstalls, and reports on it. A LaunchAgent names the app in front of a Python script; the app checks its own signature, starts only the interpreter and the scripts in the allowlist sealed into its bundle, and exits with the script's status, so macOS charges the script's Music.app automation to the app. `runner/allowlist.json` ships naming only the app's own permission check: add your scheduled scripts to it before installing. macOS 14 or newer, and a git clone of this repository. See `runner/runner.md`. |
| `menubar/` | Apple Music Toolbox menu-bar tray: a SwiftPM package under `menubar/app/` that builds `Apple Music Toolbox.app`, plus `menubar.py`, which builds, signs, installs, uninstalls, refreshes `state.json` and five-tab `status.html`, switches jobs, kickstarts scheduled jobs, manages configs, runs workflows and doctor checks, manages component lifecycles, and reports status. Monitors `scrobbler`, `curation_export`, `backup_check`, `play_count_baseline`, and `runner` from one menu-bar icon, a five-tab native SwiftUI window (`Overview`, `Scrobbler`, `Config`, `Workflows`, and `Doctor`), and a script-free five-tab HTML report. macOS 14 or newer. See `menubar/menubar.md`. |
| `phone_audit/` | `phone_audit.py` finds the tracks a Finder-synced iPhone lists with no file behind them, and the ones whose file is not the size the phone's database expects, read-only. It reads the phone over USB through Homebrew's `afcclient`, allowlisted to reads, copies the music database twice, compares the copies, and never uses Music.app. Proven on macOS. A CLI; see `phone_audit/phone_audit.md`. |

Each folder's `<name>.md` records why it works the way it does: the option reference, the exit
codes, and the field evidence behind the choices. `recently_added/recently_added.md`, for one,
records why Music.app's own "date added" is trusted over a library folder's filesystem
timestamps when deciding what was added most recently.

Small libraries sit beside them, vendored whole with their own tests and docs:
`stdio_utf8` (UTF-8 on each tool's own output streams), `help_formatter` (live defaults in
`--help`), `html_page` (the HTML pages' shared frame, and the escape every report shows a
name through), `bounded_run` (a captured subprocess timeout that still holds when the child spawns
children of its own), and `live_pid_guard` (the cleanup `bounded_run`'s live tests owe). The
scrobbler brings its own: `launchd_agent` (its LaunchAgent, installed and read back), with
`atomic_write`, `bounded_run`, and `os_schedule_gen`, which that library imports; `swift_gate`, the Swift
gate whose signing reader and redaction the scrobbler's build reuses, with `pyproject_config`,
`venv_prune`, and `nested_checkout` (another checkout's top, told by its `.git` entry),
which it imports; `inkscape_locate` (finding the Inkscape command for rendering the
signed apps' icons); `menubar_kit` (the shared Python and Swift menu-bar tray kit) and
`status_page_kit` (the script-free tabbed HTML status page renderer); and `tool_subdirs`,
the folder conventions some of those suites import.

A module reaches its siblings at one fixed place on `sys.path`: directly under the project
root, derived from the module's own `__file__`. See `stdio_utf8/stdio_utf8.md`, "How this
project's tools import it", for why that is one fixed candidate rather than a search up the
ancestors. `launchd_agent`, which also ships in a layout with a `utilities/` folder, looks
in its own folder and the one above it, here the root, and never higher. The core tools
import no third-party package, so `dependencies = []` in `pyproject.toml` is not
aspirational. `tag_refresh` and `library_audit` run without
third-party packages, and use `mutagen` from the `refresh_tags` extra when it is installed:
`tag_refresh` to ask Music.app for each named MP3's album tag too, and `library_audit` to
read the tags its track-number and album checks compare. `play_count_baseline` is the one
tool that needs a third-party package to run at all: `jsonschema`, from the optional
`contract` extra, without which it exits 2 before reading anything.

Another Apple Music tool lands here as a sibling folder, with nothing reshuffled: no
existing file moves, no existing path changes, and no existing doc citation goes stale.

## Requirements

Python 3.12 or newer for every tool (see Install below). Beyond it, each needs:

- **`album_stats`** (and the `recently_added` library it imports): macOS and Music.app. Their
  calls go through `osascript` against Music.app's AppleScript dictionary, which exists on no
  other platform.
- **`tag_refresh`**: macOS, Music.app already running, since it never launches it itself, and
  the terminal's permission to control Music.app. `mutagen`, from the optional `refresh_tags`
  extra, adds the album-tag lookup; it runs without it.
- **`library_audit`**: macOS, Music.app already running (it never launches it, and only ever
  reads from it) and the terminal's permission to control Music.app, through `osascript` as
  above. Its tag checks need `mutagen`, from the `refresh_tags` extra, and are skipped without
  it. `--decode` runs `/usr/bin/afconvert`, which ships with macOS.
- **`play_count_baseline`**: macOS; Music.app already running (it never launches it, and
  only ever reads from it); the terminal's permission to control Music.app, through
  `osascript` as above; and the `contract` extra, which holds `jsonschema`.
- **`curation_export`**: macOS; Music.app already running for `--mode export` (it never
  launches it, and only ever reads from it); and Automation permission for your terminal
  or `Apple Music Toolbox Runner.app` for scheduled runs. Standard library only; no
  third-party packages needed.
- **`backup_check`**: macOS; never launches Music.app and never opens watched files.
  Full Disk Access for your terminal or `Apple Music Toolbox Runner.app` is needed when
  `--max-backup-age-days` is greater than `0` (for `tmutil latestbackup`); pass
  `--max-backup-age-days 0` to skip that check. Standard library only; no third-party
  packages needed.
- **`scrobbler`**: macOS 14 or newer, Music.app, and the Swift toolchain (Xcode or the
  Command Line Tools, Swift 6 or newer). A pre-rendered `AppIcon.icns` ships beside the
  SVG drawings, so Inkscape is only needed if you regenerate the icon from edited SVGs.
  Installing it also needs a code-signing identity,
  named in a signing setting outside this checkout, and a listensmith store and relay
  running on this Mac to receive what it sends; the build and its tests need neither.
  `scrobbler/scrobbler.md` has the signing setting and every step, and *Getting a signing
  identity* below explains how to find or make an identity.
- **`runner`**: macOS 14 or newer and the Swift toolchain (Xcode or the Command Line
  Tools, Swift 6 or newer). A pre-rendered `AppIcon.icns` ships beside the SVG drawings,
  so Inkscape is only needed if you regenerate the icon from edited SVGs. `build` and
  `install` must run from a git
  clone of this repository, not a copy of its files: the allowlist's paths are relative
  to the root git reports. Installing also needs a code-signing identity, named in the
  same signing setting the scrobbler uses (*Getting a signing identity* below), with
  Music.app open and someone at the Mac to answer the permission prompt macOS shows.
  `runner/runner.md` has every step, and what the allowlist does and does not cover.
- **`menubar`**: macOS 14 or newer and the Swift toolchain (Xcode or the Command Line Tools,
  Swift 6 or newer). It reuses `runner`'s pre-rendered `AppIcon.icns`, so Inkscape is only
  needed if you regenerate the icon from edited SVGs. Installing also needs a code-signing
  identity, named
  in the same signing setting `scrobbler` and `runner` use (*Getting a signing identity*
  below), and must run from the repository's main checkout (never a linked git worktree).
  `menubar/menubar.md` has every mode and option.
- **`phone_audit`**: Homebrew's libimobiledevice (`brew install libimobiledevice`), whose
  `afcclient` is its only way to the phone, and the iPhone connected by USB, trusted by this
  Mac, and unlocked, with Music closed on it. It never uses Music.app or `osascript`. It has
  been proven on macOS only, though it makes no platform check of its own.

## Getting a signing identity

`scrobbler`, `runner`, and `menubar` sign the app they build with a code-signing identity named in a
signing setting, `~/.config/swift_gate/signing.toml`, kept outside every checkout:

```toml
identity = "<codesign identity>"
```

To list the identities this Mac can sign with:

```bash
security find-identity -v -p codesigning
```

Each line shows a hash and a quoted name, such as
`"Apple Development: <Your Name> (<TEAM ID>)"`; either one, as listed, is an identity.
With none listed, make one:

- **An Apple Development certificate**, from Xcode: Settings > Accounts, add your Apple
  Account, select its team, choose Manage Certificates, and add an Apple Development
  certificate.
- **A self-signed code-signing certificate**, from Keychain Access: Keychain Access >
  Certificate Assistant > Create a Certificate, with the identity type Self-Signed Root
  and the certificate type Code Signing. Its name is the identity. `-v` lists only
  trusted identities, so this one shows there once its Get Info > Trust > Code Signing is
  set to Always Trust.

The ad hoc identity `-` is accepted: the setting's reader takes any non-empty name, and
`codesign --sign -` signs with no certificate. An ad hoc signature names no certificate
and changes with every build, though, so the runner's signer record holds only that one
build, and macOS may ask again for the permission to control Music after every install
(`runner/runner.md`, *When macOS asks again*). A certificate avoids both.

## Install

Needs Python 3.12 or newer. Install into a virtual
environment, because Homebrew and Debian Python refuse a
system-wide `pip install`:

```bash
python3.12 -m venv .venv
# shellcheck source=/dev/null # the activate script exists only once the line above has run
source .venv/bin/activate
pip install '.[refresh_tags]'
```

The commands below assume the venv is active, so `python`
is the venv's interpreter. (On macOS where Apple Command Line Tools precede Homebrew on
`PATH`, bare `python3` can point to Python 3.9, so invoke `python3.12` or your Python
3.12+ binary explicitly when creating the venv.)

The `refresh_tags` extra is optional: it adds `mutagen` for `tag_refresh` and `library_audit`,
and every other tool except `play_count_baseline` (which needs the `contract` extra below)
needs the standard library only. To run the tests, install the `test`
extra into the same venv as well:

```bash
pip install '.[test]'
```

The `contract` extra holds `jsonschema` and the packages it needs, which validate against
the scrobbler's contract copy: the scrobbler's tests check that copy and the records its Swift
tests build with them, and `play_count_baseline` imports them at runtime, to check every
baseline it writes. `pip install '.[contract]'` installs just that set.

Each package is pinned to an exact version under `[project.optional-dependencies]` in
`pyproject.toml`. The `test` extra repeats the `refresh_tags` pin, because the `tag_refresh` and
`library_audit` suites import that package, and the `contract` set, for the same
reason. Either step installs the pinned packages and this
project's metadata, and no code: nothing here is imported from an installed location. Each tool
is run directly, as below, and puts its own sibling folders on the import path.

## Running the tools

Run from this repository's root:

```bash
python scrobbler/scrobbler.py status
python runner/runner.py status
python menubar/menubar.py --mode status
python album_stats/album_stats.py --artist "<artist>" --album "<album>"
python tag_refresh/tag_refresh.py --album "<album folder>" --dry-run
python library_audit/library_audit.py --library "<library folder>"
python play_count_baseline/play_count_baseline.py --output "<new file outside any checkout>"
python curation_export/curation_export.py --mode export --output "<new file outside any checkout>"
python backup_check/backup_check.py --mode check --path "<watched folder>"
python phone_audit/phone_audit.py --format json
```

Every CLI states its options, defaults, prerequisites, and exit codes in `--help`. Each tool
folder that turns an input into an output ships a `samples/` directory whose README carries a
command you can run by hand and what its result should look like.

## Running the tests

Several test classes reach the real Music.app. To run everything else on a host without it,
set this first:

```bash
export APPLE_MUSIC_TOOLBOX_OFFLINE=1
```

One switch covers every live boundary in the project, deliberately rather than one variable
per folder. It skips those classes; it does not fake them, so a run with it set proves less
than a run without it.

Each folder has one test file at its top that runs its whole suite:

```bash
for suite in */test_*.py; do python "$suite"; done
```

The loop runs one test file per folder, and that file runs every suite below it: the
runner's, for one, includes the suite of its permission check one folder further down
(`runner/grant_probe/`, which fakes `osascript`).

The scrobbler's, runner's, and menu-bar tray's Swift packages have tests of their own,
which the loop does not run:

```bash
swift test --package-path scrobbler/app --scratch-path "$(mktemp -d "${TMPDIR:-/tmp}/apple_music_toolbox.XXXXXX")"
swift test --package-path runner/app --scratch-path "$(mktemp -d "${TMPDIR:-/tmp}/apple_music_toolbox.XXXXXX")"
swift test --package-path menubar/app --scratch-path "$(mktemp -d "${TMPDIR:-/tmp}/apple_music_toolbox.XXXXXX")"
```

The outside `--scratch-path` keeps SwiftPM's `.build` out of the clone.

The runner's tests cover its core with a fake in place of the process it would start, and
start no process unless `RUNNER_LIVE` is set. The scrobbler's cover its core with fakes for Music.app, the scheduler, and
the transport, and reach no real host. The golden records the scrobbler's tests compare
byte for byte are committed under
`scrobbler/contract_built/` and `scrobbler/status_built/`, and the loop's scrobbler suites
check the same files from the Python side, so the two halves can run in either order.

The loop does reach `album_stats/tests/test_live_literal.py`, which compiles and runs real
AppleScript through `/usr/bin/osascript` (it skips itself off macOS). It sends nothing to
Music.app, so the switch above does not skip it.

`album_stats/tests/test_live_star_rating.py`, which the loop also reaches, needs no opt-in: it
sends one read-only star-rating query to the real Music.app, but only when Music.app is already
running. It first asks `application "Music" is running`, which names Music outside any `tell`
block and so never launches it, and skips when the answer is anything but `true`. It skips off
macOS and under `APPLE_MUSIC_TOOLBOX_OFFLINE` too.

`tag_refresh/tests/test_live_lookup.py`, which the loop above also reaches, is opt-in: it
makes one read-only lookup against the real Music.app, which must already be running, and
refreshes nothing. It skips unless `TAG_REFRESH_LIVE_ALBUM` names an album folder whose
folder name is the album's name in Music.app, and it skips off macOS and under
`APPLE_MUSIC_TOOLBOX_OFFLINE` too:

```bash
TAG_REFRESH_LIVE_ALBUM="<album folder>" python tag_refresh/test_tag_refresh.py
```

`phone_audit/tests/test_phone_live.py`, which the loop also reaches, is opt-in the same way:
it runs `phone_audit` once against the real phone, reading only, through the same seam as every
run, and checks only the report's shape. The phone must be connected by USB, trusted, and
unlocked. It skips unless `PHONE_AUDIT_LIVE` is `1`, and it skips off macOS and under
`APPLE_MUSIC_TOOLBOX_OFFLINE` too:

```bash
PHONE_AUDIT_LIVE=1 python phone_audit/test_phone_audit.py
```

`library_audit/tests/test_audit_live.py`, which the loop also reaches, is opt-in the same way:
it makes the audit's two calls against the real Music.app, which must already be running,
reading only: the track count, then a listing of at most the first 50 tracks, checked only for
its shape through the audit's own row parser. It skips unless `LIBRARY_AUDIT_LIVE` is `1`, and
it skips off macOS and under `APPLE_MUSIC_TOOLBOX_OFFLINE` too:

```bash
LIBRARY_AUDIT_LIVE=1 python library_audit/test_library_audit.py
```

`play_count_baseline/tests/test_baseline_live.py`, which the loop also reaches, is opt-in the
same way: it runs the whole tool once against the real Music.app, which must already be
running, reading only, into a temporary folder outside every checkout, and checks only that it
exits 0 and that the file validates. It skips unless `PLAY_COUNT_BASELINE_LIVE` is `1`, and it
skips off macOS and under `APPLE_MUSIC_TOOLBOX_OFFLINE` too:

```bash
PLAY_COUNT_BASELINE_LIVE=1 python play_count_baseline/test_play_count_baseline.py
```

`curation_export/tests/test_curation_live.py`, which the loop also reaches, is opt-in the
same way: it runs a read-only export against the real Music.app, which must already be
running, into a temporary folder outside every checkout, and checks only that it exits 0
and that the JSON snapshot validates. It skips unless `CURATION_EXPORT_LIVE` is `1`, and
it skips off macOS and under `APPLE_MUSIC_TOOLBOX_OFFLINE` too:

```bash
CURATION_EXPORT_LIVE=1 python curation_export/test_curation_export.py
```

`backup_check/tests/test_backup_live.py`, which the loop also reaches, is opt-in the same
way: it runs a read-only check through real `tmutil` against a fresh temporary directory
with `--max-backup-age-days 0` (never requiring Full Disk Access and never touching your
music library or iCloud Drive). It skips unless `BACKUP_CHECK_LIVE` is `1`, and it skips
off macOS and under `APPLE_MUSIC_TOOLBOX_OFFLINE` too:

```bash
BACKUP_CHECK_LIVE=1 python backup_check/test_backup_check.py
```

These switches are opt-in too, and the offline switch above does not cover them:

- `SCROBBLER_LIVE=1` turns on the scrobbler's live smoke test, which drives the real
  Music.app through the app's live layer, reading only. `scrobbler/scrobbler.md`, *The live
  smoke test*, has the command and the two runs it needs.
- `SCROBBLER_REGOLD=1` is not a live test: it makes the Swift tests rewrite the golden files
  they compare against, after a deliberate change to a record. Leave it unset otherwise.
- `RUNNER_LIVE=1` turns on the runner's live Swift tests, which start `/usr/bin/true` and
  `/bin/sh` as real child processes and send them signals. They never reach Music.app.
  `runner/runner.md`, *Tests and the hand check*, has the command.
- `LAUNCHD_AGENT_LIVE=1` turns on `launchd_agent`'s live test, which installs a throwaway
  agent in the real launchd, reads it loaded, and removes it. `launchd_agent/launchd_agent.md`
  has the command.

To type-check, run mypy over one top-level folder at a time, never over the repository root:
`_fixtures.py` and `test_cli.py` are each shipped by more than one folder, so a run over the
root refuses them as duplicate modules.

## License

GNU Affero General Public License v3.0 or later; see `LICENSE`.
