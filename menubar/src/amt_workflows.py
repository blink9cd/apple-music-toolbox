"""One-click workflow execution for the Apple Music Toolbox GUI.

Runs validated sibling workflows (`tag_refresh`, `library_audit`, `phone_audit`,
`play_count_baseline` with optional `listensmith` auto-import, `backup_check`,
`curation_export`, and `album_stats`) through `Host.run` with explicit timeouts.
Preflight doctor checks live in `amt_doctor` and are re-exported here for callers.

Entry point assumptions: imported after `amt_libs.install` has placed `menubar_kit` and
`signed_app` on `sys.path`.
"""

from __future__ import annotations

import math
import os
import shutil
import stat
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Final

import amt_doctor
import amt_layout
from app_host import Host

#: Re-exported for existing callers/tests importing `amt_workflows.run_doctor`.
run_doctor = amt_doctor.run_doctor

#: Supported workflow names for `--mode run-workflow`.
WORKFLOWS: Final = (
    "tag_refresh",
    "library_audit",
    "phone_audit",
    "play_count_baseline",
    "backup_check",
    "curation_export",
    "album_stats",
)
#: Supported report formats for `library_audit` and `phone_audit`.
REPORT_FORMATS: Final = ("text", "json", "html")
#: Supported formats for ad-hoc `backup_check`.
BACKUP_FORMATS: Final = ("text", "json")
#: Subprocess timeout for interactive workflow runs (10 minutes).
WORKFLOW_TIMEOUT_S: Final = 600.0
#: Subprocess timeout for `listensmith store import` (2 minutes).
IMPORT_TIMEOUT_S: Final = 120.0
#: Maximum characters retained in structured stdout/stderr snippets.
OUTPUT_CHAR_LIMIT: Final = 16_384

#: Injectable binary locator matching `shutil.which`.
Which = Callable[[str], str | None]


class WorkflowError(Exception):
    """Raised when a workflow name or structured argument payload is invalid."""


def _validate_abs_path(value: object, *, name: str) -> str:
    """Validate that `value` is a non-empty absolute path without control characters."""
    if not isinstance(value, str) or not value.strip() or value == ".":
        raise WorkflowError(f"{name} must be a non-empty absolute path")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise WorkflowError(f"{name} must not contain control characters")
    if not Path(value).is_absolute():
        raise WorkflowError(f"{name} must be an absolute path")
    return value


def _validate_optional_abs_path(value: object, *, name: str) -> str | None:
    """Validate an optional absolute path (None or empty string returns None)."""
    if value is None or value == "":
        return None
    return _validate_abs_path(value, name=name)


def _validate_path_list(value: object, *, name: str) -> list[str]:
    """Validate an optional list of absolute paths."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise WorkflowError(f"{name} must be a list of paths")
    return [_validate_abs_path(item, name=name) for item in value]


def _validate_bool(value: object, *, name: str) -> bool:
    """Validate an optional boolean flag (default False when absent)."""
    if value is None:
        return False
    if not isinstance(value, bool):
        raise WorkflowError(f"{name} must be a boolean")
    return value


def _validate_int(
    value: object, *, name: str, minimum: int, maximum: int | None = None
) -> int:
    """Validate a plain integer within bounds (rejects `bool`)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise WorkflowError(f"{name} must be an integer")
    if value < minimum or (maximum is not None and value > maximum):
        raise WorkflowError(f"{name} is out of range: {value}")
    return value


def _validate_plain_text(value: object, *, name: str) -> str:
    """Validate a non-empty string with no control characters."""
    if not isinstance(value, str) or not value.strip():
        raise WorkflowError(f"{name} must be a non-empty string")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise WorkflowError(f"{name} must not contain control characters")
    return value


def _build_tag_refresh_argv(
    python: str, script: Path, args: Mapping[str, object]
) -> list[str]:
    """Validate `tag_refresh` arguments and build its argv."""
    whole = _validate_bool(args.get("whole_library"), name="whole_library")
    dry_run = _validate_bool(args.get("dry_run"), name="dry_run")
    albums = _validate_path_list(args.get("albums"), name="albums")
    tracks = _validate_path_list(args.get("tracks"), name="tracks")
    tracks_from = _validate_optional_abs_path(
        args.get("tracks_from"), name="tracks_from"
    )
    missing_list = _validate_optional_abs_path(
        args.get("missing_list"), name="missing_list"
    )
    remaining_list = _validate_optional_abs_path(
        args.get("remaining_list"), name="remaining_list"
    )
    raw_batch = args.get("batch_size")
    batch_size = (
        _validate_int(raw_batch, name="batch_size", minimum=1)
        if raw_batch is not None
        else None
    )
    has_explicit = bool(albums or tracks or tracks_from)
    if whole and has_explicit:
        raise WorkflowError("whole_library cannot be combined with explicit paths")
    if not whole and not has_explicit:
        raise WorkflowError(
            "select whole_library or at least one album, track, or list"
        )
    if whole and (missing_list is not None or remaining_list is not None):
        raise WorkflowError("missing_list and remaining_list apply to explicit mode")
    if not whole and batch_size is not None:
        raise WorkflowError("batch_size applies only with whole_library")
    argv = [python, str(script)]
    if whole:
        argv.append("--whole-library")
        if batch_size is not None:
            argv.extend(["--batch-size", str(batch_size)])
    for album in albums:
        argv.extend(["--album", album])
    for track in tracks:
        argv.extend(["--track", track])
    if tracks_from is not None:
        argv.extend(["--tracks-from", tracks_from])
    if missing_list is not None:
        argv.extend(["--missing-list", missing_list])
    if remaining_list is not None:
        argv.extend(["--remaining-list", remaining_list])
    if dry_run:
        argv.append("--dry-run")
    return argv


def _build_audit_argv(
    python: str,
    script: Path,
    args: Mapping[str, object],
    *,
    is_library: bool,
) -> tuple[list[str], str | None]:
    """Validate `library_audit` or `phone_audit` arguments and build `(argv, report)`."""
    argv = [python, str(script)]
    if is_library:
        argv.extend(
            ["--library", _validate_abs_path(args.get("library"), name="library")]
        )
    raw_fmt = args.get("format", "text")
    if not isinstance(raw_fmt, str) or raw_fmt not in REPORT_FORMATS:
        raise WorkflowError(f"format must be one of {', '.join(REPORT_FORMATS)}")
    argv.extend(["--format", raw_fmt])
    report = _validate_optional_abs_path(args.get("report"), name="report")
    if raw_fmt == "html" and report is None:
        raise WorkflowError("format 'html' requires a report file path")
    if report is not None:
        argv.extend(["--report", report])
    if is_library:
        if _validate_bool(args.get("decode"), name="decode"):
            argv.append("--decode")
    else:
        raw_udid = args.get("udid")
        if raw_udid is not None and raw_udid != "":
            if (
                not isinstance(raw_udid, str)
                or raw_udid.startswith("-")
                or any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_udid)
            ):
                raise WorkflowError("udid must be a valid device identifier")
            argv.extend(["--udid", raw_udid])
    return argv, report


def _build_backup_check_argv(
    python: str, script: Path, args: Mapping[str, object]
) -> list[str]:
    """Validate ad-hoc `backup_check` arguments and build its argv."""
    use_config = _validate_bool(args.get("use_config"), name="use_config")
    paths = _validate_path_list(args.get("paths"), name="paths")
    if use_config and paths:
        raise WorkflowError("use_config cannot be combined with paths")
    if not use_config and not paths:
        raise WorkflowError("select use_config or provide at least one directory")
    raw_fmt = args.get("format", "text")
    if not isinstance(raw_fmt, str) or raw_fmt not in BACKUP_FORMATS:
        raise WorkflowError(f"format must be one of {', '.join(BACKUP_FORMATS)}")
    argv = [python, str(script), "--mode", "check", "--format", raw_fmt]
    if use_config:
        argv.append("--use-config")
    else:
        for item in paths:
            argv.extend(["--path", item])
        raw_age = args.get("max_backup_age_days")
        if raw_age is not None:
            age = _validate_int(raw_age, name="max_backup_age_days", minimum=0)
            argv.extend(["--max-backup-age-days", str(age)])
    if _validate_bool(args.get("record_status"), name="record_status"):
        argv.append("--record-status")
    return argv


def _build_curation_export_argv(
    python: str, script: Path, args: Mapping[str, object]
) -> tuple[list[str], str | None]:
    """Validate ad-hoc `curation_export` arguments and return `(argv, output_path)`."""
    use_config = _validate_bool(args.get("use_config"), name="use_config")
    output = _validate_optional_abs_path(args.get("output"), name="output")
    output_dir = _validate_optional_abs_path(args.get("output_dir"), name="output_dir")
    given = sum(1 for item in (use_config, output, output_dir) if item)
    if given != 1:
        raise WorkflowError("choose exactly one of use_config, output, or output_dir")
    argv = [python, str(script), "--mode", "export"]
    if use_config:
        argv.append("--use-config")
        chosen: str | None = None
    elif output is not None:
        argv.append(f"--output={output}")
        chosen = output
    else:
        assert output_dir is not None
        argv.append(f"--output-dir={output_dir}")
        chosen = output_dir
        raw_keep = args.get("keep")
        if raw_keep is not None:
            keep = _validate_int(raw_keep, name="keep", minimum=0)
            argv.extend(["--keep", str(keep)])
    if _validate_bool(args.get("if_running"), name="if_running"):
        argv.append("--if-running")
    return argv, chosen


def _build_album_stats_argv(
    python: str, script: Path, args: Mapping[str, object]
) -> list[str]:
    """Validate `album_stats` arguments and build its argv using `--opt=val`."""
    artist = _validate_plain_text(args.get("artist"), name="artist")
    album = _validate_plain_text(args.get("album"), name="album")
    argv = [python, str(script), f"--artist={artist}", f"--album={album}"]
    raw_stars = args.get("favorite_min_stars")
    if raw_stars is not None:
        stars = _validate_int(
            raw_stars, name="favorite_min_stars", minimum=1, maximum=5
        )
        argv.extend(["--favorite-min-stars", str(stars)])
    raw_timeout = args.get("timeout")
    if raw_timeout is not None:
        if isinstance(raw_timeout, bool) or not isinstance(raw_timeout, (int, float)):
            raise WorkflowError("timeout must be a positive number")
        try:
            timeout_val = float(raw_timeout)
        except OverflowError:
            raise WorkflowError("timeout must be a positive finite number") from None
        if not math.isfinite(timeout_val) or timeout_val <= 0:
            raise WorkflowError("timeout must be a positive finite number")
        argv.extend(["--timeout", str(raw_timeout)])
    return argv


def _clip(text: str) -> str:
    """Trim output text to `OUTPUT_CHAR_LIMIT` characters."""
    if len(text) <= OUTPUT_CHAR_LIMIT:
        return text
    return text[:OUTPUT_CHAR_LIMIT] + "\n... (truncated)"


def _first_line(text: str) -> str:
    """Return the first non-empty stripped line of `text`, or an empty string."""
    for raw in text.splitlines():
        if stripped := raw.strip():
            return stripped
    return ""


def _exec_step(
    host: Host, argv: list[str], *, cwd: Path, timeout: float, label: str
) -> dict[str, object]:
    """Execute one bounded command via `host.run` and return a structured result dict."""
    try:
        done = host.run(argv, cwd=cwd, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "exit_code": 124,
            "summary": f"{label} timed out after {int(timeout)} s",
            "stdout": "",
            "stderr": "",
        }
    except OSError as error:
        return {
            "ok": False,
            "exit_code": 1,
            "summary": f"{label} could not start: {error}",
            "stdout": "",
            "stderr": "",
        }
    ok = done.returncode == 0
    summary = (
        _first_line(done.stdout)
        or _first_line(done.stderr)
        or ("Completed" if ok else f"{label} exited {done.returncode}")
    )
    return {
        "ok": ok,
        "exit_code": done.returncode,
        "summary": summary,
        "stdout": _clip(done.stdout),
        "stderr": _clip(done.stderr),
    }


def _is_trusted_file(path: Path) -> bool:
    """Return True if `path` is a regular file and its parents are owned safely."""
    try:
        info = path.stat()
    except OSError:
        return False
    if not stat.S_ISREG(info.st_mode):
        return False
    if sys.platform == "win32":  # pragma: only-on win32
        return True
    uid = os.getuid()  # pragma: only-on posix
    if info.st_uid not in (uid, 0):
        return False
    if info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        return False
    try:
        direct_parent_lstat = path.parent.lstat()
        direct_parent = path.parent.stat()
        resolved_parent = path.resolve().parent.stat()
    except OSError:
        return False
    if direct_parent_lstat.st_uid not in (uid, 0):
        return False
    if not stat.S_ISLNK(direct_parent_lstat.st_mode) and (
        direct_parent_lstat.st_mode & stat.S_IWOTH
    ):
        return False
    for parent_info in (direct_parent, resolved_parent):
        if parent_info.st_uid not in (uid, 0) or (parent_info.st_mode & stat.S_IWOTH):
            return False
    return True


def _find_listensmith_argv(
    python: str, toolbox_root: Path, output_path: str, which: Which
) -> list[str] | None:
    """Locate a trusted `listensmith` executable on PATH or as a sibling project."""
    exe = which("listensmith")
    if exe is not None and _is_trusted_file(Path(exe)):
        return [exe, "store", "import", "--path", output_path]
    sibling = toolbox_root.parent / "listensmith" / "listensmith.py"
    if _is_trusted_file(sibling):
        return [python, str(sibling), "store", "import", "--path", output_path]
    return None


def _resolve_workflow(
    python: str, toolbox_root: Path, workflow: str, args: Mapping[str, object]
) -> tuple[list[str], str | None, bool]:
    """Validate `args` and return `(argv, output_path, auto_import)`."""
    if workflow not in WORKFLOWS:
        raise WorkflowError(f"unsupported workflow: {workflow}")
    script = amt_layout.sibling_tool(toolbox_root, workflow, f"{workflow}.py")
    if workflow == "tag_refresh":
        return _build_tag_refresh_argv(python, script, args), None, False
    if workflow == "library_audit":
        argv, out = _build_audit_argv(python, script, args, is_library=True)
        return argv, out, False
    if workflow == "phone_audit":
        argv, out = _build_audit_argv(python, script, args, is_library=False)
        return argv, out, False
    if workflow == "play_count_baseline":
        out = _validate_abs_path(args.get("output"), name="output")
        auto_import = _validate_bool(args.get("auto_import"), name="auto_import")
        return [python, str(script), "--output", out], out, auto_import
    if workflow == "backup_check":
        return _build_backup_check_argv(python, script, args), None, False
    if workflow == "curation_export":
        argv, out = _build_curation_export_argv(python, script, args)
        return argv, out, False
    return _build_album_stats_argv(python, script, args), None, False


def run_workflow(
    host: Host,
    *,
    python: str,
    toolbox_root: Path,
    workflow: str,
    args: Mapping[str, object],
    which: Which = shutil.which,
) -> dict[str, object]:
    """Validate `args`, run `workflow`, and return a structured result dictionary."""
    argv, output_path, auto_import = _resolve_workflow(
        python, toolbox_root, workflow, args
    )
    step = _exec_step(
        host, argv, cwd=toolbox_root, timeout=WORKFLOW_TIMEOUT_S, label=workflow
    )
    import_result: dict[str, object] | None = None
    if auto_import and step["ok"] is True and output_path is not None:
        import_argv = _find_listensmith_argv(python, toolbox_root, output_path, which)
        if import_argv is None:
            import_result = {
                "ok": False,
                "exit_code": 2,
                "summary": "listensmith CLI not found on PATH or sibling project",
                "stdout": "",
                "stderr": "",
            }
        else:
            import_result = _exec_step(
                host,
                import_argv,
                cwd=toolbox_root,
                timeout=IMPORT_TIMEOUT_S,
                label="listensmith store import",
            )
    export_ok = step["ok"] is True
    overall_ok = export_ok and (import_result is None or import_result["ok"] is True)
    has_findings = (
        workflow in ("library_audit", "phone_audit", "backup_check")
        and step["exit_code"] == 1
    )
    return {
        "workflow": workflow,
        "ok": overall_ok,
        "export_ok": export_ok,
        "has_findings": has_findings,
        "exit_code": step["exit_code"],
        "summary": step["summary"],
        "stdout": step["stdout"],
        "stderr": step["stderr"],
        "output_path": output_path,
        "import_result": import_result,
    }
