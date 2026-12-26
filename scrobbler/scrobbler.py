"""scrobbler: listensmith's Music.app adapter, the Python half of its command line.

The adapter has two halves. The Swift package under ``app/`` is the app that watches
Music.app and submits each listen to the store; this file is the command line that
manages it. Both read one layout file, ``layout.json`` beside this file, through
`scrob_layout` here and through constants a Swift test holds equal to it there.

The commands are ``version``, ``build``, ``install``, ``uninstall``, ``status``,
``set-aside``, ``put-back``, and ``retry``; what each does is in ``scrobbler.md`` and in the modules under ``src/`` that hold it:
`scrob_bundle` (build and sign), `scrob_agent` (install and uninstall), `scrob_status`
(status and the session check), `scrob_status_json` (status's JSON form), `scrob_refused`
(set-aside, put-back, and retry), `scrob_host`
(the process facts every command reads), and `scrob_layout` (the names and paths);
the generic steps the first three call are signed_app's, a shared library. A
refusal is one ``ERROR:`` line and exit 2; a build, sign, or launchd step that fails, or
any other ``OSError``, is one ``ERROR:`` line and exit 1, never a traceback.

Importing this module puts the private modules, under ``src/``, on ``sys.path``, then
the shared libraries, each at one fixed place directly under the project root, beside
this tool's folder.
signed_app, the shared library of the generic build, sign, and install steps, is one
of them.

Entry point assumptions: run as a script, or imported for `main`.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Final, TypeAlias

#: The private modules' folder, beside this file.
SRC_DIR: Final = Path(__file__).resolve().parent / "src"
sys.path.insert(0, str(SRC_DIR))
# The shared libraries, each at one fixed place: directly under the project root, which
# is this file's grandparent. Deliberately not a search up the ancestors: that would
# also put any same-named folder above the checkout on sys.path, and whatever it holds
# would be imported in place of the real module. See stdio_utf8/stdio_utf8.md, "How this
# project's tools import it". swift_gate's signing reader lives in that tool's private
# src/; signed_app's front module, which puts its own src/ on sys.path, and the rest
# at the top of their own folders.
sys.path += [
    str(Path(__file__).resolve().parents[1] / folder)
    for folder in (
        "stdio_utf8",
        "help_formatter",
        "bounded_run",
        "launchd_agent",
        "status_report",
        "swift_gate/src",
        "signed_app",
    )
]

import help_formatter  # noqa: E402 - import follows the sys.path bootstrap above
import launchd_agent  # noqa: E402 - import follows the sys.path bootstrap above

# Ahead of the scrob_ modules, which import the steps it puts on sys.path.
import signed_app  # noqa: E402, F401 - puts signed_app's src/ on sys.path
import scrob_agent  # noqa: E402 - import follows the sys.path bootstrap above
import scrob_bundle  # noqa: E402 - import follows the sys.path bootstrap above
import scrob_host  # noqa: E402 - import follows the sys.path bootstrap above
import scrob_layout  # noqa: E402 - import follows the sys.path bootstrap above
import scrob_refused  # noqa: E402 - import follows the sys.path bootstrap above
import scrob_status  # noqa: E402 - import follows the sys.path bootstrap above
import scrob_status_json  # noqa: E402 - import follows the sys.path bootstrap above
import stdio_utf8  # noqa: E402 - import follows the sys.path bootstrap above

#: The layout file every command reads; a test points it elsewhere.
LAYOUT_FILE: Path = scrob_layout.LAYOUT_FILE
#: A step that failed: a build, a signature, or launchd.
EXIT_FAILED: Final = 1
#: A command that could not run, as argparse's usage errors also exit.
EXIT_CANNOT: Final = 2
#: Every parser's epilog: what the tool needs.
_EPILOG: Final = (
    "Prerequisites: the Python release requires-python names in the project's "
    "pyproject.toml, and macOS 14 or later. build and install need the Swift toolchain "
    "and codesign (plus Inkscape on PATH, through $INKSCAPE, or as the macOS app only "
    "when icon/AppIcon.icns is absent or being regenerated); "
    "build --sign and install need a signing identity in the signing "
    "setting file layout.json names, outside every checkout. Run install from the "
    "repository's main checkout, never a linked worktree; see scrobbler.md."
)
#: The failures that end a command with exit 1, and the refusals that end it with 2.
#: OSError is a failure too: any the commands do not turn into one of their own (an
#: uninstall's plist that cannot be removed, say) is still one ERROR line, not a traceback.
_FAILURES: Final = (scrob_bundle.BuildFailed, launchd_agent.LaunchdError, OSError)
_REFUSALS: Final = (
    scrob_bundle.Refused,
    scrob_layout.LayoutError,
    scrob_refused.BadEntry,
)
#: How a command gets its host: built only when the command needs one.
HostSource = Callable[[], scrob_host.Host]
#: A command's handler: the parsed arguments and the host source in, the exit code out.
Handler = Callable[[argparse.Namespace, HostSource], int]


def real_host() -> scrob_host.Host:  # pragma: no cover - the real host seam
    """This process's host, with this file as the entry script.

    Its fstab is the one `scrob_agent` routes a live install from.
    """
    return scrob_host.real_host(Path(__file__).resolve(), fstab=scrob_agent.LIVE_FSTAB)


def run_version(_args: argparse.Namespace, _host: HostSource) -> int:
    """Print the layout's version."""
    print(scrob_layout.load_layout(LAYOUT_FILE).version)
    return 0


def run_build(args: argparse.Namespace, host: HostSource) -> int:
    """Build the bundle into --out, signed and verified with --sign."""
    layout = scrob_layout.load_layout(LAYOUT_FILE)
    return scrob_bundle.run_build(host(), layout, args.out, sign=args.sign)


def run_install(_args: argparse.Namespace, host: HostSource) -> int:
    """Build, sign, and install the app and its agent, confirmed started."""
    return scrob_agent.install(host(), scrob_layout.load_layout(LAYOUT_FILE))


def run_uninstall(_args: argparse.Namespace, host: HostSource) -> int:
    """Unload the agent; keep the app and its data."""
    scrob_agent.uninstall(host(), scrob_layout.load_layout(LAYOUT_FILE))
    return 0


def run_status(args: argparse.Namespace, host: HostSource) -> int:
    """Print the health report, as text or one JSON object, and exit by it.

    With --session-check, print the session lines instead and exit 0.
    """
    built = host()
    if args.session_check:
        for line in _session_lines(built):
            print(line, file=built.out)
        return 0
    layout = scrob_layout.load_layout(LAYOUT_FILE)
    budget_s = scrob_status.JSON_BUDGET_S if args.json else None
    report = scrob_status.gather_status(built, layout, budget_s=budget_s)
    if args.json:
        print(json.dumps(scrob_status_json.report_json(report)), file=built.out)
        return report.exit_code
    for line in scrob_status.format_lines(report):
        print(line, file=built.out)
    return report.exit_code


def _run_move(args: argparse.Namespace, host: HostSource, *, back: bool) -> int:
    """Move refused records aside, or `back`, and print what moved as one JSON object."""
    built = host()
    paths = scrob_layout.load_layout(LAYOUT_FILE).paths(built.home)
    source, target = paths.refused_dir, paths.set_aside_dir
    if back:
        source, target = target, source
    done = scrob_refused.move(source, target, args.entry)
    made = {
        "moved": list(done.moved),
        "failed": [{"filename": name, "error": why} for name, why in done.failed],
        "set_aside_count": len(scrob_refused.records(paths.set_aside_dir)),
    }
    print(json.dumps(made), file=built.out)
    return EXIT_FAILED if done.failed else 0


def run_set_aside(args: argparse.Namespace, host: HostSource) -> int:
    """Move refused records out of the folder the app counts."""
    return _run_move(args, host, back=False)


def run_put_back(args: argparse.Namespace, host: HostSource) -> int:
    """Move records set aside back into the refused folder."""
    return _run_move(args, host, back=True)


def run_retry(args: argparse.Namespace, host: HostSource) -> int:
    """Move refused records back into the queue without overwriting queued files."""
    built = host()
    paths = scrob_layout.load_layout(LAYOUT_FILE).paths(built.home)
    done = scrob_refused.retry(paths.refused_dir, paths.queue_dir, args.entry)
    made = {
        "retried": list(done.moved),
        "failed": [{"filename": name, "error": why} for name, why in done.failed],
    }
    print(json.dumps(made), file=built.out)
    return EXIT_FAILED if done.failed else 0


def _session_lines(host: scrob_host.Host) -> list[str]:
    """The session lines; a layout the tool cannot trust is one line, never an exit 2.

    The line names no path, since the layout error's text may hold one under the home.
    """
    try:
        layout = scrob_layout.load_layout(LAYOUT_FILE)
    except scrob_layout.LayoutError:
        return [
            f"{scrob_status.STEM}: session check failed -- the layout file cannot be "
            f"trusted; details: {scrob_status.DETAILS}"
        ]
    return scrob_status.session_lines(host, layout)


#: The subcommand table the helpers below add to.
_Commands: TypeAlias = "argparse._SubParsersAction[stdio_utf8.EscapingArgumentParser]"


def _subparser(
    commands: _Commands,
    name: str,
    summary: str,
    handler: Handler,
) -> argparse.ArgumentParser:
    """One subcommand and its handler."""
    parser: argparse.ArgumentParser = commands.add_parser(
        name,
        help=summary,
        description=summary,
        epilog=_EPILOG,
        formatter_class=help_formatter.UnsetHidingFormatter,
    )
    parser.set_defaults(handler=handler)
    return parser


def _add_move_parsers(commands: _Commands) -> None:
    """The three commands that move refused records, each given one record or all."""
    for name, summary, handler in (
        (
            "set-aside",
            "move refused plays out of the count; delete none",
            run_set_aside,
        ),
        ("put-back", "move plays set aside back among the refused", run_put_back),
        ("retry", "move refused plays back into the queue to try again", run_retry),
    ):
        which = _subparser(commands, name, summary, handler)
        chosen = which.add_mutually_exclusive_group(required=True)
        chosen.add_argument(
            "--entry", metavar="NAME", help="the one record to move, by its file name"
        )
        chosen.add_argument("--all", action="store_true", help="move every record")


def build_parser(prog: str | None = None) -> argparse.ArgumentParser:
    """The command line, named `prog` (argv[0]'s file name when None)."""
    parser = stdio_utf8.EscapingArgumentParser(
        prog=prog,
        description="listensmith's Music.app adapter: manage the scrobbler app.",
        epilog=_EPILOG,
        formatter_class=help_formatter.UnsetHidingFormatter,
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    _subparser(commands, "version", "print the scrobbler's version", run_version)
    build = _subparser(
        commands, "build", "build the app bundle, and with --sign sign it", run_build
    )
    build.add_argument(
        "--out",
        type=Path,
        required=True,
        metavar="DIR",
        help="folder to assemble the bundle in; it must not already hold one",
    )
    build.add_argument(
        "--sign",
        action="store_true",
        help="sign the bundle with the configured identity, then verify it",
    )
    _subparser(
        commands,
        "install",
        "build, sign, and install the app and its LaunchAgent",
        run_install,
    )
    _subparser(
        commands,
        "uninstall",
        "unload the LaunchAgent; keep the app, queue, state and config",
        run_uninstall,
    )
    status = _subparser(commands, "status", "report the scrobbler's health", run_status)
    # One form is for a person and one for a program, so argparse refuses the pair.
    forms = status.add_mutually_exclusive_group()
    forms.add_argument(
        "--session-check",
        action="store_true",
        help="print one line per problem and nothing when healthy; always exit 0",
    )
    forms.add_argument(
        "--json",
        action="store_true",
        help="print the health as one JSON object, for a program; same exit codes",
    )
    _add_move_parsers(commands)
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    prog: str | None = None,
    host: scrob_host.Host | None = None,
) -> int:
    """Run one command and return its exit code; `host` replaces this process's."""
    stdio_utf8.force_utf8_streams(sys.stdout, sys.stderr)
    args = build_parser(prog).parse_args(argv)
    built: list[scrob_host.Host] = []

    def source() -> scrob_host.Host:
        # Each command asks once; the host is kept so a failure prints on its stream.
        built.append(host if host is not None else real_host())
        return built[-1]

    try:
        code: int = args.handler(args, source)
    except _REFUSALS as error:
        return _report(error, host, built, EXIT_CANNOT)
    except _FAILURES as error:
        return _report(error, host, built, EXIT_FAILED)
    except scrob_refused.MoveInProgress as error:
        return _report(error, host, built, launchd_agent.EXIT_TIMED_OUT)
    return code


def _report(
    error: Exception,
    given: scrob_host.Host | None,
    built: list[scrob_host.Host],
    code: int,
) -> int:
    """Print `error` as one ERROR line on the host's stderr, and return `code`.

    A host given to `main`, or one already built, owns the stream; a command that failed
    before building the real host writes to this process's stderr, as that host would.
    """
    hosts = [*built, *([given] if given is not None else [])]
    print(f"ERROR: {error}", file=hosts[0].err if hosts else sys.stderr)
    return code


if __name__ == "__main__":  # pragma: no cover - the CLI entry point; main() is tested
    sys.exit(main())
