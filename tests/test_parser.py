"""PDF extraction tests on generated PDFs."""
import pymupdf
import pytest

from app.processing.archive import Limits
from app.processing.parser import letter_list, match_qnum, parse_document
from app.processing.pipeline import process_pdf
from app.processing.references import analyse_question, render_reference

from . import pdf_factory as pf


def parse(data, name="x.pdf"):
    return parse_document(pymupdf.open(stream=data, filetype="pdf"), name)


def test_red_answers_and_green_explanations():
    d = parse(pf.nptel_style(n=5))
    assert d["name"] == "Assignment 1"
    assert d["course"] == "Course X"
    assert len(d["questions"]) == 5  # dynamic count, not padded to 10
    q1 = d["questions"][0]
    assert q1["type"] == "single" and q1["answer"] == ["A"] and q1["answer_source"] == "red text"
    assert [o["text"] for o in q1["options"]] == ["Item A for 1", "Item B for 1", "Item C for 1",
                                                 "Item D for 1"]
    assert "reason 1" in q1["explanation"]
    assert d["questions"][3]["answer"] == ["D"]
    assert not q1["warnings"]


def test_q_prefix_answer_line_and_letter_lists():
    d = parse(pf.answer_line_style())
    assert d["name"] == "Week 2"
    qs = d["questions"]
    assert [q["number"] for q in qs] == [1, 2, 3]
    assert qs[0]["answer"] == ["C"] and qs[0]["type"] == "single"
    assert qs[1]["answer"] == ["A", "D"] and qs[1]["type"] == "multiple"
    assert qs[2]["answer"] == ["A", "B", "C"] and qs[2]["type"] == "multiple"
    assert qs[0]["question"] == "ISP stands for"


def test_numeric_answers_with_range():
    qs = parse(pf.numeric_style())["questions"]
    assert qs[0]["type"] == "numeric" and qs[0]["answer"] == {"value": 1.47, "min": 1.47, "max": 1.48}
    assert qs[1]["answer"]["value"] == 64
    assert "24/16" in qs[0]["explanation"]


def test_mixed_missing_answer_image_table_gap_and_math():
    qs = parse(pf.mixed_style())["questions"]
    assert [q["number"] for q in qs] == [1, 2, 3, 5]
    q1, q2, q3, q5 = qs
    assert q1["question_figures"], "embedded image kept with its question"
    assert q2["type"] == "unknown" and "No answer found" in q2["warnings"]
    assert q3["question_figures"], "positioned-text table cropped as a figure"
    assert "P1" not in q3["question"]
    assert any("numbering jumps" in w or "not found" in w for w in q3["warnings"])
    assert "∑" in q5["question"] and "∈" in q5["question"] and "≤" in q5["question"]


def test_scanned_pdf_reported_unsupported(tmp_path):
    p = tmp_path / "scan.pdf"
    p.write_bytes(pf.scanned_pdf())
    d = process_pdf("scan.pdf", str(p), Limits())
    assert d["status"] == "unsupported" and "scanned" in d["message"].lower()


def test_encrypted_and_corrupt_pdfs_fail_cleanly(tmp_path):
    enc = tmp_path / "enc.pdf"
    enc.write_bytes(pf.encrypted_pdf())
    assert "password" in process_pdf("enc.pdf", str(enc), Limits())["message"]
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.7\n garbage garbage")
    d = process_pdf("bad.pdf", str(bad), Limits())
    assert d["status"] in ("failed", "unsupported")
    fake = tmp_path / "fake.pdf"
    fake.write_bytes(b"MZ this is not a pdf")
    assert process_pdf("fake.pdf", str(fake), Limits())["message"] == "not a real PDF file"


def test_page_limit(tmp_path):
    w = pf.Writer()
    for _ in range(5):
        w.doc.new_page()
    p = tmp_path / "long.pdf"
    p.write_bytes(w.bytes())
    d = process_pdf("long.pdf", str(p), Limits(max_pages_per_pdf=3))
    assert d["status"] == "failed" and "pages" in d["message"]


@pytest.mark.parametrize("text,expected", [
    ("Q1  ISP stands for", (1, "ISP stands for")),
    ("Q.12) What is", (12, "What is")),
    ("Question 3: Find", (3, "Find")),
    ("7.  A packet switch", (7, "A packet switch")),
    ("2.The number of", (2, "The number of")),
    ("1.47 to 1.48", None),
    ("16 input ports", None),
])
def test_question_number_patterns(text, expected):
    m = match_qnum(text)
    assert (m[:2] if m else None) == expected


@pytest.mark.parametrize("text,expected", [
    ("A and D", ["A", "D"]), ("a, b, and c", ["A", "B", "C"]), ("(a) & (c)", ["A", "C"]),
    ("Option B", ["B"]), ("Both B and C", ["B", "C"]), ("Internet service provider", None), ("E", None),
])
def test_letter_lists(text, expected):
    assert letter_list(text, {"A", "B", "C", "D"}) == expected


def test_option_references():
    opts = [{"label": l, "text": t} for l, t in zip("ABCD", ["Red", "Blue", "Both A and B", "None of the above"])]
    info, mode, warn = analyse_question(opts)
    assert mode == "shuffle" and warn is None
    assert info[3]["pinned"] and not info[0]["pinned"]
    assert info[2]["ref_labels"] == ["A", "B"]
    assert render_reference(info[2]["ref_template"], info[2]["ref_labels"], {"A": "C", "B": "A"}) == "Both C and A"
    # a lone letter option is content (the C language), not a reference
    info, mode, _ = analyse_question([{"label": l, "text": t} for l, t in zip("ABCD", ["C", "Java", "Go", "Rust"])])
    assert info[0]["ref_labels"] is None and mode == "shuffle"
    # unrewritable mention -> keep original order
    info, mode, warn = analyse_question([{"label": l, "text": t} for l, t in
                                         zip("ABCD", ["x", "y", "Option A is wrong because of B", "z"])])
    assert mode == "keep" and warn
    # letters already used as names in the stem are not references
    stem = "The program reads words A, B, C and D in that order."
    info, mode, _ = analyse_question([{"label": l, "text": t} for l, t in
                                      zip("ABCD", ["A evicts B", "x", "B, C and D stay", "y"])], stem)
    assert mode == "shuffle"
