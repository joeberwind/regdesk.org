"""Check every statement in a draft against the passages the model was given.

The model is told to cite each statement. It often doesn't, and sometimes it cites the wrong passage.
So each statement ends up as one of these:

  cited    the model gave a source, and the wording fits that passage
  matched  the model gave none, but the wording closely fits a passage: [2, matched]
  check    the model gave a source, and the wording doesn't fit it: [check source]
  none     nothing fits: [no source]

This compares words and figures, not meaning. It can't tell "may" from "may not", so it shows a
reviewer where to look first. It doesn't replace the review."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

NO_SOURCE = "[no source]"
CHECK_SOURCE = "[check source]"
CITED_FIT = 0.5   # share of a statement's words that a passage it cites should contain
MATCH_FIT = 0.75  # stricter, because here RegDesk picks the passage
BETTER_FIT = 0.25  # how much better another passage must fit before a citation is questioned
MATCH_WORDS = 3   # too few words to match on their own

CITATION = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)(?:\([^\]]*)?\]")  # [2], [1, 3] or [2(D)]
PREFIX = re.compile(r"^\s*(?:[-*•]\s+|\d+[.)]\s+|[a-z][.)]\s+|#+\s+)?")
# A sentence ends at . ! or ? before a space, but not after initials or before its own citation.
BREAK = re.compile(r"(?<=[.!?])(?<!\b[A-Z]\.)(?<!e\.g\.)(?<!i\.e\.)(?<!\bNo\.)\s+(?!\[\d)")
NAME = re.compile(r"\b[A-Z][a-z]+(?:[ -][A-Z][a-z]+)+")  # two or more capitalized words in a row
NOT_COVERED = "not covered in the documents"
COMMON = set("about after also been before being both could does each from have into more must only other over "
             "shall should such than that their them then there these they this those under used using very were "
             "what when where which while will with would your firm".split())


@dataclass(frozen=True)
class Statement:
    text: str
    status: str
    sources: tuple[int, ...] = ()


def words(text: str) -> set[str]:
    """The first five letters of each longer word, so "reviews" and "reviewed" count as the same."""
    return {w[:5] for w in re.findall(r"[a-z]{4,}", text.lower()) if w not in COMMON}


def figures(text: str) -> set[str]:
    return set(re.findall(r"\d+", text))


def wrong_name(statement: str, passage: str) -> bool:
    """True if the statement names something, like "Tallow Ridge Advisers", that the passage doesn't."""
    known = words(passage)
    names = [words(n) for n in NAME.findall(statement)]
    return any(n and len(n & known) < len(n) / 2 for n in names)


def fit(statement: str, passage: str) -> float:
    """Share of the statement's words found in the passage. Zero if a figure or a name isn't there."""
    wanted = words(statement)
    if not wanted or figures(statement) - figures(passage) or wrong_name(statement, passage):
        return 0.0
    return len(wanted & words(passage)) / len(wanted)


def windows(passage: str) -> list[str]:
    """Pairs of neighboring sentences. A whole page shares words with almost anything."""
    parts = [p for p in re.split(r"(?<=[.!?;])\s+|\n\s*\n", passage) if p.strip()]
    return [" ".join(parts[i:i + 2]) for i in range(max(1, len(parts) - 1))]


def best_match(statement: str, passages: list[str]) -> tuple[int | None, float]:
    """The passage that fits best, and how well. None if no passage fits closely."""
    if len(words(statement)) < MATCH_WORDS:
        return None, 0.0
    scores = [max(fit(statement, w) for w in windows(p)) if p.strip() else 0.0 for p in passages]
    best = max(scores, default=0.0)
    return (scores.index(best) + 1, best) if best >= MATCH_FIT else (None, best)


def check(text: str, passages: list[str]) -> Statement:
    cited = tuple(int(n) for group in CITATION.findall(text) for n in group.split(","))
    plain = CITATION.sub("", text)
    good = tuple(n for n in cited if 1 <= n <= len(passages))
    match, score = best_match(plain, passages)
    if good and len(good) == len(cited):
        cited_fit = fit(plain, " ".join(passages[n - 1] for n in good))
        better = match is not None and match not in good and score - cited_fit >= BETTER_FIT
        if cited_fit >= CITED_FIT and not better:
            return Statement(text, "cited", good)
    if cited:
        return Statement(text, "check", (match,) if match else ())
    return Statement(text, "matched", (match,)) if match else Statement(text, "none")


def marker(statement: Statement) -> str:
    match = f" [{statement.sources[0]}, matched]" if statement.sources else ""
    return {"cited": "", "matched": match, "check": f" {CHECK_SOURCE}{match}", "none": f" {NO_SOURCE}"}[
        statement.status]


def is_heading(line: str, first: bool) -> bool:
    prefix = PREFIX.match(line).group()
    body = line[len(prefix):].strip().strip("*_").strip()
    if CITATION.search(body) or body.endswith((".", "!", "?")):
        return False
    if first or prefix.strip().startswith("#"):
        return True
    short = len(body.split()) <= 12
    return short and (body.endswith(":") or (prefix.strip()[:1] not in ("-", "*", "•") and ":" not in body))


def mark(text: str, passages: list[str]) -> tuple[str, list[Statement]]:
    """Return the draft with markers added, and every statement with how it was sourced."""
    lines, statements, first = [], [], True
    for line in text.strip().splitlines():
        if not line.strip() or is_heading(line, first):
            lines.append(line)
            first = False
            continue
        first = False
        prefix = PREFIX.match(line).group()
        parts = []
        for part in BREAK.split(line[len(prefix):].strip()):
            if NOT_COVERED not in part.lower():
                statements.append(check(part, passages))
                part += marker(statements[-1])
            parts.append(part)
        lines.append(prefix + " ".join(parts))
    return "\n".join(lines), statements


def summary(statements: list[Statement]) -> str:
    """One line for the reviewer. Empty when there is nothing to check."""
    if not statements:
        return ""
    n = Counter(s.status for s in statements)
    return (f"{len(statements)} statements: {n['cited']} cited by the model, {n['matched']} matched to a source "
            f"by RegDesk, {n['check']} to check because the source doesn't fit, {n['none']} with no source. "
            "This compares wording only. A reviewer still has to confirm each one.")
