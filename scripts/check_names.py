"""Refuse to publish if a real client name appears anywhere in this repository.

The list of names is never stored here. It is read from the BLOCKED_NAMES environment variable
(one name per line), or from ~/.config/regdesk/blocked_names.txt. With no list, the check
fails, because "nothing found" would be meaningless. Findings show where, never which name.
"""
from __future__ import annotations

import io
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

LIST = Path.home() / ".config" / "regdesk" / "blocked_names.txt"


def names() -> list[str]:
    text = os.environ.get("BLOCKED_NAMES") or (LIST.read_text("utf-8") if LIST.exists() else "")
    return [line.strip() for line in text.splitlines() if line.strip() and line[0] != "#"]


def pattern(listed: list[str]) -> re.Pattern[str]:
    # Any mix of spaces, dots, dashes and underscores between words still counts as a match.
    joined = ("[\\W_]*".join(map(re.escape, re.findall(r"[a-z0-9]+", n.lower()))) for n in listed)
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(filter(None, joined)) + r")(?![a-z0-9])", re.I)


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], capture_output=True, check=True).stdout


def readable(data: bytes) -> str:
    """File bytes as text. Looks inside zip-based files such as .docx."""
    text = data.decode("utf-8", "ignore")
    if data[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                parts = [z.read(n).decode("utf-8", "ignore") for n in z.namelist()]
            text += " ".join([*z.namelist(), *(re.sub(r"<[^>]+>", "", p) for p in parts)])
        except zipfile.BadZipFile:
            pass
    return text


def findings(search: re.Pattern[str]) -> list[str]:
    found = []
    for path in git("ls-files", "-z").decode().split("\0"):
        if path and Path(path).is_file() and (
                search.search(path) or search.search(readable(Path(path).read_bytes()))):
            found.append(f"current file: {path if not search.search(path) else '(name in path)'}")
    if git("rev-list", "--all", "-n", "1").strip():
        if search.search(git("log", "--all", "--format=%an %ae %cn %B").decode("utf-8", "ignore")):
            found.append("history: a commit message or author")
        for line in git("rev-list", "--objects", "--all").decode("utf-8", "ignore").splitlines():
            sha, _, path = line.partition(" ")
            if not path or git("cat-file", "-t", sha).strip() != b"blob":
                continue
            if search.search(path) or search.search(readable(git("cat-file", "blob", sha))):
                found.append(f"history: object {sha[:10]}")
    return found


def main() -> int:
    listed = names()
    if not listed:
        print("No list of blocked names, so nothing can be checked. See scripts/check_names.py.")
        return 2
    found = findings(pattern(listed))
    print("\n".join(found) or f"Clean: none of the {len(listed)} blocked names found, "
          "in current files or in history.")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
