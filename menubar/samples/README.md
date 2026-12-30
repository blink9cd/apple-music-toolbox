# menubar samples

Hand-verification fixtures for `menubar/`. All paths and
metadata are placeholders (including `~` in `settings.json` and `state.json`, which is a
literal placeholder rather than an expanded home directory); nothing references a real
machine or library.

## Files

| File | Purpose |
| --- | --- |
| `settings.json` | Format-1 tray settings written by `--mode install`. |
| `state.json` | Format-1 unified snapshot of Runner plus all three toolbox jobs (`curation_export`, `backup_check`, and `play_count_baseline`). Curation Export's probe was slow, so it keeps its last answer: `slow` is true and `answered_at` is earlier than `generated_at`. |
| `status.html` | Read-only four-tab HTML status report rendered directly from `state.json` via `amt_status_html.render_html`. |

## Hand verification

Print the tray's version without touching launchd or the filesystem:

```bash
python menubar/menubar.py --mode version
```

Re-render `samples/state.json` and confirm it matches `samples/status.html` byte for byte:

```bash
python -c '
import json, pathlib, sys
root = pathlib.Path("menubar")
sys.path.insert(0, str(root / "src"))
import amt_libs; amt_libs.install()
import amt_status_html
state = json.loads((root / "samples/state.json").read_text(encoding="utf-8"))
rendered = amt_status_html.render_html(state)
expected = (root / "samples/status.html").read_text(encoding="utf-8")
assert rendered == expected, "rendered status.html drifted from samples/status.html"
print("OK: samples/status.html matches amt_status_html.render_html(samples/state.json)")
'
```
