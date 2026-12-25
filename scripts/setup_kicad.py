#!/usr/bin/env python3
"""Configure KiCad 10 to use this kicad-library repository.

Supports macOS, Linux, and Windows using only the Python standard library.
Updates kicad_common.json (path variables) and the symbol, footprint, and
design block library tables.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
from typing import Dict, List, Optional, Sequence, Tuple


@dataclass(frozen=True)
class LibSpec:
    kind: str
    folder: str
    pattern: str
    is_dir: bool
    table_file: str
    root_token: str


LIB_SPECS: Tuple[LibSpec, ...] = (
    LibSpec(
        kind="symbol",
        folder="symbols",
        pattern="*.kicad_sym",
        is_dir=False,
        table_file="sym-lib-table",
        root_token="sym_lib_table",
    ),
    LibSpec(
        kind="footprint",
        folder="footprints",
        pattern="*.pretty",
        is_dir=True,
        table_file="fp-lib-table",
        root_token="fp_lib_table",
    ),
    LibSpec(
        kind="design block",
        folder="design-blocks",
        pattern="*.kicad_blocks",
        is_dir=True,
        table_file="design-block-lib-table",
        root_token="design_block_lib_table",
    ),
)

KICAD_PROCESSES: Tuple[str, ...] = ("kicad", "eeschema", "pcbnew")


@dataclass
class LibEntry:
    start: int
    end: int
    raw: str
    name: Optional[str]
    uri: Optional[str]


def detect_kicad_config_dir(version: str) -> Path:
    system = platform.system()
    if system == "Darwin":
        return Path.home() / "Library" / "Preferences" / "kicad" / version
    if system == "Windows":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / "kicad" / version
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "kicad" / version


def detect_running_kicad() -> List[str]:
    system = platform.system()
    running: List[str] = []
    if system == "Windows":
        for proc in KICAD_PROCESSES:
            exe = f"{proc}.exe"
            try:
                result = subprocess.run(
                    ["tasklist", "/FI", f"IMAGENAME eq {exe}", "/NH"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
            except OSError:
                return []
            if exe.lower() in result.stdout.lower():
                running.append(exe)
    else:
        for proc in KICAD_PROCESSES:
            try:
                result = subprocess.run(
                    ["pgrep", "-ix", proc],
                    capture_output=True,
                    text=True,
                    check=False,
                )
            except OSError:
                return []
            if result.returncode == 0 and result.stdout.strip():
                running.append(proc)
    return running


def make_nickname(stem: str, prefix: str) -> str:
    if prefix and not stem.startswith(prefix):
        return f"{prefix}{stem}"
    return stem


def sexpr_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def sexpr_unescape(value: str) -> str:
    out: List[str] = []
    i = 0
    while i < len(value):
        ch = value[i]
        if ch == "\\" and i + 1 < len(value):
            out.append(value[i + 1])
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def format_lib_entry(name: str, uri: str, lib_type: str = "KiCad") -> str:
    return (
        f'  (lib (name "{sexpr_escape(name)}")'
        f'(type "{sexpr_escape(lib_type)}")'
        f'(uri "{sexpr_escape(uri)}")'
        f'(options "")'
        f'(descr ""))'
    )


def find_matching_paren(text: str, open_idx: int) -> int:
    depth = 0
    in_string = False
    i = open_idx
    n = len(text)
    while i < n:
        ch = text[i]
        if in_string:
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                in_string = False
        else:
            if ch == ";":
                nl = text.find("\n", i)
                i = n if nl == -1 else nl + 1
                continue
            if ch == '"':
                in_string = True
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    return i
        i += 1
    raise ValueError("Unbalanced parentheses in S-expression file.")


def read_token(text: str, idx: int) -> Tuple[str, int]:
    n = len(text)
    while idx < n and text[idx].isspace():
        idx += 1
    if idx >= n:
        return "", idx
    if text[idx] == '"':
        start = idx + 1
        i = start
        while i < n:
            if text[i] == "\\":
                i += 2
                continue
            if text[i] == '"':
                return sexpr_unescape(text[start:i]), i + 1
            i += 1
        raise ValueError("Unterminated string literal in S-expression file.")
    start = idx
    while idx < n and not text[idx].isspace() and text[idx] not in "()":
        idx += 1
    return text[start:idx], idx


def extract_field(lib_sexpr: str, field_name: str) -> Optional[str]:
    depth = 0
    in_string = False
    i = 0
    n = len(lib_sexpr)
    while i < n:
        ch = lib_sexpr[i]
        if in_string:
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                in_string = False
        else:
            if ch == ";":
                nl = lib_sexpr.find("\n", i)
                i = n if nl == -1 else nl + 1
                continue
            if ch == '"':
                in_string = True
            elif ch == "(":
                depth += 1
                if depth == 2:
                    token, after = read_token(lib_sexpr, i + 1)
                    if token == field_name:
                        value, _ = read_token(lib_sexpr, after)
                        return value
            elif ch == ")":
                depth -= 1
        i += 1
    return None


def parse_lib_table(text: str, expected_root: str) -> Tuple[int, int, List[LibEntry]]:
    root_open = -1
    in_string = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == ";":
            nl = text.find("\n", i)
            i = n if nl == -1 else nl + 1
            continue
        if ch == "(":
            token, _ = read_token(text, i + 1)
            if token == expected_root:
                root_open = i
                break
            raise ValueError(
                f"Expected root token '({expected_root}', found '({token}'."
            )
        i += 1

    if root_open == -1:
        raise ValueError(f"Could not find root S-expression '({expected_root}'.")

    root_close = find_matching_paren(text, root_open)
    entries: List[LibEntry] = []

    depth = 0
    i = root_open
    while i <= root_close:
        ch = text[i]
        if in_string:
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                in_string = False
        else:
            if ch == ";":
                nl = text.find("\n", i)
                i = root_close + 1 if nl == -1 else nl + 1
                continue
            if ch == '"':
                in_string = True
            elif ch == "(":
                depth += 1
                if depth == 2:
                    token, _ = read_token(text, i + 1)
                    if token == "lib":
                        end_idx = find_matching_paren(text, i) + 1
                        raw = text[i:end_idx]
                        entries.append(
                            LibEntry(
                                start=i,
                                end=end_idx,
                                raw=raw,
                                name=extract_field(raw, "name"),
                                uri=extract_field(raw, "uri"),
                            )
                        )
                        i = end_idx
                        depth -= 1
                        continue
            elif ch == ")":
                depth -= 1
        i += 1

    return root_open, root_close, entries


def backup_file(path: Path, timestamp: str, dry_run: bool) -> Optional[Path]:
    if not path.exists():
        return None
    backup_path = path.with_name(f"{path.name}.{timestamp}.bak")
    counter = 1
    while backup_path.exists():
        backup_path = path.with_name(f"{path.name}.{timestamp}-{counter}.bak")
        counter += 1
    if not dry_run:
        shutil.copy2(path, backup_path)
    return backup_path


def write_text_file(
    path: Path,
    content: str,
    timestamp: str,
    dry_run: bool,
    no_backup: bool,
) -> Optional[Path]:
    backup_path: Optional[Path] = None
    if path.exists() and not no_backup:
        backup_path = backup_file(path, timestamp, dry_run)
    if not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return backup_path


def discover_libraries(
    repo_root: Path, spec: LibSpec, prefix: str, uri_base: str
) -> List[Tuple[str, str]]:
    folder = repo_root / spec.folder
    if not folder.is_dir():
        return []
    items: List[Tuple[str, str]] = []
    for candidate in sorted(folder.glob(spec.pattern)):
        if candidate.name.startswith("."):
            continue
        if spec.is_dir and not candidate.is_dir():
            continue
        if not spec.is_dir and not candidate.is_file():
            continue
        nickname = make_nickname(candidate.stem, prefix)
        uri = f"{uri_base}/{spec.folder}/{candidate.name}"
        items.append((nickname, uri))
    return items


def uri_belongs_to_repo(uri: Optional[str], prefixes: Sequence[str]) -> bool:
    if not uri:
        return False
    normalized = uri.replace("\\", "/")
    return any(normalized.startswith(p) for p in prefixes)


def compute_uri_base(
    repo_root: Path, var_name: str, project_dir: Optional[Path]
) -> Tuple[str, List[str]]:
    resolved_repo = repo_root.resolve()
    repo_posix = resolved_repo.as_posix().rstrip("/")
    match_prefixes = [f"${{{var_name}}}/", f"{repo_posix}/"]

    if project_dir is not None:
        resolved_project = project_dir.resolve()
        try:
            rel = resolved_repo.relative_to(resolved_project)
        except ValueError:
            return f"${{{var_name}}}", match_prefixes
        rel_posix = rel.as_posix()
        if rel_posix == ".":
            uri_base = "${KIPRJMOD}"
            match_prefixes.insert(0, "${KIPRJMOD}/")
        else:
            uri_base = f"${{KIPRJMOD}}/{rel_posix}"
            match_prefixes.insert(0, f"${{KIPRJMOD}}/{rel_posix}/")
        return uri_base, match_prefixes

    return f"${{{var_name}}}", match_prefixes


def expand_span_for_replace(text: str, start: int, end: int) -> Tuple[int, int, bool]:
    line_start = text.rfind("\n", 0, start) + 1
    if text[line_start:start].strip(" \t") == "":
        return line_start, end, True
    return start, end, False


def expand_span_for_delete(text: str, start: int, end: int) -> Tuple[int, int]:
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    after_end = len(text) if line_end == -1 else line_end
    if text[line_start:start].strip(" \t") == "" and text[end:after_end].strip(" \t") == "":
        del_end = len(text) if line_end == -1 else line_end + 1
        return line_start, del_end
    # Inline removal: trim a single adjacent horizontal space if present.
    if start > 0 and text[start - 1] == " ":
        return start - 1, end
    if end < len(text) and text[end] == " ":
        return start, end + 1
    return start, end


def apply_edits(text: str, edits: List[Tuple[int, int, str]]) -> str:
    result = text
    for start, end, replacement in sorted(edits, key=lambda e: e[0], reverse=True):
        result = result[:start] + replacement + result[end:]
    return result


def update_kicad_common(
    config_dir: Path,
    repo_root: Path,
    var_name: str,
    set_templates: bool,
    uninstall: bool,
    timestamp: str,
    dry_run: bool,
    no_backup: bool,
) -> None:
    common_path = config_dir / "kicad_common.json"
    print(f"\n[kicad_common.json] {common_path}")

    if common_path.exists():
        raw = common_path.read_text(encoding="utf-8")
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Failed to parse {common_path}: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError(f"Expected JSON object in {common_path}.")
    else:
        if uninstall:
            print("  SKIP (file does not exist)")
            return
        data = {}

    env = data.get("environment")
    if env is None:
        env = {}
    elif not isinstance(env, dict):
        raise ValueError(f"Expected 'environment' to be an object or null in {common_path}.")

    vars_dict = env.get("vars")
    if vars_dict is None:
        vars_dict = {}
    elif not isinstance(vars_dict, dict):
        raise ValueError(
            f"Expected 'environment.vars' to be an object or null in {common_path}."
        )

    changed = False
    repo_str = str(repo_root.resolve())
    templates_str = str((repo_root / "templates").resolve())

    if uninstall:
        if var_name in vars_dict:
            print(f"  REMOVE {var_name}")
            del vars_dict[var_name]
            changed = True
        else:
            print(f"  OK (not set): {var_name}")

        if vars_dict.get("KICAD_USER_TEMPLATE_DIR") == templates_str:
            print("  REMOVE KICAD_USER_TEMPLATE_DIR")
            del vars_dict["KICAD_USER_TEMPLATE_DIR"]
            changed = True
    else:
        if vars_dict.get(var_name) == repo_str:
            print(f"  OK (unchanged): {var_name} = {repo_str}")
        else:
            action = "UPDATE" if var_name in vars_dict else "ADD"
            print(f"  {action} {var_name} = {repo_str}")
            vars_dict[var_name] = repo_str
            changed = True

        if set_templates:
            if vars_dict.get("KICAD_USER_TEMPLATE_DIR") == templates_str:
                print(f"  OK (unchanged): KICAD_USER_TEMPLATE_DIR = {templates_str}")
            else:
                action = "UPDATE" if "KICAD_USER_TEMPLATE_DIR" in vars_dict else "ADD"
                print(f"  {action} KICAD_USER_TEMPLATE_DIR = {templates_str}")
                vars_dict["KICAD_USER_TEMPLATE_DIR"] = templates_str
                changed = True

    if not changed:
        return

    env["vars"] = vars_dict
    data["environment"] = env
    new_content = json.dumps(data, indent=2) + "\n"
    if not common_path.exists():
        print(f"  CREATE {common_path}")
    backup_path = write_text_file(common_path, new_content, timestamp, dry_run, no_backup)
    if backup_path is not None:
        print(f"  BACKUP {backup_path.name}")


def update_lib_table(
    target_dir: Path,
    spec: LibSpec,
    discovered: List[Tuple[str, str]],
    match_prefixes: Sequence[str],
    uninstall: bool,
    timestamp: str,
    dry_run: bool,
    no_backup: bool,
) -> None:
    table_path = target_dir / spec.table_file
    print(f"\n[{spec.table_file}] {table_path}")

    if not table_path.exists():
        if uninstall:
            print("  SKIP (file does not exist)")
            return
        if not discovered:
            print(f"  SKIP (no {spec.kind} libraries found in {spec.folder}/)")
            return
        lines = [f"({spec.root_token}", "  (version 7)"]
        for name, uri in discovered:
            print(f"  ADD {name} -> {uri}")
            lines.append(format_lib_entry(name, uri))
        lines.append(")")
        content = "\n".join(lines) + "\n"
        print(f"  CREATE {table_path}")
        write_text_file(table_path, content, timestamp, dry_run, no_backup)
        return

    text = table_path.read_text(encoding="utf-8")
    _, root_close, entries = parse_lib_table(text, spec.root_token)
    edits: List[Tuple[int, int, str]] = []
    changed = False

    if uninstall:
        matched = [e for e in entries if uri_belongs_to_repo(e.uri, match_prefixes)]
        if not matched:
            print("  OK (no matching entries)")
            return
        for entry in matched:
            print(f"  REMOVE {entry.name or '?'} -> {entry.uri or '?'}")
            del_start, del_end = expand_span_for_delete(text, entry.start, entry.end)
            edits.append((del_start, del_end, ""))
            changed = True
    else:
        if not discovered:
            print(f"  SKIP (no {spec.kind} libraries found in {spec.folder}/)")
            return
        to_insert: List[str] = []
        used_entry_indices = set()
        for name, uri in discovered:
            match_idx: Optional[int] = None
            for idx, entry in enumerate(entries):
                if idx in used_entry_indices:
                    continue
                if entry.name == name or entry.uri == uri:
                    match_idx = idx
                    break
            if match_idx is None:
                print(f"  ADD {name} -> {uri}")
                to_insert.append(format_lib_entry(name, uri))
                changed = True
            else:
                used_entry_indices.add(match_idx)
                entry = entries[match_idx]
                if entry.name == name and entry.uri == uri:
                    print(f"  OK (unchanged): {name} -> {uri}")
                else:
                    print(
                        f"  UPDATE {entry.name or '?'} -> {entry.uri or '?'}  ==>  "
                        f"{name} -> {uri}"
                    )
                    rep_start, rep_end, full_line = expand_span_for_replace(
                        text, entry.start, entry.end
                    )
                    formatted = format_lib_entry(name, uri)
                    if not full_line:
                        formatted = formatted.lstrip()
                    edits.append((rep_start, rep_end, formatted))
                    changed = True

        if to_insert:
            before_close = text[:root_close]
            insertion = ""
            if before_close and not before_close.endswith("\n"):
                insertion += "\n"
            insertion += "\n".join(to_insert) + "\n"
            # Strip trailing spaces/tabs immediately before root_close if on the same line.
            ins_start = root_close
            while ins_start > 0 and text[ins_start - 1] in " \t":
                ins_start -= 1
            if ins_start > 0 and text[ins_start - 1] != "\n":
                ins_start = root_close
            edits.append((ins_start, root_close, insertion))

    if not changed:
        return

    new_content = apply_edits(text, edits)
    # Normalize missing trailing newline cleanly when file had one.
    if text.endswith("\n") and not new_content.endswith("\n"):
        new_content += "\n"
    backup_path = write_text_file(table_path, new_content, timestamp, dry_run, no_backup)
    if backup_path is not None:
        print(f"  BACKUP {backup_path.name}")


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Register this kicad-library repo in KiCad 10 configuration files."
    )
    parser.add_argument(
        "--kicad-version",
        default="10.0",
        help="KiCad major.minor config folder version (default: 10.0).",
    )
    parser.add_argument(
        "--config-dir",
        type=Path,
        default=None,
        help="Override auto-detected KiCad global configuration directory.",
    )
    parser.add_argument(
        "--project",
        type=Path,
        default=None,
        help="Update project-specific library tables in this project directory instead of global config.",
    )
    parser.add_argument(
        "--prefix",
        default="JF_",
        help="Nickname prefix for discovered libraries (default: JF_; skips if already prefixed).",
    )
    parser.add_argument(
        "--var-name",
        default="JF_KICAD_LIB",
        help="KiCad path variable name stored in kicad_common.json (default: JF_KICAD_LIB).",
    )
    parser.add_argument(
        "--set-templates",
        action="store_true",
        help="Also set KICAD_USER_TEMPLATE_DIR to <repo>/templates in kicad_common.json.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview planned changes without modifying any files or creating backups.",
    )
    parser.add_argument(
        "--uninstall",
        action="store_true",
        help="Remove entries belonging to this repository from KiCad configuration.",
    )
    parser.add_argument(
        "--no-backup",
        action="store_true",
        help="Skip creating timestamped .bak backup files before modifying existing files.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Proceed even if KiCad appears to be running.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    repo_root = Path(__file__).resolve().parent.parent
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")

    if args.project is not None and args.config_dir is not None:
        print("Error: --project and --config-dir cannot be used together.", file=sys.stderr)
        return 1

    if args.project is not None:
        project_dir = args.project.resolve()
        if not project_dir.is_dir():
            print(f"Error: project directory does not exist: {project_dir}", file=sys.stderr)
            return 1
        target_dir = project_dir
        global_mode = False
    else:
        target_dir = (
            args.config_dir.expanduser().resolve()
            if args.config_dir is not None
            else detect_kicad_config_dir(args.kicad_version)
        )
        global_mode = True

    if global_mode and not args.dry_run and not args.force:
        running = detect_running_kicad()
        if running:
            procs = ", ".join(running)
            print(
                f"Error: KiCad appears to be running ({procs}).\n"
                "Please close KiCad first so it does not overwrite kicad_common.json on exit,\n"
                "or re-run with --force to proceed anyway.",
                file=sys.stderr,
            )
            return 1

    uri_base, match_prefixes = compute_uri_base(
        repo_root=repo_root,
        var_name=args.var_name,
        project_dir=target_dir if not global_mode else None,
    )

    mode_label = "UNINSTALL" if args.uninstall else "INSTALL"
    scope_label = "global" if global_mode else "project"
    dry_label = " (DRY RUN)" if args.dry_run else ""
    print(f"KiCad Library Setup — {mode_label} [{scope_label}]{dry_label}")
    print(f"  Repo root:  {repo_root}")
    print(f"  Target dir: {target_dir}")
    print(f"  URI base:   {uri_base}")
    print(f"  Prefix:     {args.prefix!r}")

    try:
        if global_mode:
            update_kicad_common(
                config_dir=target_dir,
                repo_root=repo_root,
                var_name=args.var_name,
                set_templates=args.set_templates,
                uninstall=args.uninstall,
                timestamp=timestamp,
                dry_run=args.dry_run,
                no_backup=args.no_backup,
            )

        for spec in LIB_SPECS:
            discovered = discover_libraries(repo_root, spec, args.prefix, uri_base)
            update_lib_table(
                target_dir=target_dir,
                spec=spec,
                discovered=discovered,
                match_prefixes=match_prefixes,
                uninstall=args.uninstall,
                timestamp=timestamp,
                dry_run=args.dry_run,
                no_backup=args.no_backup,
            )
    except ValueError as exc:
        print(f"\nError: {exc}", file=sys.stderr)
        return 1

    if args.dry_run:
        print("\nDry run complete. No files were modified.")
    else:
        print("\nDone.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
