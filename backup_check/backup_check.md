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
| `--format` | `text` | Output format for `check` and `status` modes: `text` (one-line summary) or `json`. |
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

## When the backup drive is not connected

A portable drive spends time unplugged, so that alone is not a fault. `tmutil latestbackup`
then exits `0`, prints nothing on stdout, and says `Failed to mount backup destination` on
stderr, with `Domain=com.apple.backupd.ErrorDomain Code=18`. `backup_check` reads that exact
answer, and no other code, as "backup drive not connected" and judges the age
by the completed backup dates macOS keeps in `/Library/Preferences/com.apple.TimeMachine.plist`
(`SnapshotDates` under each entry of `Destinations`):

| Last recorded backup | Verdict |
| --- | --- |
| Within `--max-backup-age-days` | `0`; the line says the drive is not connected and gives the date and age. |
| Older than that | `1`, naming both the missing drive and the backup's date and age. |
| Unreadable, malformed, never recorded, or implausible (before 2007, or over a day ahead of the clock) | `2`, saying the drive is not connected and why the date could not be read. |

- **Several destinations:** the newest date across all of them counts, because the question
  is how old the most recent backup is, whichever drive holds it. One drive falling behind
  while another stays current is therefore not reported.
- **Time zones:** the preferences hold UTC and `tmutil` names backups in local time. The age
  is computed between exact instants, and the date shown is local, at the offset in force on
  the day of the backup, so a daylight saving change since then does not shift it.
- **Full Disk Access:** without it macOS refuses the preferences file, even though its file
  mode lets everyone read it. The reason then says to grant it.
- **A drive that is attached but cannot be mounted** gives the same `tmutil` answer, so it
  also reads as not connected. The age limit still catches it.
- Any other answer `tmutil` gives without a timestamp stays a `2`. In `json` output,
  `backup_drive_connected` is `false` in the first two cases, and `null` when no latest
  backup was judged.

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
| `2` | Cannot judge or cannot start: non-macOS, invalid arguments, missing or unreadable watched directory, Full Disk Access required for `tmutil latestbackup`, a disconnected backup drive whose last backup date cannot be read, `tmutil` failure or timeout, or missing/stale `status.json` in `status`. |
| `75` | `status` only: asking the runner app (`runner.py locate`) ran out of time, and nothing else is wrong. |
| `130` | Interrupted (Ctrl-C). |

`status` makes every check whatever the others find: the config, the runner, the last check's
age, and what that check found. Its line is the first problem that decides the exit code, `2`
before `1`, and a failed run's line ends with when that run finished, in UTC.

`status --format json` prints every problem as one JSON object, using `status_report`'s
shared status JSON schema. Each non-timeout entry in `reasons` (without `timed_out: true`) has
a `cause`: a topic, and what names the fault. A check writes its problems and their causes to
`status.json` as `problems`, so one that is unchanged from one daily run to the next keeps its
cause. A problem that counts files or folders also has `causes`: for each one counted, the first 16 hex digits of the SHA-256 of its
path, so one that takes another's place shows while the count stays the same. Over 500, only the
count tells (`offloaded: 501 offloaded file(s)`). A backup that is too old is named by its date,
not its age. Only a failed run that left no reasons, as from a check older than this, is named
by its time. `unchecked` lists the topics nothing was learned about: the runner when its lookup
ran late, and in the last check whatever it could not reach. The Apple Music Toolbox tray keeps
an acknowledged problem quiet by both. It sends no one to a terminal, so where the text form
names a command, the JSON's words say what to allow in System Settings or to reinstall the Runner
from the Toolbox app; the causes are the same in both.

Output lines and `status.json` contain only aggregate counts, summary reasons (under
200 characters), and those digests, never individual filenames from watched folders.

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
