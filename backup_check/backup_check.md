# backup_check.py

Check watched music folders for iCloud Drive offloaded files (`SF_DATALESS` and
`.<name>.icloud` placeholders), Time Machine exclusions, configured Time Machine
destinations, and optional Time Machine backup recency. Read-only and
Music.app-free: it never launches Music.app, never opens any file inside a watched
folder, and never triggers iCloud Drive downloads or evictions. macOS only.

## Why it exists

iCloud Drive syncs folders rather than backing them up: a deletion propagates to every
copy. Time Machine backs up an iCloud Drive folder to an external drive only for files
currently downloaded on this Mac. If macOS evicts files to save disk space, if a folder
becomes excluded from Time Machine, or if external Time Machine backups stop finishing,
files stop being backed up with no persistent warning. `backup_check` runs daily through
`Apple Music Toolbox Runner.app`, records a compact verdict in `status.json`, and reports
health to callers such as `menubar` via `--mode status`.

## Modes and options

```text
backup_check.py --mode {check,install,uninstall,status} [options]
```

| Option | Default | Description |
| --- | --- | --- |
| `--mode` | `check` | Operation to run: `check`, `install`, `uninstall`, or `status`. |
| `--path DIR` | none | Watched directory to scan for offloaded files and Time Machine exclusion (repeatable; `check` or `install` mode). |
| `--use-config` | `false` | In `check` mode, load watched directories and `--max-backup-age-days` from `config.json` (mutually exclusive with `--path`). |
| `--max-backup-age-days N` | `7` | Maximum age in days of the latest Time Machine backup before reporting attention (`0` skips `tmutil latestbackup`). |
| `--format` | `text` | Output format for `check` mode: `text` (one-line summary) or `json`. |
| `--record-status` | `false` | In `check` mode, atomically write the check verdict (`0600`) to `status.json` for `--mode status` (written for exit `0`, `1`, and `2`). |
| `--max-status-age-days D` | `2` | Maximum age in days of `status.json` before `--mode status` reports stale (`install` mode). |
| `--hour H` | `7` | Local hour (`0`-`23`) for the daily LaunchAgent (`install` mode). |
| `--minute M` | `30` | Local minute (`0`-`59`) for the daily LaunchAgent (`install` mode). |
| `--remove-config` | `false` | In `uninstall` mode, also delete the saved `config.json` and `status.json` files. |

## Full Disk Access and `--max-backup-age-days 0`

- `tmutil isexcluded -X` and `tmutil destinationinfo -X` do not require Full Disk Access.
- `tmutil latestbackup` requires Full Disk Access on modern macOS. When
  `--max-backup-age-days` is greater than `0` and Full Disk Access is missing,
  `backup_check` exits `2` (`cannot judge`) with a message naming Full Disk Access and the
  `--max-backup-age-days 0` opt-out.
- For scheduled runs, grant Full Disk Access once to `Apple Music Toolbox Runner.app`
  under System Settings > Privacy & Security > Full Disk Access. The LaunchAgent writes
  `status.json` (`0600`) so `--mode status` called by `menubar` or other callers never needs Full Disk
  Access.
- To skip `tmutil latestbackup` altogether (checking only iCloud offloads, Time Machine
  exclusion, and configured destinations), pass `--max-backup-age-days 0` to `--mode check`
  or `--mode install`.

## Prerequisites and scheduled activation

- **macOS** with Python 3.12 or later (zero third-party runtime dependencies).
- **Activating the daily LaunchAgent (`local.music-backup-check.daily`):**
  1. Add `"backup_check/backup_check.py"` to the `"scripts"` array in `runner/allowlist.json` (if not already present), then re-seal the signed runner so its allowlist includes `backup_check.py`:

     ```bash
     python runner/runner.py install
     ```

  2. Grant Full Disk Access to `Apple Music Toolbox Runner.app` if you want
     `tmutil latestbackup` age checks (or pass `--max-backup-age-days 0` below).
  3. Install the daily schedule pointing at your music folder(s):

     ```bash
     python backup_check/backup_check.py \
       --mode install --path "$HOME/Library/Mobile Documents/com~apple~CloudDocs/Music"
     ```

  4. Check health:

     ```bash
     python backup_check/backup_check.py --mode status
     ```

  Configuration and recorded status are stored as `config.json` and `status.json` inside
  the per-user Application Support folder for `apple_music_toolbox` (`backup_check`
  subdirectory, mode `0600` inside a `0700` directory).

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Healthy, installed, or uninstalled. |
| `1` | Needs attention: offloaded files present, watched folder excluded from Time Machine, no Time Machine destination configured, latest backup older than `--max-backup-age-days`, or runner allowlist mismatch in `status`. |
| `2` | Cannot judge or cannot start: non-macOS, invalid arguments, missing or unreadable watched directory, Full Disk Access required for `tmutil latestbackup`, `tmutil` failure or timeout, or missing/stale `status.json` in `status`. |
| `130` | Interrupted (Ctrl-C). |

Output lines and `status.json` contain only aggregate counts and summary reasons (under
200 characters), never individual filenames from watched folders.

## Tests and hand verification

Run the full suite (all unit, property, sample, and CLI tests use fakes and never contact
real `tmutil` or `launchctl`):

```bash
python backup_check/test_backup_check.py -v
```

For an opt-in live read-only check against real `tmutil` on a fresh temporary directory
(with `--max-backup-age-days 0`, never touching your music library or iCloud Drive):

```bash
BACKUP_CHECK_LIVE=1 python backup_check/test_backup_check.py -v
```

See `samples/README.md` for a runnable hand-verification example using
`samples/fake_bin/tmutil` against `samples/library/`.
