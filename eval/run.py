"""Ask the sample questions, draft the sample documents, and count what went wrong.

  python eval/run.py            # search and drafting: needs the model, takes several minutes
  python eval/run.py --search   # search only, takes seconds
"""
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.chdir(ROOT)
sys.path[:0] = [str(ROOT), str(ROOT / "sample")]
for line in (ROOT / "sample/sample.env").read_text().splitlines():
    name, value = line.split("=", 1)
    os.environ[name] = value

import build  # noqa: E402
import yaml  # noqa: E402

from drafts import source_line  # noqa: E402
from ingest_documents import ingest  # noqa: E402
from rag_backend import generate  # noqa: E402
from stores import retrieve  # noqa: E402

DECLINED = ("not covered", "does not mention", "do not mention", "not mentioned", "not specified",
            "does not specify", "do not provide", "does not provide")


def main(search_only):
    build.build()
    ingest()
    cases = yaml.safe_load((ROOT / "eval/questions.yaml").read_text())
    found = [c["file"] in {d.metadata["source"] for d in retrieve(c["client"], c["question"])}
             for c in cases["covered"]]
    print(f"Search finds the right file: {sum(found)} of {len(found)}", flush=True)
    for case, ok in zip(cases["covered"], found, strict=True):
        if not ok:
            print("  missed:", case["question"])
    if search_only:
        return
    report = {"model": None, "search": [sum(found), len(found)], "covered": [], "not_covered": [], "drafts": []}
    for case in cases["covered"]:
        r = generate("qa", case["client"], case["question"])
        report["model"] = r.model
        files = {r.sources[n - 1]["file"] for s in r.statements for n in s.sources}
        row = {"client": case["client"], "question": case["question"], "answer": r.text,
               "right": any(x in r.text.lower() for x in case["says"]), "right_source": case["file"] in files,
               "model_cited_it": any(case["file"] == r.sources[n - 1]["file"]
                                     for s in r.statements if s.status == "cited" for n in s.sources)}
        report["covered"].append(row)
        print(row["right"], row["right_source"], case["question"], flush=True)
    for case in cases["not_covered"]:
        r = generate("qa", case["client"], case["question"])
        row = {"client": case["client"], "question": case["question"], "answer": r.text,
               "declined": any(x in r.text.lower() for x in DECLINED),
               "flagged": any(s.status in ("none", "check") for s in r.statements)}
        report["not_covered"].append(row)
        print(row["declined"], row["flagged"], case["question"], flush=True)
    for client in ("juniper_quay", "tallow_ridge"):
        for kind in ("memo", "checklist", "wsp"):
            began = time.time()
            r = generate(kind, client)
            count = Counter(s.status for s in r.statements)
            report["drafts"].append({
                "client": client, "kind": kind, "seconds": round(time.time() - began),
                "statements": len(r.statements),
                **{k: count[k] for k in ("cited", "matched", "check", "none")}, "text": r.text,
                "sources": [source_line(s) for s in r.sources]})
            print(client, kind, dict(count), flush=True)
    score = {
        "questions answered correctly": [sum(c["right"] for c in report["covered"]), len(report["covered"])],
        "right file shown": [sum(c["right_source"] for c in report["covered"]), len(report["covered"])],
        "right file cited by the model itself": [
            sum(c["model_cited_it"] for c in report["covered"]), len(report["covered"])],
        "unanswerable questions declined": [
            sum(c["declined"] for c in report["not_covered"]), len(report["not_covered"])],
        "made-up answers not flagged": [
            sum(not c["declined"] and not c["flagged"] for c in report["not_covered"]),
            len(report["not_covered"])],
        "draft statements with a source": [
            sum(d["cited"] + d["matched"] for d in report["drafts"]),
            sum(d["statements"] for d in report["drafts"])]}
    report = {"score": score, **report}
    for name, (n, total) in score.items():
        print(f"{name}: {n} of {total}")
    (ROOT / "eval/results.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main("--search" in sys.argv)
