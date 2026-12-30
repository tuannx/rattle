#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Enforce NAMING.yaml: names follow Rust or plain English, never an invented name.

1. Each folder in stack/ and each rattle/bazel/*.bzl file is named only with
   words from NAMING.yaml's `words` list (split on - and _, trailing digits
   ignored, so http2 is http).
2. A name from the `retired` list appears in no tracked file but
   NAMING.yaml and the files its entry lists.
3. A design note in rfcs/ is named after its pull request. Only one may still be
   0000-*.md beside the template: the one that a pull request brings before it
   has a number. And rfcs/README.md lists each numbered one.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import subjects

ROOT = Path(__file__).resolve().parents[2]
# In Python 3.12 re.IGNORECASE, these are the only ASCII characters (0..127)
# that also match non-ASCII code points: I/i <-> U+0130/U+0131, K/k <-> U+212A,
# S/s <-> U+017F. Every other ASCII character matches only ASCII in IGNORECASE.
_NON_ASCII_FOLD = frozenset("iks")


def entries(text, key):
    """The one-line JSON entries listed under the top-level `key:` of a YAML file."""
    found, inside = [], False
    for line in text.splitlines():
        if line and not line[0].isspace() and not line.startswith("#"):
            if inside:
                break
            inside = line.rstrip() == f"{key}:"
            continue
        if inside and line.strip().startswith("- {"):
            found.append(json.loads(line.strip()[2:]))
    if not found:
        raise ValueError(f"NAMING.yaml has no entries under {key}:")
    return found


def tracked(root):
    out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], check=True, capture_output=True).stdout
    return [p for p in out.decode().split("\0") if p]


def names_to_check(files):
    """(what, name) for each stack/ folder and each rattle/bazel/*.bzl file."""
    seen = set()
    for path in files:
        parts = path.split("/")
        if parts[0] == "stack" and len(parts) > 2 and parts[1] not in seen:
            seen.add(parts[1])
            yield f"stack/{parts[1]}/", parts[1]
        if len(parts) == 3 and parts[:2] == ["rattle", "bazel"] and parts[2].endswith(".bzl"):
            yield path, parts[2][:-4]


def rfc_errors(root, files):
    """The design notes that still wait for their number, and those that the index leaves out."""
    notes = [p for p in files if re.fullmatch(r"rfcs/\d{4,}-[^/]+\.md", p) and p != "rfcs/0000-template.md"]
    waiting = [p for p in notes if p.startswith("rfcs/0000-")]
    errors = []
    if len(waiting) > 1:
        errors.append(f"{', '.join(waiting)}: only one design note at a time may wait for its number; rename each to the "
                      f"number of its pull request, as in rfcs/0058-front-end.md, and add it to the index in rfcs/README.md")
    index = root / "rfcs" / "README.md"
    listed = index.read_text(encoding="utf-8") if index.exists() else ""
    # Only a table row a reader sees counts: not a link in a sentence or in a comment.
    rows = re.sub(r"(?s)<!--.*?(-->|\Z)", "", listed).splitlines()
    for path in notes:
        row = f"| [{path[5:].split('-')[0]}]({path[5:]}) |"
        if path not in waiting and not any(line.startswith(row) for line in rows):
            errors.append(f"{path}: the index in rfcs/README.md has no row for it, one that starts with {row}")
    return errors


def _safe_anchor(name):
    """Longest ASCII substring of `name` with no newline, NUL, or non-ASCII IGNORECASE fold.

    Returns None when no substring of length >= 3 exists, so callers fall back
    to exact Python regex matching.
    """
    if not name or any(ch in name for ch in "\r\n\x00"):
        return None
    best, current = "", []
    for ch in name:
        if ord(ch) < 128 and ch.lower() not in _NON_ASCII_FOLD:
            current.append(ch)
        else:
            if len(current) > len(best):
                best = "".join(current)
            current = []
    if len(current) > len(best):
        best = "".join(current)
    return best if len(best) >= 3 else None


def _content_candidates(root, files, anchors):
    """Superset of tracked `files` whose content may match any anchor, or None to scan all.

    `git grep` searches symlink target text instead of following symlinks, so
    mode-120000 index entries, unmerged entries, and unstaged typechanges are
    added unconditionally and verified through Python file reads.
    """
    if not (root / ".git").exists():
        return None
    env = {**os.environ, "LC_ALL": "C"}
    try:
        listed = subprocess.run(["git", "-C", str(root), "ls-files", "-s", "-z"], capture_output=True, env=env)
        if listed.returncode != 0:
            return None
        tracked_paths, extra = set(), set()
        for row in listed.stdout.split(b"\0"):
            if not row:
                continue
            meta, path_b = row.split(b"\t", 1)
            mode, _, stage = meta.split(b" ")
            path = path_b.decode("utf-8", "surrogateescape")
            tracked_paths.add(path)
            if mode == b"120000" or stage != b"0":
                extra.add(path)
        if not all(path in tracked_paths for path in files):
            return None
        changed = subprocess.run(["git", "-C", str(root), "diff", "--name-only", "--diff-filter=T", "-z"],
                                 capture_output=True, env=env)
        if changed.returncode != 0:
            return None
        extra.update(p for p in changed.stdout.decode("utf-8", "surrogateescape").split("\0") if p)
        cmd = ["git", "-C", str(root), "grep", "--no-textconv", "--no-color", "--full-name", "-a", "-i", "-z", "-l", "-F"]
        for anchor in anchors:
            cmd += ["-e", anchor]
        cmd.append("--")
        grepped = subprocess.run(cmd, capture_output=True, env=env)
        if grepped.returncode not in (0, 1):
            return None
    except OSError:
        return None
    hits = {p for p in grepped.stdout.decode("utf-8", "surrogateescape").split("\0") if p}
    return hits | extra


def _has_anchor(full_path, anchors_b):
    """True when the file bytes (ASCII-lowercased) contain any safe anchor."""
    try:
        with open(full_path, "rb") as f:
            raw = f.read().lower()
    except (FileNotFoundError, IsADirectoryError):
        return False
    return any(anchor in raw for anchor in anchors_b)


def check(root, files):
    text = (root / "NAMING.yaml").read_text(encoding="utf-8")
    words = {entry["word"] for entry in entries(text, "words")}
    errors = []
    for what, name in names_to_check(files):
        for word in re.split(r"[-_]", name):
            if re.sub(r"\d+$", "", word) not in words:
                errors.append(f"{what}: the word {word!r} is not in NAMING.yaml's words list. Use Rust's word or a plain "
                              f"English one, never an invented name; if it is one, add an entry for it there")
    errors += rfc_errors(root, files)
    retired = entries(text, "retired")
    rules = [(re.compile(re.escape(entry["name"]), re.IGNORECASE), set(entry["kept_only_in"]))
             for entry in retired]
    matches = [[] for _ in rules]
    # Prefilter contents with fixed-string ASCII anchors that cannot fold to non-ASCII under
    # Python's re.IGNORECASE, then verify candidate files with exact UTF-8 decoding and regexes.
    any_name = re.compile("|".join(re.escape(entry["name"]) for entry in retired), re.IGNORECASE)
    raw_anchors = [_safe_anchor(entry["name"]) for entry in retired]
    anchors = raw_anchors if all(raw_anchors) else None
    anchors_b = [a.lower().encode("ascii") for a in anchors] if anchors else None
    candidates = _content_candidates(root, files, anchors) if anchors else None
    root_str = str(root)
    for path in files:
        if path == "NAMING.yaml" or all(path in kept for _, kept in rules):
            continue
        if candidates is not None and path not in candidates:
            body = ""
        elif anchors_b is not None and not _has_anchor(os.path.join(root_str, path), anchors_b):
            body = ""
        else:
            try:
                body = (root / path).read_text(encoding="utf-8")
            except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
                body = ""
        if not (any_name.search(path) or any_name.search(body)):
            continue
        for (pattern, kept), found in zip(rules, matches):
            if path not in kept and (pattern.search(path) or pattern.search(body)):
                found.append(path)
    # Report in the order of the retired names, then the order of the files.
    for entry, found in zip(retired, matches):
        name, instead = entry["name"], entry["instead"]
        errors.extend(f"{path}: uses the retired name {name!r}; use {instead} (NAMING.yaml)" for path in found)
    return errors


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="exit 1 if a name breaks NAMING.yaml")
    ap.parse_args(argv)
    files = tracked(ROOT)
    subjects.some("naming", "names of stack/ folders and rattle/bazel files", names_to_check(files))
    errors = check(ROOT, files)
    for e in errors:
        print(e, file=sys.stderr)
    if errors:
        return 1
    print("naming: every name follows NAMING.yaml")
    return 0


if __name__ == "__main__":
    sys.exit(main())
