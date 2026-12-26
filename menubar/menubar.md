# Apple Music Toolbox tray

The macOS menu-bar tray for `apple-music-toolbox`: monitors and controls all four
toolbox background jobs (`scrobbler`, `curation_export`, `backup_check`, and
`play_count_baseline`) plus the signed `Apple Music Toolbox Runner.app` from one menu-bar
icon, a native five-tab SwiftUI window (`Overview`, `Scrobbler`, `Config`, `Workflows`,
and `Doctor`), and a script-free five-tab HTML status report. Shared build, install,
status, and switch logic lives in the
[menu-bar kit](../menubar_kit/menubar_kit.md), and the HTML status page
uses the [status page kit](../status_page_kit/status_page_kit.md).

## Prerequisites

- macOS 14 or later and Python 3.12 or later (see `pyproject.toml`).
- `build` and `install` require the Swift toolchain. They copy the pre-rendered
  `../runner/icon/AppIcon.icns` by default, so Inkscape is only required when that file is
  absent or when regenerating it from `../runner/icon/app-icon.svg` and `app-icon-small.svg`
  (see `signed_app`'s `signed_app.md` for `use_prebuilt=False`, or delete the sibling
  `AppIcon.icns` before running `build`).
- `build --sign` (the default) and `install` also require `codesign` and a signing
  identity in `~/.config/swift_gate/signing.toml`, stored outside every git checkout.
- Run `install` from the repository's main checkout, never from a linked git worktree.

## Usage

Run from the repository root:

```bash
python menubar/menubar.py --mode version
python menubar/menubar.py --mode status
python menubar/menubar.py --mode refresh
```

| Option | Default | Meaning |
| --- | --- | --- |
| `--mode` | required | What to do: `version`, `build`, `install`, `uninstall`, `status`, `enable`, `disable`, `switch`, `kickstart`, `refresh`, `refused-list`, `refused-retry`, `refused-set-aside`, `refused-put-back`, `config-get`, `config-set`, `run-workflow`, `doctor`, `manage-component`, `repair-settings`, or `fix-token-permissions`. |
| `--agent LABEL` | none | For `switch` or `kickstart`, required: allowlisted job LaunchAgent label. |
| `--state` | none | For `switch`, required: target state, `on` or `off`. |
| `--format` | `table` | For `status`: `table` (text lines) or `json` (one JSON object). |
| `--out-dir DIR` | none | For `build`, required: output directory for the assembled `.app` bundle. |
| `--sign`, `--no-sign` | signed | For `build`: sign and verify the bundle with the configured identity (pass `--no-sign` to skip). |
| `--portable-formula FORMULA` | none | For `build`: emit portable `homebrew-runtime.json` resolving `FORMULA` at runtime. |
| `--secure-timestamp` | `false` | For `build`: sign with a Developer ID secure timestamp (`--timestamp`). |
| `--notarize-profile PROFILE` | none | For `build`: notarize, staple, verify, and zip the signed bundle using Keychain profile `PROFILE` (requires signing and `--secure-timestamp`). |
| `--signing-config FILE` | `~/.config/swift_gate/signing.toml` | For `build`: the signing setting naming this build's codesign identity, outside every checkout (needs a signed build). A named file that is absent is refused. |
| `--python PATH` | running interpreter | For `install`, `refresh`, `run-workflow`, `manage-component`, or `repair-settings`: absolute Python interpreter path. |
| `--state-dir DIR` | layout `data_dir` | For `refresh`: output directory for `state.json`, `status.html`, and `status-build.json`. |
| `--entry FILENAME` | none | For `refused-retry`, `refused-set-aside`, or `refused-put-back`: the one play's `.json` filename (mutually exclusive with `--all`). |
| `--all` | `false` | For the same three modes: every play (mutually exclusive with `--entry`). |
| `--target` | none | For `config-get` or `config-set`, required: `backup_check`, `curation_export`, `play_count_baseline`, or `scrobbler`. |
| `--config-json JSON` | none | For `config-set`, required: JSON object of settings to validate and write atomically at mode 0600. |
| `--workflow` | none | For `run-workflow`, required: `tag_refresh`, `library_audit`, `phone_audit`, `play_count_baseline`, `backup_check`, `curation_export`, or `album_stats`. |
| `--workflow-args JSON` | none | For `run-workflow`: JSON object of validated workflow arguments. |
| `--component` | none | For `manage-component`, required: `runner`, `scrobbler`, `curation_export`, `backup_check`, `play_count_baseline`, or `menubar`. |
| `--action` | none | For `manage-component`, required: `install`, `reinstall`, `uninstall`, or `retire-legacy`. |

An option paired with a mode it does not belong to prints one `ERROR:` line on stderr
and exits 2.

| Mode | Does | Exit |
| --- | --- | --- |
| `version` | Prints `layout.json`'s version. | 0 |
| `build` | Compiles the SwiftPM app package, copies the pre-rendered `AppIcon.icns` (or renders it from `../runner/icon/` when absent), and assembles `Apple Music Toolbox.app` in `--out-dir`; signs and verifies unless `--no-sign` is passed. | 0, 1, or 2 |
| `install` | Refuses a linked git worktree, a non-absolute interpreter path, a missing signing config, or a symlinked `settings.json` before any write; then builds, signs, swaps into `~/Applications`, writes `settings.json` (mode 0600, atomically), and loads the LaunchAgent. | 0, 1, or 2 |
| `uninstall` | Unloads the tray LaunchAgent and removes its plist; keeps the app bundle and settings. | 0, 1, or 2 |
| `status` | Checks the tray switch, LaunchAgent, signed bundle, legacy copy, `settings.json`, and latest `state.json` summary. | 0, 1, or 2; 75 when a check only ran out of time |
| `enable`, `disable` | Switches the tray's own LaunchAgent on or off (Start at login). | 0 or 2 |
| `switch` | Switches one allowlisted toolbox job (`local.listensmith.scrobbler`, `local.music-curation-export.daily`, `local.music-backup-check.daily`, or `local.music-play-count-baseline.daily`) on or off in launchd's override table and reads it back. | 0 or 2 |
| `kickstart` | Triggers an installed scheduled job (`local.music-curation-export.daily`, `local.music-backup-check.daily`, or `local.music-play-count-baseline.daily`) via `launchctl kickstart` (bounded by `launchd_agent`'s limit for one call) so Runner TCC grants are preserved. | 0, 1, or 2; 75 when launchctl only ran out of time, so the job may have started |
| `refresh` | Collects Runner and all four jobs via bounded CLI calls and documented JSON files (see *Slow probes*), then atomically writes `state.json`, five-tab `status.html`, and `status-build.json` at mode 0600. | 0, 1, or 2; 75 with nothing written while another refresh runs |
| `refused-list` | Lists refused and set-aside scrobbler records and `.why.json` sidecar findings without following symbolic links, and names the set-aside folder, returning one JSON object on stdout. | 0 or 2 |
| `refused-retry` | Runs `scrobbler.py retry`, which moves one (`--entry`) or all (`--all`) regular refused records back into `queue/` under its `O_NOFOLLOW` folder lock without overwriting queued files, removes sidecars, and prints its JSON summary. | 0, 1, or 2; 75 when it only ran out of time |
| `refused-set-aside`, `refused-put-back` | Runs `scrobbler.py set-aside` or `put-back`, which moves plays between `refused/` and `refused_set_aside/` and deletes none, and prints its JSON summary. | 0, 1, or 2; 75 when it only ran out of time |
| `config-get` | Reads and validates `backup_check`, `curation_export`, `play_count_baseline`, or `scrobbler` config JSON (or returns defaults when absent) as JSON. | 0 or 2 |
| `config-set` | Validates `--config-json` (including directory and git-tree checks) and atomically writes the config at mode 0600 inside a mode 0700 folder; automatically reapplies an installed scheduled job's LaunchAgent when schedule times change or a legacy `curation_export` plist lacks `--use-config`. | 0, 1, or 2 |
| `run-workflow` | Runs `tag_refresh`, `library_audit`, `phone_audit`, `play_count_baseline` (with optional `listensmith` auto-import), `backup_check`, `curation_export`, or `album_stats` with validated arguments and prints structured JSON output. | 0, 1, or 2 |
| `doctor` | Runs read-only preflight checks (Python, Runner, LaunchAgents, token file permissions without reading token contents, `afcclient`, `listensmith`, and optional extras) with structured `action_id` hints and prints JSON. | 0, 1, or 2 |
| `manage-component` | Runs an allowlisted `install`, `reinstall`, `uninstall`, or `retire-legacy` action for a toolbox component and prints structured JSON output. | 0, 1, or 2 |
| `repair-settings` | Atomically rewrites format-1 `settings.json` at mode 0600, refusing linked worktrees and symlinks. | 0 or 2 |
| `fix-token-permissions` | Tightens `~/.config/listensmith/token` to mode 0600 via `O_NOFOLLOW` and `fchmod` without reading its bytes. | 0 or 1 |

## Layout and contracts

`layout.json` declares the kit's base keys plus `app_dir` (`Applications`) and four
job-label extras:

- `scrobbler_label`: `local.listensmith.scrobbler`
- `curation_label`: `local.music-curation-export.daily`
- `backup_label`: `local.music-backup-check.daily`
- `baseline_label`: `local.music-play-count-baseline.daily`

`install` writes format-1 `settings.json` (mode 0600, atomically) inside
`layout.json`'s `data_dir` (under the user's Application Support folder):

| Key | Value |
| --- | --- |
| `format` | `1` |
| `python` | absolute Python interpreter path |
| `menubar_script` | resolved path to `menubar.py` |
| `state_file` | `<data_dir>/state.json` |
| `status_html` | `<data_dir>/status.html` |
| `scrobbler_log` | `<scrobbler_data_dir>/logs/err.log` (the scrobbler's error log under Application Support) |
| `watch_paths` | upstream `status.json` and `config.json` paths watched by the tray app |

`refresh` writes format-1 `state.json` (`format`, `generated_at`, `runner`, `jobs`) and
renders `status.html` with five CSS-only radio tabs (`Overview`, `Scrobbler`,
`Curation Export`, `Backup Check`, `Play Count Baseline`) protected by
`default-src 'none'` CSP and a SHA-256 style hash. Each entry of `state.json` also
carries `slow` and `answered_at`. A file without them still loads, and a tray that does
not know them still reads every verdict. The same holds for a job's `problems` (each a
`text`, a `verdict`, and where the tool knows them a `cause`, and `causes` for what it
counts), `unchecked` (some check gave no answer, and the tool does not say which), and
`unchecked_topics` (what the tool says it did not look at, each what a cause starts
with). All four jobs are asked for JSON; one that answers with anything else keeps its
line, with `unchecked` set.

## Clearing a problem

- **Acknowledge** on a JOBS row, or Acknowledge all, says it was seen. The row stays in place,
  drawn quiet, out of the count and the dot, until Undo. The tray keeps this across restarts.
- **It returns for a new failure only.** Each problem of a job is acknowledged by its cause:
  the tool's own (a stopped heartbeat's time, what a daily check found), or the reason's text
  without ages. One that counts files, folders, or refused plays has a cause for each: "2
  offloaded file(s)" stays quiet while they are the same two, or one of them, and shows for
  another one, whatever the count. A second problem shows alone beside an
  acknowledged one. A slow answer, an unreadable or stale state file, and a job that is off
  clear nothing; a fresh answer without the problem does, unless the tool did not look: the
  scrobbler forgets a refused token when it restarts, and only a send that works is recovery.
- **A row with several problems** names the first and says "and 2 more", with all of them in its
  tooltip, since one click acknowledges them all.
- **No answer for an hour** is a problem of its own beside the last answer's. A state file the
  tray cannot read, or a stale one, has no Acknowledge: Refresh Now is its way out.
- **Run Now** reads Running until launchd says that the job ended, however long it takes, and
  then collects again. A run that failed leaves a note with its exit code, which its button
  clears. None of these scheduled jobs keeps a log, so the reason is in its row when its tool recorded one.
- **Refused plays.** The window's Scrobbler tab has Set Aside beside Retry, for one play or
  all, says how many are set aside, and offers Put Back and Open Folder. The scrobbler counts again at its next
  heartbeat, and then the row clears.

## Slow probes

A busy machine answers late, and a late answer is not a broken job.

- **Limits.** Each of the five probes may run for 120 s, two at a time, so the probes take
  at most 360 s, and the tray stops a refresh at 420 s. The tray collects again once the
  state is 5 minutes old, when a watched file changes, and when the menu opens, never
  while a refresh is running. A lock file, `refresh.lock`, holds that across processes
  too.
- **Slow.** A probe that ran past its limit, or exited 75, keeps its last answer, good or
  bad, with that answer's time. A failure keeps its color and its place in the count. With
  no earlier answer the job reads as waiting: no color and no count. The note that a job is
  slow is never listed among its problems: the window draws it in gray, and the menu row's
  tooltip has it last.
- **Overdue.** After an hour awake without an answer the job turns orange and is counted. A
  last answer that was a failure stays red. Sleep does not count, and the hour starts again
  when the tray does. The HTML report counts no time, so it only says when a slow job last
  answered.
- **Where the last answer lives.** In `state.json`: a refresh reads the file it is about to
  replace. Quitting or reinstalling the tray therefore loses no known failure, and the tray
  takes a kept answer that is newer than its own, so it misses no failure from a file it
  never read. A kept answer whose time is damaged counts as given when the file was generated.
- **Every other exit is an answer.** A job whose tool exits 2 is red, since the tools exit 2
  for definite faults such as a missing output folder. The Runner's exit 2 means it is not
  installed.
- **The state itself** is stale (an orange dot, no count) after an hour awake with nothing
  new collected, or at once when it is over an hour old and refreshing fails. A missing
  file reads as waiting under the same rule. A refresh that was stopped at its limit, or
  refused because another was running, is no failure: the tray says that it brought nothing
  new and tries again.

## Files

| Path | Holds |
| --- | --- |
| `menubar.py` | CLI entry point |
| `layout.json` | tray identity, version, and home-relative paths |
| `src/` | `amt_libs`, `amt_layout`, `amt_bundle`, `amt_install`, `amt_lifecycle`, `amt_switch`, `amt_status`, `amt_collect`, `amt_answers`, `amt_problems`, `amt_runner_entry`, `amt_scrobbler_entry`, `amt_snapshots`, `amt_lock`, `amt_status_html`, `amt_page_words`, `amt_refused`, `amt_set_aside`, `amt_config`, `amt_doctor`, `amt_workflows`, `amt_cli` |
| `tests/`, `test_menubar.py` | unit, Hypothesis property, sample suites, and aggregator |
| `samples/` | format-1 `settings.json`, `state.json`, rendered `status.html`, and `README.md` |
| `app/` | SwiftPM tray app (`ToolboxCore`, `ToolboxLive`, `apple-music-toolbox-menubar`) |
