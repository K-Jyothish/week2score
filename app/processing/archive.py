"""Safe intake of uploaded PDFs and ZIP archives.

Notebook cell 2 extracted ZIPs with ``extractall`` and found PDFs with
``find_pdfs``/``is_junk``/``natural_key``. Those helpers are kept; extraction is
now done member by member with guards for a public website:

* path traversal (``../``, absolute paths) and symlinks are refused
* ZIP bombs: limits on member count, total uncompressed size, per-file size and
  compression ratio; sizes are re-checked while streaming, not just trusted
* macOS junk (``__MACOSX``, ``._x.pdf``), hidden files and nested ZIPs are skipped
* every PDF is checked for the ``%PDF-`` header, opened with PyMuPDF, and rejected
  if encrypted, corrupt or over the page limit
Uploaded files are never executed; they only ever reach PyMuPDF.
"""
from __future__ import annotations

import os
import re
import shutil
import stat
import zipfile
from dataclasses import dataclass, field

import pymupdf


class UploadError(Exception):
    """A problem with the upload as a whole (shown to the user)."""


@dataclass
class Limits:
    max_files: int = 40            # PDFs per upload
    max_pdf_bytes: int = 30 * 1024 * 1024
    max_pages_per_pdf: int = 80
    max_total_pages: int = 600
    max_zip_members: int = 500
    max_zip_uncompressed: int = 250 * 1024 * 1024
    max_compression_ratio: int = 120

    @classmethod
    def from_config(cls, cfg):
        return cls(**{k: cfg[f"LIMIT_{k.upper()}"] for k in cls.__dataclass_fields__ if f"LIMIT_{k.upper()}" in cfg})


@dataclass
class IntakeResult:
    pdfs: list = field(default_factory=list)       # [(display_name, path)]
    skipped: list = field(default_factory=list)    # [(name, reason)]


def natural_key(path):
    """Sort 'Set 2' before 'Set 10'."""
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", path.lower())]


def is_junk(rel):
    """Ignore macOS metadata (__MACOSX, ._file.pdf) and hidden files."""
    return any(p == "__MACOSX" or p.startswith(".") for p in rel.replace("\\", "/").split("/") if p)


def safe_member_path(dest, name):
    """Resolve a ZIP member path inside dest, or None if it escapes."""
    name = name.replace("\\", "/")
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        return None
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts) or not parts:
        return None
    target = os.path.realpath(os.path.join(dest, *parts))
    root = os.path.realpath(dest)
    return target if target.startswith(root + os.sep) else None


def extract_zip(zip_path, dest, limits: Limits, result: IntakeResult, label: str):
    """Extract only the PDFs from a ZIP, with traversal and bomb protection."""
    try:
        zf = zipfile.ZipFile(zip_path)
    except (zipfile.BadZipFile, OSError):
        raise UploadError(f"{label} is not a valid ZIP file (it may be damaged)")
    with zf:
        infos = zf.infolist()
        if len(infos) > limits.max_zip_members:
            raise UploadError(f"{label} contains too many files ({len(infos)}; limit {limits.max_zip_members})")
        total = 0
        found = 0
        for info in infos:
            name = info.filename
            parts = [p for p in name.replace("\\", "/").split("/") if p not in ("", ".")]
            if parts and safe_member_path(dest, name) is None:
                raise UploadError(f"{label} contains an unsafe file path ({name[:80]}) and was rejected")
            if info.is_dir():
                continue
            if is_junk(name):
                continue
            mode = (info.external_attr >> 16) & 0o170000
            if mode == stat.S_IFLNK:
                result.skipped.append((name, "symbolic link - ignored"))
                continue
            low = name.lower()
            if low.endswith(".zip"):
                result.skipped.append((name, "ZIP inside a ZIP - not opened"))
                continue
            if not low.endswith(".pdf"):
                result.skipped.append((name, "not a PDF"))
                continue
            target = safe_member_path(dest, name)
            if target is None:
                raise UploadError(f"{label} contains an unsafe file path ({name}) and was rejected")
            if info.file_size > limits.max_pdf_bytes:
                result.skipped.append((name, "PDF is larger than the size limit"))
                continue
            if info.compress_size and info.file_size / max(info.compress_size, 1) > limits.max_compression_ratio:
                raise UploadError(f"{label} looks like a ZIP bomb (unusual compression) and was rejected")
            total += info.file_size
            if total > limits.max_zip_uncompressed:
                raise UploadError(f"{label} expands to more than "
                                  f"{limits.max_zip_uncompressed // (1024 * 1024)} MB and was rejected")
            os.makedirs(os.path.dirname(target), exist_ok=True)
            written = 0
            try:
                with zf.open(info) as src, open(target, "wb") as out:
                    while True:
                        chunk = src.read(64 * 1024)
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > limits.max_pdf_bytes or written > info.file_size + 1024:
                            raise UploadError(f"{label}: {name} is larger than it claims - archive rejected")
                        out.write(chunk)
            except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, EOFError, RuntimeError) as e:
                if isinstance(e, RuntimeError) and "encrypted" in str(e).lower():
                    result.skipped.append((name, "password-protected ZIP entry"))
                else:
                    result.skipped.append((name, "could not be read from the ZIP (damaged)"))
                if os.path.exists(target):
                    os.remove(target)
                continue
            # compare real paths on both sides: on macOS the temp dir (/var/...) is a symlink to /private/var/...
            rel = os.path.relpath(target, os.path.realpath(dest))
            result.pdfs.append((rel, target))
            found += 1
        if found == 0 and not any(n for n, _ in result.skipped if n.lower().endswith(".pdf")):
            raise UploadError(f"{label} does not contain any PDF files")


def intake(saved_files, work_dir, limits: Limits) -> IntakeResult:
    """saved_files: [(original_name, path_on_disk)] already written to work_dir/raw.

    Returns the PDFs to parse (in natural filename order) and skipped entries.
    """
    result = IntakeResult()
    pdf_dir = os.path.join(work_dir, "pdfs")
    os.makedirs(pdf_dir, exist_ok=True)
    for i, (name, path) in enumerate(saved_files):
        low = name.lower()
        if low.endswith(".zip"):
            sub = os.path.join(pdf_dir, f"zip{i}")
            os.makedirs(sub, exist_ok=True)
            extract_zip(path, sub, limits, result, name)
        elif low.endswith(".pdf"):
            target = os.path.join(pdf_dir, f"file{i}.pdf")
            shutil.copyfile(path, target)
            result.pdfs.append((name, target))
        else:
            result.skipped.append((name, "only PDF and ZIP files are accepted"))
    # display name: path inside the zip (minus the zip folder prefix) or the original file name
    result.pdfs.sort(key=lambda p: natural_key(os.path.basename(p[0])))
    if len(result.pdfs) > limits.max_files:
        raise UploadError(f"Too many PDFs ({len(result.pdfs)}). The limit is {limits.max_files} per upload.")
    if not result.pdfs:
        raise UploadError("No PDF files were found in the upload")
    return result


def open_pdf(path, limits: Limits):
    """Validate and open one PDF. Returns (doc, None) or (None, reason)."""
    try:
        with open(path, "rb") as f:
            head = f.read(1024)
        if b"%PDF-" not in head:
            return None, "not a real PDF file"
        if os.path.getsize(path) > limits.max_pdf_bytes:
            return None, "PDF is larger than the size limit"
        doc = pymupdf.open(path)
    except Exception:  # PyMuPDF raises several types for damaged files
        return None, "the PDF is damaged and could not be opened"
    if doc.needs_pass or doc.is_encrypted:
        doc.close()
        return None, "the PDF is password-protected"
    if not doc.is_pdf:
        doc.close()
        return None, "not a real PDF file"
    if doc.page_count == 0:
        doc.close()
        return None, "the PDF has no pages"
    if doc.page_count > limits.max_pages_per_pdf:
        n = doc.page_count
        doc.close()
        return None, f"the PDF has {n} pages (limit {limits.max_pages_per_pdf})"
    return doc, None
