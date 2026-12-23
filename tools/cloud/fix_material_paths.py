"""Rewrite the Windows paths written in the audit material (branch ``audit9-material``) for this machine.

    python tools/cloud/fix_material_paths.py MATERIAL_DIR --repo REPO [--targets DIR] [--llvm DIR] [--dry-run]
    python tools/cloud/fix_material_paths.py MATERIAL_DIR --remap OLD NEW      # point the tools at another worktree

The tools, lists (``*.lst``) and stored results (``*.json`` / ``*.jsonl``) of the material name absolute paths
of the PC they were written on, in three spellings: ``C:/tmp/x`` , ``C:\\tmp\\x`` (and the JSON spelling with
doubled backslashes), and the MSYS / WSL spellings ``/c/tmp/x`` , ``/mnt/c/tmp/x``.  They become:

    C:/tmp/orion-wt-<name>, C:/workspace/orion-parser            -> REPO          (the worktree under test)
    C:/Users/USER/AppData/Local/orion-parser/targets             -> --targets     (default: ~/.cache/orion-parser/targets)
    C:/Program Files/LLVM/bin/libclang.dll                       -> <llvm>/lib/libclang.so
    C:/Program Files/LLVM                                        -> --llvm        (default: /opt/orion-env/llvm)
    C:/tmp/<anything else>                                       -> MATERIAL_DIR/<anything else>

Every separator of a rewritten path becomes ``/``.  Other ``C:`` paths (examples in comments such as ``C:/x.h``)
are left alone.  The corpora (``MATERIAL_DIR/orion-c-corpus``) and copies of the repository's source kept in the material (folders that hold ``src/orionparser`` or
``tools/conformance``) are not touched.  The rewrite is idempotent; ``--remap`` replaces one absolute prefix by
another afterwards (a new worktree for a later check).
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

SEGMENT = r"[A-Za-z0-9_.+@~=-]+"
# the head of a path: drive spelling + first separator (its spelling decides which backslash form continues)
HEAD = re.compile(r"(?<![A-Za-z0-9_])(?:C:|/mnt/c(?=/)|/c(?=/(?:tmp|Users|workspace|Program Files)/))(\\\\\\\\|\\\\|\\|/)"
                  r"(?=(?:tmp|Users|workspace|Program Files)(?![A-Za-z0-9_]))", re.I)


def _tail(sep):
    """Pattern of the rest of a path whose first separator was ``sep``."""
    seps = "/" if sep == "/" else "(?:/|%s)" % re.escape(sep)
    first = r"(?:Program Files|%s)" % SEGMENT
    return re.compile(r"%s(?:%s%s)*(?:%s)?" % (first, seps, SEGMENT, seps)), re.compile(seps)


_TAILS = {sep: _tail(sep) for sep in ("/", "\\", "\\\\", "\\\\\\\\")}


WORKTREE = re.compile(r"C:/tmp/orion-wt-[A-Za-z0-9]+", re.I)


def rewrite(text, mapping, repo):
    """``mapping``: ordered [(Windows prefix spelled with /, replacement)]; ``repo``: for C:/tmp/orion-wt-<name>."""
    out, position, count = [], 0, 0
    for head in HEAD.finditer(text):
        if head.start() < position:
            continue
        tail_pattern, sep_pattern = _TAILS[head.group(1)]
        tail = tail_pattern.match(text, head.end())
        if tail is None:
            continue
        path = "C:/" + sep_pattern.sub("/", tail.group(0))
        worktree = WORKTREE.match(path)
        if worktree and (worktree.end() == len(path) or path[worktree.end()] == "/"):
            new = repo + path[worktree.end():]
        else:
            lowered = path.lower()
            for prefix, replacement in mapping:
                key = prefix.lower()
                if lowered == key or lowered.startswith(key + "/"):
                    new = replacement + path[len(prefix):]
                    break
            else:
                continue
        out.append(text[position:head.start()])
        out.append(new)
        position = tail.end()
        count += 1
    out.append(text[position:])
    return "".join(out), count


def is_source_copy(path, root):
    """Inside a copy of the repository's source kept in the material?"""
    for parent in path.parents:
        if parent == root.parent:
            break
        if (parent / "src" / "orionparser").is_dir() or (parent / "tools" / "conformance").is_dir() \
                or parent.name == "orionparser" or parent.name == "conformance":
            return True
    return False


def text_files(root):
    for folder, dirs, names in os.walk(root):
        if Path(folder) == root and "orion-c-corpus" in dirs:
            dirs.remove("orion-c-corpus")      # the corpora (third-party sources) are not material
        for name in names:
            path = Path(folder, name)
            if path.is_symlink() or not path.is_file():
                continue
            yield path


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("material", type=Path)
    parser.add_argument("--repo", type=Path, help="the worktree the tools should test")
    parser.add_argument("--targets", type=Path, default=Path.home() / ".cache" / "orion-parser" / "targets")
    parser.add_argument("--llvm", type=Path, default=Path("/opt/orion-env/llvm"))
    parser.add_argument("--remap", nargs=2, metavar=("OLD", "NEW"), help="replace one absolute prefix by another")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    root = args.material.resolve()
    if args.remap:
        old_prefix, new_prefix = (value.rstrip("/") for value in args.remap)
        pattern = re.compile(re.escape(old_prefix) + r"(?![A-Za-z0-9_.-])")
        edit = lambda text: pattern.subn(lambda _m: new_prefix, text)
    else:
        if args.repo is None:
            parser.error("--repo is required")
        repo = args.repo.resolve().as_posix()
        mapping = [
            ("C:/Users/USER/AppData/Local/orion-parser/targets", args.targets.as_posix()),
            ("C:/Program Files/LLVM/bin/libclang.dll", (args.llvm / "lib" / "libclang.so").as_posix()),
            ("C:/Program Files/LLVM", args.llvm.as_posix()),
            ("C:/workspace/orion-parser", repo),
            ("C:/tmp", root.as_posix()),
        ]
        edit = lambda text: rewrite(text, mapping, repo)
    files = changed = replaced = skipped = 0
    for path in text_files(root):
        if is_source_copy(path, root):
            skipped += 1
            continue
        data = path.read_bytes()
        if b"\0" in data[:8192]:
            continue
        files += 1
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("latin-1")
            encoding = "latin-1"
        else:
            encoding = "utf-8"
        edited, count = edit(text)
        if count and edited != text:
            changed += 1
            replaced += count
            if not args.dry_run:
                stat = path.stat()
                path.write_bytes(edited.encode(encoding))
                os.utime(path, (stat.st_atime, stat.st_mtime))
    print(f"text files {files}, rewritten {changed}, paths replaced {replaced}, "
          f"left alone (source copies) {skipped}{' (dry run)' if args.dry_run else ''}")


if __name__ == "__main__":
    sys.exit(main())
