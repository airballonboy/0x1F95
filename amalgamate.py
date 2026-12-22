#!/usr/bin/env python3
"""Merge a CMake C/C++ project into one file, inlining in-project includes."""

import argparse
import json
import os
import re
import shlex
from pathlib import Path

INCLUDE_RE = re.compile(r'^\s*#\s*include\s*([<"])([^>"]+)[>"]')
PRAGMA_ONCE_RE = re.compile(r'^\s*#\s*pragma\s+once\b')


def display_path(path: Path, root: Path) -> str:
    return (path.relative_to(root) if path.is_relative_to(root) else path).as_posix()


def read_compile_commands(cc_path: Path, project_root: Path, excludes: list[str]):
    data = json.loads(cc_path.read_text(encoding="utf-8"))
    sources = []
    include_dirs = []
    seen_dirs = set()

    for entry in data:
        directory = Path(entry["directory"]).resolve()
        src_path = (directory / entry["file"]).resolve()
        src_str = src_path.as_posix()

        if (
            src_path.is_relative_to(project_root)
            and not any(ex in src_str for ex in excludes)
            and src_path not in sources
        ):
            sources.append(src_path)

        args = entry.get("arguments")
        if args is None:
            args = shlex.split(entry.get("command", ""), posix=(os.name != "nt"))

        i = 0
        while i < len(args):
            arg = args[i]
            inc = None
            if arg in ("-I", "-isystem", "/I", "-iquote") and i + 1 < len(args):
                inc = args[i + 1]
                i += 1
            elif arg.startswith(("-I", "/I")) and len(arg) > 2:
                inc = arg[2:]
            elif arg.startswith("-isystem") and len(arg) > 8:
                inc = arg[8:]

            if inc is not None:
                resolved = (directory / inc.strip('"')).resolve()
                if resolved.is_relative_to(project_root) and resolved not in seen_dirs:
                    seen_dirs.add(resolved)
                    include_dirs.append(resolved)
            i += 1

    return sources, include_dirs


def resolve_include(header: str, is_quoted: bool, current: Path, include_dirs: list[Path], root: Path):
    normalized = header.replace("\\", "/")
    candidates = ([current.parent / normalized] if is_quoted else []) + [
        d / normalized for d in include_dirs
    ]
    for cand in candidates:
        if cand.is_file():
            resolved = cand.resolve()
            if resolved.is_relative_to(root):
                return resolved
    return None


def main():
    parser = argparse.ArgumentParser(description="Flatten a CMake project into a single file.")
    parser.add_argument("--root", type=Path, default=Path("."), help="Project root directory")
    parser.add_argument("--compile-commands", type=Path, help="Path to build/compile_commands.json")
    parser.add_argument("-I", "--include-dir", action="append", default=[], help="Include directory")
    parser.add_argument("--sources", nargs="*", type=Path, help="Explicit source files")
    parser.add_argument("--exclude", action="append", default=[], help="Skip sources containing substring")
    parser.add_argument("--line-directives", action="store_true", help="Emit #line directives for debugging")
    parser.add_argument("-o", "--output", type=Path, required=True, help="Output file path")
    args = parser.parse_args()

    root = args.root.resolve()
    include_dirs = [Path(d).resolve() for d in args.include_dir]
    sources = [s.resolve() for s in (args.sources or [])]

    if args.compile_commands:
        cc_sources, cc_includes = read_compile_commands(
            args.compile_commands.resolve(), root, args.exclude
        )
        if not sources:
            sources = cc_sources
        for d in cc_includes:
            if d not in include_dirs:
                include_dirs.append(d)

    if not sources:
        parser.error("No sources found. Pass --compile-commands or --sources.")

    if root not in include_dirs:
        include_dirs.append(root)

    seen_headers = set()
    out = []

    def emit(file_path: Path, is_header: bool):
        if is_header:
            if file_path in seen_headers:
                return
            seen_headers.add(file_path)

        rel = display_path(file_path, root)
        out.append(f"/* ===== BEGIN: {rel} ===== */\n")
        if args.line_directives:
            out.append(f'#line 1 "{rel}"\n')

        text = file_path.read_text(encoding="utf-8", errors="replace")
        for line_no, line in enumerate(text.splitlines(keepends=True), start=1):
            if PRAGMA_ONCE_RE.match(line):
                out.append(f"/* {line.strip()} */\n")
                continue

            m = INCLUDE_RE.match(line)
            if m:
                delim, header = m.group(1), m.group(2)
                resolved = resolve_include(header, delim == '"', file_path, include_dirs, root)
                if resolved is not None:
                    if resolved not in seen_headers:
                        emit(resolved, is_header=True)
                        if args.line_directives:
                            out.append(f'#line {line_no + 1} "{rel}"\n')
                    else:
                        out.append(f"/* already included: {header} */\n")
                    continue

            out.append(line if line.endswith("\n") else line + "\n")

        out.append(f"/* ===== END: {rel} ===== */\n\n")

    for src in sources:
        if src.is_file():
            emit(src, is_header=False)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("".join(out), encoding="utf-8")
    print(f"Merged {len(sources)} source(s) and {len(seen_headers)} header(s) -> {args.output}")


if __name__ == "__main__":
    main()


