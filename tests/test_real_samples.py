"""Regression test against real course PDFs, which are NOT in the repository
(they are copyrighted). Point SAMPLES_DIR at a folder containing:

    mca.zip          - Multicore Computer Architecture (NOC26 CS176), 12 assignments
    acn/*.pdf        - Advanced Computer Networks week 1-4

    SAMPLES_DIR=~/samples pytest tests/test_real_samples.py
"""
import glob
import os
import shutil
import tempfile

import pytest

from app.processing.archive import Limits, intake
from app.processing.pipeline import process_pdf

SAMPLES = os.path.expanduser(os.environ.get("SAMPLES_DIR", ""))
pytestmark = pytest.mark.skipif(not SAMPLES or not os.path.isdir(SAMPLES), reason="SAMPLES_DIR not set")


def key(doc):
    out = []
    for q in doc["questions"]:
        a = q["answer"]
        if isinstance(a, list):
            out.append("+".join(a))
        elif isinstance(a, dict):
            out.append(f"{a['value']:g}")
        else:
            out.append("?")
    return " ".join(out)


def parse_all(files):
    work = tempfile.mkdtemp()
    try:
        res = intake(files, work, Limits())
        return [process_pdf(d, p, Limits()) for d, p in res.pdfs]
    finally:
        shutil.rmtree(work)


def test_multicore_matches_notebook_answer_key():
    docs = parse_all([("mca.zip", os.path.join(SAMPLES, "mca.zip"))])
    assert [d["name"] for d in docs] == [f"Assignment {i}" for i in range(1, 13)]
    assert sum(len(d["questions"]) for d in docs) == 99  # same count as the notebook
    # answer key printed by the notebook (A11 Q2 was missing there; 'Correct answer: 4' is now read)
    expected = {
        1: "A C D C B D B 1.47", 2: "C B C A D B D C 1.25", 3: "C B D D C B 17 C", 4: "C A D D C C 14 17",
        5: "A B C D B B 4 66", 6: "C B A A B B B C", 7: "B D A A B D 25 75", 8: "C B B B C+D B+D 6144 A",
        9: "B B B C D A 155 C", 10: "A+C C B+C 3 C 6 C A D", 11: "A 4 C A B C D A", 12: "B D C+D C C B D C 15",
    }
    for i, d in enumerate(docs, 1):
        assert key(d) == expected[i], f"Assignment {i}"
    assert all(q["status"] in ("verified", "needs_review") for d in docs for q in d["questions"])


def test_acn_weeks():
    docs = parse_all([(os.path.basename(p), p) for p in sorted(glob.glob(os.path.join(SAMPLES, "acn", "*.pdf")))])
    assert [len(d["questions"]) for d in docs] == [10, 10, 10, 10]
    assert key(docs[0]) == "C B A+D B B+D B C C A C"
    assert key(docs[2]).split()[4] == "A+B+C"
    assert all(q["status"] == "verified" for d in docs for q in d["questions"])
