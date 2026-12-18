# backup_check samples

A hand run of `backup_check` against a fake `tmutil` and a tiny invented folder, so it
never reaches the real Time Machine daemon or your real music library. It requires macOS
(the tool refuses other platforms before scanning anything), `bash`, and Python 3.12 or
later (no third-party packages are needed).

- `library/` holds two tiny invented files:
  - `track.txt`: a normal local file;
  - `.offloaded.mp3.icloud`: a hidden placeholder representing an iCloud-offloaded file.
- `fake_bin/tmutil` is the fake. Injected through `backup_check.Wiring.run`, it answers
  `isexcluded -X -- <path>` (not excluded), `destinationinfo -X` (one mounted local
  destination named `SampleBackup`), and `latestbackup` (a backup completed today), and
  refuses any other subcommand.

The suite `tests/test_backup_samples.py` runs the command below in `bash` against the fake
with a `PATH` holding no real `tmutil`, and fails if the command, exit code, or output
drifts from this folder.

## Run it

Start it from this `samples/` folder. Because `backup_check.py` always invokes
`/usr/bin/tmutil` directly in production, the sample command injects
`$PWD/fake_bin/tmutil` through `backup_check.Wiring.run`. The guard checks that
`fake_bin/tmutil` is present here before running Python:

```bash
test -x fake_bin/tmutil || echo "run this from the samples folder: fake_bin/tmutil is not here" >&2
test -x fake_bin/tmutil && python -c 'import dataclasses, pathlib, sys; sys.path.insert(0, ".."); import backup_check, bounded_run; fake = str(pathlib.Path("fake_bin/tmutil").resolve()); w = backup_check.real_wiring(); run = lambda a, t: bounded_run.run_bounded([fake, *a[1:]] if a and a[0] == "/usr/bin/tmutil" else a, timeout=t); sys.exit(backup_check.main(["--mode", "check", "--path", "library"], wiring=dataclasses.replace(w, run=run)))'
```

On stdout:

```text
attention: 1 offloaded file(s)
```

The tool exits `1` (attention) because `library/.offloaded.mp3.icloud` is an iCloud Drive
offload placeholder, while Time Machine exclusion, destination, and latest-backup checks
all pass against the fake.
