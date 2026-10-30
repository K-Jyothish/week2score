"""Builds small test PDFs with PyMuPDF so the suite doesn't need real course files.

Each helper writes lines top to bottom; colour tuples mark answers (red) and
explanations (green) the way the NPTEL solution PDFs do.
"""
import io
import zipfile

import pymupdf

RED, GREEN, BLACK, GREY = (1, 0, 0), (0, 0.6, 0), (0, 0, 0), (0.45, 0.45, 0.45)


class Writer:
    def __init__(self):
        self.doc = pymupdf.open()
        self.page = self.doc.new_page()
        self.y = 60

    def line(self, text, colour=BLACK, x=72, gap=18, size=11, font="helv"):
        if self.y > 780:
            self.page = self.doc.new_page()
            self.y = 60
        self.page.insert_text((x, self.y), text, fontsize=size, color=colour, fontname=font)
        self.y += gap
        return self

    def spans(self, parts, x=72, gap=18):
        """One visual line made of differently coloured parts: [(text, colour), ...]."""
        cx = x
        for text, colour in parts:
            self.page.insert_text((cx, self.y), text, fontsize=11, color=colour)
            cx += pymupdf.get_text_length(text, fontsize=11)
        self.y += gap
        return self

    def image(self, w=120, h=60):
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 20), 0)
        pix.set_rect(pix.irect, (30, 90, 200))
        self.page.insert_image(pymupdf.Rect(72, self.y, 72 + w, self.y + h), pixmap=pix)
        self.y += h + 14
        return self

    def space(self, n=10):
        self.y += n
        return self

    def bytes(self, **save_kw):
        return self.doc.tobytes(**save_kw)


def nptel_style(title="Course X: Assignment 1", n=3, red_index=None):
    """'1.' numbering, a)-d) options, the correct option in red, green explanation."""
    w = Writer().line(title).space()
    for q in range(1, n + 1):
        w.line(f"{q}. Which option is correct for question {q}?")
        correct = (q - 1) % 4 if red_index is None else red_index
        for i, letter in enumerate("abcd"):
            w.line(f"{letter}) Item {letter.upper()} for {q}", RED if i == correct else BLACK, x=90)
        w.line(f"The right choice is {'abcd'[correct].upper()} because of reason {q}.", GREEN, x=90)
        w.space()
    return w.bytes()


def answer_line_style(title="Advanced Networks: Week-2 Assignment"):
    """'Q1  text' numbering (no punctuation), A. options, red 'Answer:' line; multi-correct letter lists."""
    w = Writer().line(title).space()
    w.line("Q1  ISP stands for")
    for l, t in zip("ABCD", ["Interdomain service provider", "Intradomain service provider",
                             "Internet service provider", "Internet service packet"]):
        w.line(f"{l}.  {t}", x=90)
    w.line("Answer: C", RED).space()
    w.line("Q2  Which fields are not modified by routers?")
    for l, t in zip("ABCD", ["Source IP Address", "Header Checksum", "Time to Live", "Protocol"]):
        w.line(f"{l}.  {t}", x=90)
    w.line("Answer: A and D", RED).space()
    w.line("Q3  Pick the valid techniques")
    for l, t in zip("ABCD", ["Tries", "Hashing", "TCAM", "Guessing"]):
        w.line(f"{l}.  {t}", x=90)
    w.line("Answer. A, B, and C", RED).space()
    return w.bytes()


def numeric_style():
    w = Writer().line("Course Y: Assignment 3").space()
    w.line("1. The speedup of the fabric is ____.")
    w.line("Accepted answer is 1.47 to 1.48", RED)
    w.line("Speedup = 24/16 = 1.5 approx.", GREEN).space()
    w.line("2. How many crosspoints for N = 8?")
    w.line("Correct answer: 64", RED).space()
    return w.bytes()


def mixed_style():
    """Missing answer, an image in a question, a table, 'All of the above', letter-reference option,
    math symbols, and a numbering gap."""
    w = Writer().line("Course Z: Week 4").space()
    w.line("1. Look at the diagram and choose.")
    w.image()
    for l, t in zip("abcd", ["Left", "Right", "Up", "All of the above"]):
        w.line(f"{l}) {t}", RED if l == "d" else BLACK, x=90)
    w.space()
    w.line("2. Which statement is true? (no answer marked)")
    for l, t in zip("abcd", ["P", "Q", "R", "S"]):
        w.line(f"{l}) Statement {t}", x=90)
    w.space()
    w.line("3. Consider the prefix table below:")
    for a, b in [("Rule", "Prefix"), ("P1", "0*"), ("P2", "10*"), ("P3", "111*")]:
        y = w.y
        w.page.insert_text((90, y), a, fontsize=11)
        w.page.insert_text((200, y), b, fontsize=11)
        w.y += 16
    for l, t in zip("abcd", ["3 nodes", "5 nodes", "Both A and B", "7 nodes"]):
        w.line(f"{l}) {t}", RED if l == "b" else BLACK, x=90)
    w.space()
    # 4 is missing (numbering gap); 'china-s' is a built-in font that can draw math symbols
    w.line("5. Evaluate \u2211 x for x \u2208 {1, 2} (\u03b1 \u2264 \u03b2)", font="china-s")
    for l, t in zip("abcd", ["3", "5", "9", "1"]):
        w.line(f"{l}) {t}", RED if l == "b" else BLACK, x=90)
    return w.bytes()


def scanned_pdf():
    """Image only, no selectable text."""
    w = Writer()
    w.image(400, 300)
    return w.bytes()


def encrypted_pdf():
    return Writer().line("1. Secret question").bytes(encryption=pymupdf.PDF_ENCRYPT_AES_256,
                                                      owner_pw="owner", user_pw="user")


def make_zip(entries):
    """entries: [(name, bytes)] -> zip bytes."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries:
            zf.writestr(name, data)
    return buf.getvalue()
