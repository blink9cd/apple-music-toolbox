# curation_export samples

A hand run of `curation_export` against a fake `osascript`, so it never reaches the real
Music.app and writes the same snapshot on every machine except for `exported_at`. It requires
macOS (the tool refuses other platforms before reading anything), `bash`, and Python 3.12 or
later (no third-party packages are needed).

- `fake_bin/osascript` is the fake. Injected through `curation_export.Wiring.run`, it answers the
  tool's five read-only scripts (`is running`, track count, track curation batch, playlist
  listing, and playlist track IDs) from four invented tracks and three invented playlists, and
  refuses any other script:
  - Track 1 (`Opening Signal`): user-rated `80` and favorited;
  - Track 2 (`Quiet Interlude`): computed rating only (ignored), kept because `Road Trip`
    references it;
  - Track 3 (`Night Drift`): disliked with a user album rating of `60`;
  - Track 4 (`Plain B-Side`): computed rating only and not in any playlist, so it is excluded;
  - `Road Trip` (standard playlist), `Moods` (folder playlist), and `Top Rated` (smart
    playlist inside `Moods`, exported with `rules_exported: false`).

  All track locations use `/music/...` paths; no audio file is read.
- `expected-curation.json` is the snapshot the command below writes. Its `exported_at` field
  is the UTC clock of the run, and the only line a new run differs in.

The suite `tests/test_curation_samples.py` runs the command below in `bash` against the fake
with a `PATH` holding no real `osascript`, and fails if the command, output, or written JSON
drifts from this folder.

## Run it

Start it from this `samples/` folder. Because `music_calls` invokes `/usr/bin/osascript`
directly in production, the sample command injects `$PWD/fake_bin/osascript` through
`curation_export.Wiring.run`. The guard checks that `fake_bin/osascript` is present here before
running Python. Because the tool refuses an `--output` inside a git working tree, the snapshot
is written to a fresh directory under `$TMPDIR` (`/tmp` when unset), and the last line compares
it with `expected-curation.json` without `exported_at`:

```bash
test -x fake_bin/osascript || echo "run this from the samples folder: fake_bin/osascript is not here" >&2
out="$(mktemp -d "${TMPDIR:-/tmp}/curation_export.XXXXXX")/curation.json"
test -x fake_bin/osascript && python -c 'import dataclasses, pathlib, sys; sys.path.insert(0, ".."); import curation_export, bounded_run; fake = str(pathlib.Path("fake_bin/osascript").resolve()); w = curation_export.real_wiring(); run = lambda a, t: bounded_run.run_bounded([fake, *a[1:]] if a and a[0] == "/usr/bin/osascript" else a, timeout=t); sys.exit(curation_export.main(["--mode", "export", "--output", sys.argv[1]], wiring=dataclasses.replace(w, run=run)))' "$out"
test -f "$out" && diff <(grep -v '"exported_at"' expected-curation.json) <(grep -v '"exported_at"' "$out") && echo "matches expected-curation.json except for exported_at"
```

On stdout, from the last line:

```text
matches expected-curation.json except for exported_at
```

On stderr, the progress line and aggregate summary:

```text
tracks 1-4 of 4
library tracks scanned: 4
tracks exported: 3
tracks rated: 1
tracks favorited: 1
tracks disliked: 1
playlists exported: 2
folders exported: 1
smart playlists exported: 1
```

The tool exits `0`, and the snapshot file is written at mode 0600.
