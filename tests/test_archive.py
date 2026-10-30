"""ZIP and upload intake security tests."""
import io
import os
import zipfile

import pytest

from app.processing.archive import Limits, UploadError, intake

from . import pdf_factory as pf


def run(tmp_path, entries, limits=None):
    raw = tmp_path / "raw"
    raw.mkdir(exist_ok=True)
    saved = []
    for i, (name, data) in enumerate(entries):
        p = raw / f"in{i}"
        p.write_bytes(data)
        saved.append((name, str(p)))
    return intake(saved, str(tmp_path / "work"), limits or Limits())


def test_nested_folders_hidden_and_macos_files(tmp_path):
    z = pf.make_zip([
        ("Course/Assignment_10.pdf", pf.nptel_style("C: Assignment 10")),
        ("Course/sub/Assignment_2.pdf", pf.nptel_style("C: Assignment 2")),
        ("Course/.DS_Store", b"junk"),
        ("__MACOSX/Course/._Assignment_2.pdf", b"junk"),
        ("Course/notes.txt", b"hello"),
    ])
    res = run(tmp_path, [("course.zip", z)])
    names = [os.path.basename(p[0]) for p in res.pdfs]
    assert names == ["Assignment_2.pdf", "Assignment_10.pdf"]  # natural order, junk ignored
    assert ("Course/notes.txt", "not a PDF") in res.skipped


def test_multiple_pdfs_and_zips_together(tmp_path):
    z = pf.make_zip([("a/W1.pdf", pf.answer_line_style())])
    res = run(tmp_path, [("one.pdf", pf.nptel_style()), ("bundle.zip", z)])
    assert len(res.pdfs) == 2


def test_empty_zip_and_zip_without_pdfs(tmp_path):
    with pytest.raises(UploadError, match="does not contain any PDF"):
        run(tmp_path, [("empty.zip", pf.make_zip([]))])
    with pytest.raises(UploadError, match="does not contain any PDF"):
        run(tmp_path, [("txt.zip", pf.make_zip([("a.txt", b"x")]))])


def test_corrupted_zip(tmp_path):
    with pytest.raises(UploadError, match="not a valid ZIP"):
        run(tmp_path, [("broken.zip", b"PK\x03\x04 this is not really a zip")])


def test_path_traversal_rejected(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("../../evil.pdf", pf.nptel_style())
    with pytest.raises(UploadError, match="unsafe file path"):
        run(tmp_path, [("evil.zip", buf.getvalue())])
    assert not (tmp_path / "evil.pdf").exists()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("/etc/evil.pdf", pf.nptel_style())
    with pytest.raises(UploadError, match="unsafe file path"):
        run(tmp_path, [("abs.zip", buf.getvalue())])


def test_zip_bomb_and_size_limits(tmp_path):
    bomb = pf.make_zip([("big.pdf", b"%PDF-1.4\n" + b"0" * 5_000_000)])
    with pytest.raises(UploadError, match="ZIP bomb"):
        run(tmp_path, [("bomb.zip", bomb)])
    many = pf.make_zip([(f"f{i}.pdf", pf.nptel_style(n=1)) for i in range(6)])
    with pytest.raises(UploadError, match="Too many PDFs"):
        run(tmp_path, [("many.zip", many)], Limits(max_files=5))
    with pytest.raises(UploadError, match="too many files"):
        run(tmp_path, [("many.zip", many)], Limits(max_zip_members=3))
    big = pf.make_zip([(f"f{i}.pdf", pf.nptel_style(n=4)) for i in range(3)])
    with pytest.raises(UploadError, match="expands to more than"):
        run(tmp_path, [("big.zip", big)], Limits(max_zip_uncompressed=2000))


def test_nested_zip_not_opened(tmp_path):
    inner = pf.make_zip([("x.pdf", pf.nptel_style())])
    outer = pf.make_zip([("inner.zip", inner), ("ok.pdf", pf.nptel_style())])
    res = run(tmp_path, [("outer.zip", outer)])
    assert len(res.pdfs) == 1 and any("ZIP inside a ZIP" in r for _, r in res.skipped)


def test_other_file_types_rejected(tmp_path):
    with pytest.raises(UploadError, match="No PDF files"):
        run(tmp_path, [("virus.exe", b"MZ")])


def test_symlinked_temp_dir_gives_clean_names(tmp_path):
    """macOS: /var is a symlink to /private/var. Names must stay relative to the ZIP, not '../../private/...'."""
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    z = pf.make_zip([("My Course/A1.pdf", pf.nptel_style()), ("My Course/A2.pdf", pf.nptel_style())])
    raw = real / "in0"
    raw.write_bytes(z)
    res = intake([("course.zip", str(raw))], str(link / "work"), Limits())
    assert [p[0] for p in res.pdfs] == ["My Course/A1.pdf", "My Course/A2.pdf"]
    from app.services.processing import tidy_title
    assert tidy_title(["course.zip"], [None, None], [p[0] for p in res.pdfs]) == "My Course"
    assert tidy_title(["course.zip"], [None, None], ["../x/A1.pdf", "../x/A2.pdf"]) == "course"
