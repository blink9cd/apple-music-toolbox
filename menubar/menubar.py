#!/usr/bin/env python3
"""menubar: command line for the Apple Music Toolbox menu-bar tray.

Supported modes are ``version``, ``build``, ``install``, ``uninstall``, ``status``,
``enable``, ``disable``, ``switch``, ``kickstart``, ``refresh``, ``refused-list``,
``refused-retry``, ``refused-set-aside``, ``refused-put-back``, ``config-get``,
``config-set``, ``run-workflow``, ``doctor``, ``manage-component``,
``repair-settings``, and ``fix-token-permissions``; see ``menubar.md`` and
``src/amt_*.py`` for details.

Importing this module puts ``src/`` and the shared libraries (through `amt_libs.install`)
on ``sys.path``, so it runs from any working directory with no install step.

Entry point assumptions: run as a script, or imported for `main` and `build_parser` by
the test suite.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Final

#: This tool's private modules.
SRC_DIR: Final = Path(__file__).resolve().parent / "src"
sys.path.insert(0, str(SRC_DIR))

import amt_libs  # noqa: E402 - after the bootstrap above

amt_libs.install()
import signed_app  # noqa: E402, F401 - puts signed_app's src/ and libraries on sys.path
import amt_cli  # noqa: E402 - on sys.path once amt_libs.install has run
import amt_config  # noqa: E402 - as above
import amt_install  # noqa: E402 - as above
import amt_lifecycle  # noqa: E402 - as above
import amt_workflows  # noqa: E402 - as above
import app_host  # noqa: E402 - as above
import help_formatter  # noqa: E402 - as above
import stdio_utf8  # noqa: E402 - as above

#: Supported CLI modes.
MODES: Final = (
    "version",
    "build",
    "install",
    "uninstall",
    "status",
    "enable",
    "disable",
    "switch",
    "kickstart",
    "refresh",
    "refused-list",
    "refused-retry",
    "refused-set-aside",
    "refused-put-back",
    "config-get",
    "config-set",
    "run-workflow",
    "doctor",
    "manage-component",
    "repair-settings",
    "fix-token-permissions",
)
#: Supported config target names for `--mode config-get` and `--mode config-set`.
CONFIG_TARGETS: Final = amt_config.TARGETS
#: Supported workflow names for `--mode run-workflow`.
WORKFLOWS: Final = amt_workflows.WORKFLOWS
#: Supported components and actions for `--mode manage-component`.
LIFECYCLE_TARGETS: Final = amt_lifecycle.LIFECYCLE_TARGETS
LIFECYCLE_ACTIONS: Final = amt_lifecycle.LIFECYCLE_ACTIONS
#: Supported output formats for `--mode status`.
FORMATS: Final = ("table", "json")
#: Supported target states for `--mode switch`.
STATES: Final = ("on", "off")
#: This file, resolved: the entry script the host names and the settings record.
ENTRY_SCRIPT: Final = Path(__file__).resolve()
#: The interpreter `install` and `refresh` use by default: as launched, never resolved.
INTERPRETER: Final = sys.executable
#: Epilog printed in `--help`, documenting prerequisites, run order, and exit codes.
EPILOG: Final = (
    "Prerequisites: Python >=3.12 (see pyproject.toml) and macOS 14 or later. "
    "build and install need the Swift toolchain (and Inkscape only when regenerating "
    "AppIcon.icns or when the pre-rendered sibling file is absent); "
    "build --sign (the default) and install also need codesign and a signing identity "
    "in ~/.config/swift_gate/signing.toml, outside every checkout. "
    "Run order: build (optional, to verify compilation), then install from the main "
    "checkout, never a linked worktree, with the interpreter the tray commands should "
    "run under; run refresh to generate state.json and status.html on demand. "
    "switch toggles only the four declared toolbox jobs; kickstart triggers only "
    "curation_export, backup_check, or play_count_baseline through launchctl. "
    "Exit codes: 0 done or, for status, healthy/off; 1 build, sign, launchd, kickstart, "
    "or filesystem failure, or, for status, needs attention; 2 usage error or refused, "
    "or, for status, cannot judge (including not installed); for switch, enable, and "
    "disable, 0 switched and 2 could not; 75 try again: for status, kickstart, "
    "refused-retry, refused-set-aside, and refused-put-back, a command only ran out of "
    "time, and for refresh, another refresh is running; version always exits 0."
)


def real_host() -> app_host.Host:  # pragma: only-on posix
    """Build this process's host with `ENTRY_SCRIPT` and `amt_install.LIVE_FSTAB`."""
    return app_host.real_host(ENTRY_SCRIPT, fstab=amt_install.LIVE_FSTAB)


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser; every argument is a named option."""
    parser = argparse.ArgumentParser(
        description=(
            "Build, install, inspect, refresh, and control the Apple Music Toolbox "
            "menu-bar tray."
        ),
        epilog=EPILOG,
        formatter_class=help_formatter.UnsetHidingFormatter,
    )
    parser.add_argument("--mode", required=True, choices=MODES, help="what to do")
    parser.add_argument(
        "--agent",
        default=None,
        metavar="LABEL",
        help="for --mode switch or --mode kickstart: allowlisted job LaunchAgent label",
    )
    parser.add_argument(
        "--state",
        choices=STATES,
        default=None,
        help="for --mode switch: required target state (on or off)",
    )
    parser.add_argument(
        "--format",
        choices=FORMATS,
        default="table",
        help="for --mode status: text lines or one JSON object",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        metavar="DIR",
        help="for --mode build: output directory for the assembled .app bundle",
    )
    parser.add_argument(
        "--sign",
        action=argparse.BooleanOptionalAction,
        default=None,
        help=(
            "for --mode build: sign and verify the bundle (signed by default; pass "
            "--no-sign to skip)"
        ),
    )
    parser.add_argument(
        "--portable-formula",
        default=None,
        metavar="FORMULA",
        help=(
            "for --mode build: emit portable homebrew-runtime.json resolving FORMULA "
            "at runtime"
        ),
    )
    parser.add_argument(
        "--secure-timestamp",
        action="store_true",
        default=None,
        help="for --mode build: sign with a Developer ID secure timestamp (--timestamp)",
    )
    parser.add_argument(
        "--notarize-profile",
        default=None,
        metavar="PROFILE",
        help=(
            "for --mode build: notarize, staple, verify, and zip the signed bundle "
            "using Keychain profile PROFILE (requires signing and --secure-timestamp)"
        ),
    )
    parser.add_argument(
        "--signing-config",
        default=None,
        metavar="FILE",
        help=(
            "for --mode build: the signing setting naming this build's codesign "
            "identity, outside every checkout; unset means "
            "~/.config/swift_gate/signing.toml (needs a signed build)"
        ),
    )
    parser.add_argument(
        "--python",
        default=None,
        metavar="PATH",
        help=(
            "for install, refresh, run-workflow, manage-component, or repair-settings: "
            "absolute Python interpreter path; if omitted, uses the running interpreter"
        ),
    )
    parser.add_argument(
        "--state-dir",
        type=Path,
        default=None,
        metavar="DIR",
        help=(
            "for --mode refresh: directory where state.json and status.html are written; "
            "if omitted, uses the layout data directory"
        ),
    )
    parser.add_argument(
        "--entry",
        default=None,
        metavar="FILENAME",
        help=(
            "for --mode refused-retry, refused-set-aside, or refused-put-back: the one "
            "play's .json filename"
        ),
    )
    parser.add_argument(
        "--all",
        action="store_true",
        default=None,
        help=(
            "for --mode refused-retry, refused-set-aside, or refused-put-back: every play"
        ),
    )
    parser.add_argument(
        "--target",
        choices=CONFIG_TARGETS,
        default=None,
        help=(
            "for --mode config-get or --mode config-set: backup_check, "
            "curation_export, play_count_baseline, or scrobbler"
        ),
    )
    parser.add_argument(
        "--config-json",
        default=None,
        metavar="JSON",
        help="for --mode config-set: JSON object of settings to validate and write atomically",
    )
    parser.add_argument(
        "--workflow",
        choices=WORKFLOWS,
        default=None,
        help="for --mode run-workflow: sibling workflow to execute",
    )
    parser.add_argument(
        "--workflow-args",
        default=None,
        metavar="JSON",
        help="for --mode run-workflow: JSON object of validated workflow arguments",
    )
    parser.add_argument(
        "--component",
        choices=LIFECYCLE_TARGETS,
        default=None,
        help="for --mode manage-component: allowlisted toolbox component",
    )
    parser.add_argument(
        "--action",
        choices=LIFECYCLE_ACTIONS,
        default=None,
        help=(
            "for --mode manage-component: install, reinstall, uninstall, or "
            "retire-legacy"
        ),
    )
    return parser


def main(
    argv: Sequence[str] | None = None, *, host: app_host.Host | None = None
) -> int:
    """Run one CLI mode and return its exit code; `host` replaces the real host."""
    stdio_utf8.force_utf8_streams(sys.stdout, sys.stderr)
    args = build_parser().parse_args(argv)
    return amt_cli.run_args(
        args,
        host=host,
        default_host=real_host,
        interpreter=INTERPRETER,
        out=sys.stdout,
    )


if __name__ == "__main__":  # pragma: no cover - the CLI entry point; main() is tested
    sys.exit(main(sys.argv[1:]))
