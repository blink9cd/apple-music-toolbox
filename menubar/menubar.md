# Apple Music Toolbox tray

The macOS menu-bar tray for `apple-music-toolbox`: monitors and controls all three
toolbox background jobs (`scrobbler`, `curation_export`, and `backup_check`) plus the
signed `Apple Music Toolbox Runner.app` from one menu-bar icon and a script-free four-tab
in-app status window. Shared build, install, status, and switch logic lives in the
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
| `--mode` | required | What to do: `version`, `build`, `install`, `uninstall`, `status`, `enable`, `disable`, `switch`, `kickstart`, or `refresh`. |
| `--agent LABEL` | none | For `switch` or `kickstart`, required: allowlisted job LaunchAgent label. |
| `--state` | none | For `switch`, required: target state, `on` or `off`. |
| `--format` | `table` | For `status`: `table` (text lines) or `json` (one JSON object). |
| `--out-dir DIR` | none | For `build`, required: output directory for the assembled `.app` bundle. |
| `--sign`, `--no-sign` | signed | For `build`: sign and verify the bundle with the configured identity (pass `--no-sign` to skip). |
| `--python PATH` | running interpreter | For `install` or `refresh`: absolute Python interpreter path. |
| `--state-dir DIR` | layout `data_dir` | For `refresh`: output directory for `state.json`, `status.html`, and `status-build.json`. |

An option paired with a mode it does not belong to prints one `ERROR:` line on stderr
and exits 2.

| Mode | Does | Exit |
| --- | --- | --- |
| `version` | Prints `layout.json`'s version. | 0 |
| `build` | Compiles the SwiftPM app package, copies the pre-rendered `AppIcon.icns` (or renders it from `../runner/icon/` when absent), and assembles `Apple Music Toolbox.app` in `--out-dir`; signs and verifies unless `--no-sign` is passed. | 0, 1, or 2 |
| `install` | Refuses a linked git worktree, a non-absolute interpreter path, a missing signing config, or a symlinked `settings.json` before any write; then builds, signs, swaps into `~/Applications`, writes `settings.json` (mode 0600, atomically), and loads the LaunchAgent. | 0, 1, or 2 |
| `uninstall` | Unloads the tray LaunchAgent and removes its plist; keeps the app bundle and settings. | 0, 1, or 2 |
| `status` | Checks the tray switch, LaunchAgent, signed bundle, legacy copy, `settings.json`, and latest `state.json` summary. | 0, 1, or 2 |
| `enable`, `disable` | Switches the tray's own LaunchAgent on or off (Start at login). | 0 or 2 |
| `switch` | Switches one allowlisted toolbox job (`local.listensmith.scrobbler`, `local.music-curation-export.daily`, or `local.music-backup-check.daily`) on or off in launchd's override table and reads it back. | 0 or 2 |
| `kickstart` | Triggers an installed scheduled job (`local.music-curation-export.daily` or `local.music-backup-check.daily`) via `launchctl kickstart` (30 s timeout) so Runner TCC grants are preserved. | 0, 1, or 2 |
| `refresh` | Collects Runner and all three jobs via bounded 15 s CLI calls and documented JSON files, then atomically writes `state.json`, four-tab `status.html`, and `status-build.json` at mode 0600. | 0, 1, or 2 |

## Layout and contracts

`layout.json` declares the kit's base keys plus `app_dir` (`Applications`) and three
job-label extras:

- `scrobbler_label`: `local.listensmith.scrobbler`
- `curation_label`: `local.music-curation-export.daily`
- `backup_label`: `local.music-backup-check.daily`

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
renders `status.html` with four CSS-only radio tabs (`Overview`, `Scrobbler`,
`Curation Export`, `Backup Check`) protected by `default-src 'none'` CSP and a SHA-256
style hash.

## Files

| Path | Holds |
| --- | --- |
| `menubar.py` | CLI entry point |
| `layout.json` | tray identity, version, and home-relative paths |
| `src/` | `amt_libs`, `amt_layout`, `amt_bundle`, `amt_install`, `amt_switch`, `amt_status`, `amt_collect`, `amt_status_html`, `amt_cli` |
| `tests/`, `test_menubar.py` | unit, Hypothesis property, sample suites, and aggregator |
| `samples/` | format-1 `settings.json`, `state.json`, rendered `status.html`, and `README.md` |
| `app/` | SwiftPM tray app (`ToolboxCore`, `ToolboxLive`, `apple-music-toolbox-menubar`) |
