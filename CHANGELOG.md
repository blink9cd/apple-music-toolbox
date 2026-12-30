# Changelog

Notable changes to this project, newest first.

## 0.7.2 - 2026-12-29

### Fixed

- Hardened private directory creation (`_ensure_private_dir` and `_open_private_dir`) across
  `play_count_baseline`, `curation_export`, `backup_check`, and `menubar` so every directory
  component below the resolved home or root anchor is opened with `O_NOFOLLOW | O_DIRECTORY`
  and verified for ownership and mode.
- `play_count_baseline`: deduplicated offline `pending/` spool writes against both
  `last_hash` and the latest queued snapshot, added spool file-count and total-byte caps,
  checked both group and world write bits (`0o022`) in `baseline_pending`, reused
  `open_pending_session` in `baseline_status`, validated `tracks` type before hashing, and
  fixed `KeyboardInterrupt` reporting.
- `curation_export` and `backup_check`: rejected symlinked output and watched paths via
  `lstat` and `is_link_like` before saving `config.json`, validated configs before calling
  `locate_runner`, clamped future-dated snapshot display ages to zero, replaced brittle
  substring error checks with a dedicated `StoreError` subclass, and sorted `unchecked`
  lists.
- `runner`: verified resolved script paths stay inside the repository root in
  `run_allowlist`, nested `RunnerLiveTests` in a shared serialized Swift Testing suite,
  avoided false `ETIMEDOUT` reporting when `signal()` returns `SIG_ERR`, and wrapped
  `OSError` in `ConfigError` during status reads.
- `menubar`: replaced process-global `setenv("PATH", ...)` in `LiveSettingsLoader` with
  per-command environment passing, added trusted-file checks to `loadPartialSettingsForRepair`,
  persisted draft workflow inputs in `InteractiveState` across tab switches, rendered an
  error banner in `OverviewTabView` when `snapshot` is absent, updated `openStatusWindow()`
  and `openSettingsFolder()` behavior, reloaded settings or prompted relaunch on repair,
  guarded `ConfigEditorTab` install actions when dirty or invalid, added accessibility labels
  on inputs, gated "Retire Legacy" on legacy presence, pruned removed job IDs in
  `StateWatch`, and used `lstat` with `is_link_like` in Python config, lifecycle, doctor,
  and switch checks.
- `recently_added`, `album_stats`, `phone_audit`, `library_audit`, and `tag_refresh`:
  guarded non-positive counts in `_rank_albums`, escaped unsafe characters in `album_stats`,
  hardened `afc_calls` and `phone_audit` option/UDID validation and newline splitting,
  rejected `bool` values in `phone_db`, skipped carriage-return paths in `report_file`,
  shared recovery probe budgets and used list accumulation in `recently_added`, rejected
  identical `--missing-list` and `--remaining-list` paths, and pinned `contract` extras in
  `test_public_pins`.
- Reconciled export rules (`edits.toml`, `gate_policy.toml`, `test_bootstrap.py`), public
  config, `.swiftlint.yml`, and documentation for the four-tab, scrobbler-free toolbox.

## 0.7.1 - 2026-12-26

### Fixed

- `play_count_baseline`: `real_post` refuses HTTP redirects so `Authorization` headers never
  leave loopback, caps response and error body reads at 64 KiB, and `_read_token` verifies
  token ownership, private permissions (no group or other bits) via nofollow `fstat`, and
  rejects embedded control characters.
- Corrected stale comments and documentation in `play_count_baseline`, `menubar`,
  `tag_refresh`, and the vendored `.swiftlint.yml`.

## 0.7.0 - 2026-12-26

### Added

- `menubar`: native five-tab SwiftUI window (`Overview`, `Scrobbler`, `Config`, `Workflows`,
  and `Doctor`) alongside the script-free five-tab HTML status report (`status.html`)
  monitoring `scrobbler`, `curation_export`, `backup_check`, `play_count_baseline`, and
  `runner`, with in-app config editing, one-click workflows, scrobbler refused-entry
  management, preflight doctor checks, lifecycle controls, and GUI/CLI parity modes
  (`config-get`, `config-set`, `run-workflow`, `doctor`, `manage-component`,
  `repair-settings`, `fix-token-permissions`, and `refused-retry`).
- `play_count_baseline`: scheduled play-count baseline capture and submission with offline
  spooling and runner allowlist support.
- Public README screenshot (`docs/toolbox-window.webp`) showing the five-tab macOS window.

### Changed

- Hardened AppleScript recovery probes, runner allowlist validation, POSIX token permission
  repair (`O_NOFOLLOW` and `fchmod`), and Swift/Python test coverage across all packages.

## 0.6.0 - 2026-12-17

### Added

- `curation_export`: exports Music.app track curation (star ratings, favorites, dislikes,
  and album-level curation) and non-special user playlists to a self-contained dated JSON
  snapshot, with optional daily LaunchAgent scheduling through `runner`.
- `backup_check`: checks watched music folders for iCloud Drive offloaded files, Time
  Machine exclusions, configured destinations, and optional backup recency, with optional
  daily LaunchAgent scheduling through `runner`.
- `menubar`: optional macOS 14+ SwiftPM menu-bar tray (`Apple Music Toolbox.app`) with a
  four-tab in-app HTML status window (`Overview`, `Scrobbler`, `Curation`, and `Backup`)
  covering `scrobbler`, `curation_export`, `backup_check`, and `runner`.
- `runner`: adds `status --format json` with plain GUI wording, stable `cause` strings,
  and `unchecked` topics.
- `curation_export`: adds `--use-config` in `export` mode to read `--output-dir` and
  `--keep` from `config.json`.
- `scrobbler`: adds `retry` to move refused records back into `queue/` under its
  `O_NOFOLLOW` folder lock.
- `runner`: embeds a pre-rendered app icon (`AppIcon.icns`) beside its SVG drawings (reused
  by `menubar`), and `scrobbler` also ships a pre-rendered `AppIcon.icns`. Inkscape is no
  longer required during `build` or `install` unless regenerating icons from edited SVGs.

### Changed

- Status JSON messages across `scrobbler`, `runner`, `curation_export`, and `backup_check`
  use vendor-neutral Toolbox wording instead of naming a specific assistant client.

## 0.5.0 - 2026-12-06

### Added

- `scrobbler` gains `status --json`, emitting a machine-readable status object matching the
  text report's verdict, reasons, and rows.
- `scrobbler` renders and embeds an app icon (`AppIcon.icns`) from committed SVG drawings
  at build time through `signed_app`'s `app_icon` module and the newly bundled
  `inkscape_locate` shared library (requiring Inkscape on `PATH`, via `$INKSCAPE`, or at
  `/Applications/Inkscape.app`).
- `runner` and `scrobbler` sign their app bundles with the macOS hardened runtime
  (`--options runtime`) and an `entitlements.plist` granting
  `com.apple.security.automation.apple-events`.
- `runner` scrubs the environment handed to its child process through an explicit
  allowlist (`HOME`, `PATH`, `USER`, `LOGNAME`, `TMPDIR`, `LANG`, `SSH_AUTH_SOCK`,
  `__CF_USER_TEXT_ENCODING`, and `LC_*`) while unconditionally stripping `PYTHON*`,
  `DYLD_*`, and `__PYVENV_LAUNCHER__`, passing raw bytes unchanged.
- `scrobbler` and `runner` LaunchAgent plists set `AssociatedBundleIdentifiers` so macOS
  Login Items groups each agent under its signed app.
- `library_audit --decode` enforces a 512 MiB process-tree memory limit alongside its
  120-second timeout on `/usr/bin/afconvert` through `bounded_run`, refusing to run if
  the memory watchdog cannot observe the child tree.
- `bounded_run` adds process-tree memory limiting (`memory_limit=`) and a streaming
  subprocess entry point (`stream_bounded`) under the same tree-kill and memory bounds.
- `launchd_agent` adds `enable`, `disable`, disabled-state reading, `daily_at`
  scheduling, and an LWCR classifier.

### Changed

- `scrobbler` writes its initial `status.json` immediately on startup before querying
  Music.app, so `install` observes the running process without waiting on a slow
  Music.app check or Automation prompt.
- `scrobbler` runs its LaunchAgent at Standard process priority and reports both a
  waiting permission prompt and a stalled Music.app when Music does not answer within
  the prompt limit.
- `signed_app` and `swift_gate` invoke `codesign`, `sips`, and `iconutil` by `/usr/bin`
  absolute path, validate every ancestor of signing and scratch directories without
  following symlinks, and read signing settings safely while dropping local git
  environment overrides.
- `tag_refresh` guards its optional `mutagen` ID3 album-tag parser against arbitrary
  parser exceptions on malformed frames and adds property-based fuzz tests.
- `phone_audit` bounds integer digit widths in its `afcclient` listing parser so
  oversized numeric fields land in `unparsed` instead of raising `ValueError`, and sets
  `PRAGMA trusted_schema = OFF` and `PRAGMA query_only = ON` before querying the copied
  SQLite database.

### Fixed

- `launchd_agent` runs `launchctl enable` before bootstrapping an agent, handles corrupt
  installed plists and unknown XML encodings as `LaunchdError` instead of tracebacks,
  and recognizes a `cdhash` nested under `$and` in LWCR dictionaries.
- `swift_gate` reads coverage reports only from inside the run's scratch directory,
  refuses deeply nested JSON and symlink loops cleanly, and cleans up newly created
  scratch directories when the manifest stage fails.
- `README.md` and companion docs fix standalone-use gaps (documenting the Inkscape
  prerequisite for `scrobbler`, listing `inkscape_locate`, and removing internal
  references and broken links).

## 0.4.0 - 2026-11-17

### Added

- `runner`, Apple Music Toolbox Runner: a small signed Mac app (macOS 14 or later) that
  launchd starts in front of a scheduled Python job, so macOS charges the job's Music.app
  automation to the app, under one stable name, rather than to a Python interpreter that
  becomes a new client with every upgrade. The app takes
  `runner --python PATH --script PATH -- [arguments]`, checks its own bundle's signature
  every time it starts, refuses any interpreter or script the allowlist sealed into its
  Info.plist does not hold, starts the script as a child with `posix_spawn`, forwards
  SIGTERM, SIGINT, and SIGHUP to it, and exits with its status. The shipped
  `runner/allowlist.json` names only the grant probe; add your own scheduled scripts to
  it before installing.
- `runner.py`, which builds the app (`build --out`, with `--sign`), installs it
  (`install`: builds, signs, and verifies it, swaps it into place, records its signer,
  and then checks, with a person at the Mac to answer the prompt, that the app may
  control Music), removes it (`uninstall`), reports on it (`status`), and prints the
  installed executable's path for a job whose interpreter and script the allowlist holds
  (`locate`). `status` and `locate` demand the signer `install` recorded, so a bundle at
  the installed path that another identity signed, ad hoc included, is reported and
  refused. Signing reads the same setting file as `swift_gate --sign`, and the identity
  is never printed. `runner.md` states what the allowlist and the checks do not cover,
  among them that whoever starts the app chooses its environment, and so the code that
  runs, and the README's "Getting a signing identity" says how to find or make one.
- `runner/grant_probe`, the one read-only Music.app question `install` asks through the
  installed app to confirm its Automation permission. It never opens Music. `runner.py`
  reads at most 64 KiB of its result file and reports a larger one, or one nested too
  deeply to parse, as a one-line error.
- `signed_app`, a library of the steps both signed apps share: a release `swift build`
  that never writes into the checkout, the `.app` bundle and its Info.plist, signing and
  strict verification, `0700` folders made without following a link, and an upgrade
  in one atomic step (`renamex_np` with `RENAME_SWAP`), so a bundle is at the installed
  path at every moment. An install also removes the staging folders that an earlier,
  killed install left, once its process is gone.
- The scrobbler asks for Music.app's Automation permission before any read, while Music
  is running, and waits for the answer with no time limit, so the prompt is no longer
  withdrawn by a read's 5-second timeout. `status.json` gains `automation_asked_at`, and
  `status` reports a prompt left unanswered for more than 10 seconds. A refusal is asked
  about again at each notice and poll, so turning the switch on in System Settings clears
  it.
- The scrobbler trims its own `out.log` and `err.log` at each start, when either is over
  1 MiB, to its last whole lines within 64 KiB.
- Newly bundled shared library: `nested_checkout`, which tells a tree walker whether a
  directory is the top of another git checkout.
- The bundled `atomic_write` library gains `create_bytes`, which makes a file once and
  never over another, and `read_bytes_nofollow`, which reads only the regular file a path
  itself names (see `atomic_write.md`).

### Changed

- The scrobbler is named Listensmith Scrobbler: its app folder, display name, Automation
  prompt, and status lines say so. The bundle identifier is unchanged, so the Automation
  permission carries over, and `install` removes a copy left under the earlier name. It
  tells that copy from the new app by device and inode, not by spelling, so an upgrade
  that changes only the case of the app's name keeps the new app, under the new
  spelling, rather than deleting it.
- The scrobbler's launch agent restarts it only after a failed exit or a crash. The app
  exits 1 on a failure a fresh copy may get past (another copy holds the lock, the run
  loop stopped) and 0 on a refusal no restart can cure (the lock file or data folders
  cannot be used), so a refusal no longer repeats in `err.log` every 10 seconds.
- The scrobbler makes its data folder, each missing folder above it, and its own
  subfolders `0700`, each opened without following a link, so a link at any of them is
  refused.
- `install` swaps the scrobbler's bundle in one atomic step through `signed_app`, and
  any failure, a `launchctl` that cannot be run included, is one `ERROR:` line, never a
  traceback.
- `library_audit`, `play_count_baseline`, `recently_added`, `tag_refresh`, and the
  scrobbler escape each percent sign, U+001F, tab, linefeed, and carriage return inside
  a name or path that Music.app returns, and read it back exactly. A name holding a
  delimiter can no longer split its row or forge another, and a track whose path holds a
  line break is placed like any other instead of ending `library_audit`'s batch.
- `play_count_baseline` publishes its output with a hard link, so a file another process
  made at the output path after the run's check is refused, exit 2, and left as it was.
- `library_audit` and `phone_audit` share one report delivery and one set of HTML table
  cells.
- `swift_gate` redacts the configured signing identity from codesign's output wherever
  codesign echoes it, short identities included, along with certificate names and team
  IDs.
- `bounded_run.md` records that the Windows job-object path now passes on a Windows
  runner at 100% branch coverage.
- Tests and comments only otherwise: the property tests load a Hypothesis profile
  renamed `deterministic`, several suites are regrouped, invisible characters in tests
  are written as escapes, and comments and docstrings gain serial commas.

### Fixed

- The scrobbler reads the track ID from Music's player notice under its real key,
  `PersistentID`. Before, every notice arrived without an ID and was dropped, so a resume
  was never seen and no listen was queued.
- The scrobbler treats Automation error `-1744` as a denial, as it does `-1743`, and a
  timed-out read (`-1712`) as a read to retry once permission is confirmed.
- The bundled `pyproject_config` reports a hostile `pyproject.toml` as a `ConfigError`
  rather than a traceback, and names an unresolvable entry by its position, never its
  value.

## 0.3.0 - 2026-11-10

### Added

- `scrobbler`, a Mac app (macOS 14 or later, built with Swift 6 or later) that records
  what Music.app plays. It reads Music.app's own playback position, never launches it,
  splits a play on a pause of 30 minutes or more, and queues each listen as a record in
  the listen contract that ships in `scrobbler/contract/`. It posts queued listens one at
  a time to a listen store on the loopback interface, retrying with a 5, 15, 60, and 300
  second backoff, and sends now-playing and stopped records to a relay on the loopback
  interface. It writes a `status.json` heartbeat, runs as a single instance, and refuses a
  token file other users could read. It pairs with listensmith, a listen store that is not
  yet published; any store that implements the contract works.
- `scrobbler.py`, which builds the app (`build --out`, with `--sign` to sign it), installs
  it as a user LaunchAgent (building and signing it first) and confirms it started,
  uninstalls the agent while keeping the app and its data, prints its version (`version`),
  and reports on it (`status`, with `--session-check` to print one line per problem,
  nothing when healthy, and always exit 0).
- `play_count_baseline`, which reads every track's play count from Music.app, never
  writing to it or launching it, and writes a baseline file in the listen contract's
  format, for a listen store to import. A track with no name or no artist is left out and
  counted. It never replaces an existing output file.
- A `contract` extra, `jsonschema` with its pinned requirements, which
  `play_count_baseline` needs to check every baseline it writes. The `test` extra repeats
  the same pins for the contract tests.
- Newly bundled shared libraries: `launchd_agent`, `atomic_write`, `os_schedule_gen`,
  `swift_gate` with `pyproject_config` and `venv_prune`, and `tool_subdirs`, plus a root
  `.swiftlint.yml`.

### Changed

- The license is now two files. `LICENSE` holds the GNU AGPL v3 text exactly as the Free
  Software Foundation publishes it, so GitHub and other tools recognize it. `NOTICE` holds
  the copyright line and the "or any later version" grant. The terms are unchanged:
  AGPL-3.0-or-later.
- The environment-declaration test also scans Swift sources.
- The README covers the new tools' requirements, install, and tests, and type-checking one
  folder at a time.

### Fixed

- `library_audit` no longer reports a false difference between files and tracks when
  Music.app holds a disc number past four digits: such a track now counts as disc 1, as
  its file's tag does.

## 0.2.1 - 2026-11-09

### Added

- `bounded_run`'s `run_bounded` takes `inherit_stderr=True`, which gives the child the
  caller's own stderr instead of a pipe, so a long run's progress lines appear as they
  are written rather than when it ends. The result's `stderr` is then `""`.

### Fixed

- Two of `bounded_run`'s tests failed on Windows and now run only where their subject
  does. The check that an unkillable `ps` is abandoned runs on POSIX alone, as its only
  caller does, and the late-tracking live test waits for a grandchild process on POSIX
  alone, since on Windows the child is still suspended at that point.

### Documentation

- `tag_refresh` explains that a timeout on the very first call of every run usually
  means the login session is locked, not that a hidden dialog is open: while the session
  is locked, Music answers no Apple event at all.

## 0.2.0 - 2026-11-02

### Changed

- `album_stats/tests/test_live_star_rating.py` no longer launches Music.app. It asks
  `application "Music" is running`, which names Music outside any `tell` block, and runs
  its one read-only query only when the answer is `true`; otherwise it skips. Before, it
  checked with a `tell` block, which starts Music.app when it is not running. New tests
  with a fake `run` seam pin the check, and they run offline too.

### Added

- `help_formatter` gains `RawNoneHidingFormatter` and `UnsetHidingFormatter`, which hide
  a default of `None` (and, for the second, an empty list) in `--help`, since no one could
  type either value.

### Fixed

- `--help` no longer prints a default no one could type: `album_stats` drops
  `(default: None)` for `--favorite-min-stars`, and `tag_refresh` (`--whole-library`,
  `--dry-run`) and `library_audit` (`--decode`) drop `(default: False)` for their
  switches. An omitted switch now parses as `None` rather than `False`, so code that
  calls `build_parser()` should test it for truth, not compare it with `False`.
- `bounded_run`: a `ps` snapshot that overruns its bound is killed, given one second to be
  reaped, then abandoned, instead of being waited on with no bound. Under heavy load macOS
  `ps -A` can sit for minutes where `SIGKILL` cannot end it.
- `html_page`'s page check, which the tools' tests run on every page they write, now
  reports every URL-bearing attribute and any `srcdoc`, matches a scheme with its colon
  (`javascript:` included), matches attribute values with their character references
  decoded and CSS with its escapes decoded, knows every void element, and reports an
  attribute given twice. It reads the page's markup only, so a name that looks like a URL
  is no longer a problem.
- `library_audit/tests/test_audit_live.py` and `phone_audit/tests/test_phone_live.py`
  load their own file a second time to check its skip markers, and now register that copy
  in `sys.modules` while it loads. A dataclass in the file looks itself up there as its
  body runs, so before, that second load failed instead of returning the markers.
- `stdio_utf8.spell_unsafe` also escapes U+061C, the Arabic letter mark, a direction
  mark like the others it escapes.

### Documentation

- The README gains an Install section with a virtual environment, since Homebrew and
  Debian Python refuse a system-wide `pip install`; shows the offline switch before the
  test loop; and says what `test_live_star_rating.py` does.
- Stale claims are corrected: `recently_added` ranks by the parsed date, not the raw
  string; `album_stats` finds its sibling folders from its own location; and the README
  no longer calls `recently_added` what the whole project turns on.
- The prose in the docs, comments, and `--help` is rewritten without dashes and without
  capitals or bold used for emphasis, and the shared libraries' docs are rewritten for a
  reader outside the tree they came from.
- `pyproject.toml` keeps only the tables a shipped tool or test reads.

## 0.1.0 - 2026-10-27

- Initial release.
