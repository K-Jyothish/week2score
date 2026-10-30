"""Question parser: split into questions, options, answers, explanations, figures.

Ported from notebook cells 3b-3d. Functions keep their notebook names where the
behaviour is the same. Changes from the notebook, each driven by real PDFs:

* Question numbers: ``Q1  text`` with no punctuation is accepted (Advanced
  Computer Networks PDFs). Once a document uses the ``Q`` prefix, only
  ``Q``-prefixed lines can start a question, so numbered lists inside a
  question stem ("1. ...") can't be mistaken for new questions. Plain numbers
  must be followed by ``.``/``)``/``:`` and not by a digit (so "1.47" is not
  question 1).
* Gaps in numbering (Q4 -> Q6) start a new question with a warning instead of
  silently merging two questions.
* Answer lines: ``Answer.``/``Correct answer:`` spellings, and letter lists such
  as "A and D", "A, B, and C", "(a) & (c)".
* Red option marks and an answer line that disagree are flagged.
* Black "Explanation:"/"Solution:" text after the answer is used when there is
  no green explanation.
* Figures are returned as PNG bytes (stored in the database) instead of files.
"""
from __future__ import annotations

import difflib
import os
import re
from collections import Counter, defaultdict

import pymupdf

# ------------------------------------------------------------------ patterns
Q_PREFIX_RE = re.compile(r"^\s*Q(?:uestion)?\s*(?:no\.?\s*)?[\.\-]?\s*(\d{1,3})(?!\d)\s*[\.\):\-]?\s*(.*)$", re.I)
Q_PLAIN_RE = re.compile(r"^\s*(\d{1,3})\s*(?:[\.\)](?!\d)|:)\s*(.*)$")
TITLE_RE = re.compile(r"\b(assignment|week|quiz|set|test|exam|practice)\s*[-:]?\s*(\d+)", re.I)
LABEL_RE = re.compile(r"^\(?([a-eA-E])\s*[\.\)]\s*(.*)$")
INLINE_RE = re.compile(r"\(([a-eA-E])\)")
ANSWER_MARK_RE = re.compile(r"^(?:correct\s+)?(ans|answer|solution|accepted answer)\b", re.I)
MARKER_RE = re.compile(
    r"^(?:correct\s+)?(accepted answers?\s*(?:is|are)?|ans(?:wer)?s?(?:\s+is)?|solution|key)\s*[:\-.]?\s*(.*)$", re.I)
EXPLAIN_RE = re.compile(r"^(explanation|solution|reason|justification|detailed solution)\b", re.I)
NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")
RANGE_RE = re.compile(r"(-?\d+(?:\.\d+)?)\s*(?:to|–|-)\s*(-?\d+(?:\.\d+)?)", re.I)
MARKER_ONLY_RE = re.compile(r"^\(?([ivx]+|[a-e]|\d{1,2})[\.\):]$", re.I)
LETTER_FILLER = {"option", "options", "both", "only", "are", "is", "the", "correct", "answer", "answers", "and"}


# ------------------------------------------------------------------ helpers
def is_green(L):
    return all(s["colour"] == "green" for s in L["spans"])


def is_option_style(L):
    return all(s["colour"] == "grey" for s in L["spans"])


def main_colour(L):
    c = Counter()
    for s in L["spans"]:
        c[s["colour"]] += len(s["text"].strip())
    return c.most_common(1)[0][0]


def norm_ans(t):
    return re.sub(r"\s+", " ", t.lower()).strip().strip(" .;:")


def match_qnum(text, style=None):
    """Return (number, rest, style) if the line starts a numbered question.

    ``style`` is 'q' (Q-prefixed) or 'plain'. When given, only that style matches.
    """
    if style in (None, "q"):
        m = Q_PREFIX_RE.match(text)
        if m:
            return int(m.group(1)), m.group(2), "q"
    if style in (None, "plain"):
        m = Q_PLAIN_RE.match(text)
        if m:
            return int(m.group(1)), m.group(2), "plain"
    return None


def strip_qnum(text):
    m = match_qnum(text)
    return m[1] if m else text


# ------------------------------------------------------------------ splitting
def split_questions(lines):
    """A question starts at the NEXT expected number on a non-green, non-red line.

    Returns (title_lines, questions, doc_warnings). Numbering gaps of up to two
    are accepted (with a warning) when the line sits at the same indent as the
    previous question numbers.
    """
    title_lines, questions, warnings = [], [], []
    expected, style, x_ref = 1, None, None
    for L in lines:
        m = match_qnum(L["text"], style)
        starts = False
        if m and not is_green(L) and main_colour(L) != "red":
            num = m[0]
            if num == expected:
                starts = True
            elif questions and expected < num <= expected + 2 and x_ref is not None \
                    and abs(L["x0"] - x_ref) < 20:
                missing = ", ".join(str(n) for n in range(expected, num))
                warnings.append(f"Question number(s) {missing} not found - numbering jumps to {num}")
                questions[-1].setdefault("warnings", []).append(
                    f"The next question number(s) {missing} were not found; check this question's end")
                starts = True
        if starts:
            if style is None:
                style = m[2]
                x_ref = L["x0"]
            questions.append({"number": m[0], "lines": [L], "stem0": m[1], "warnings": []})
            expected = m[0] + 1
        elif questions:
            questions[-1]["lines"].append(L)
        else:
            title_lines.append(L)
    return title_lines, questions, warnings


def set_name(title_lines, header_lines, path):
    """Name like 'Assignment 1' / 'Week 2' from the title area or headers, else a tidied file name."""
    for L in title_lines + header_lines:
        m = TITLE_RE.search(L["text"])
        if m:
            return f"{m.group(1).title()} {int(m.group(2))}"
    stem = os.path.splitext(os.path.basename(path))[0]
    return re.sub(r"[_\-]+", " ", stem).strip()


def course_title(title_lines, header_lines):
    """Text before 'Assignment'/'Week' in the title, e.g. 'Advanced Computer Networks'."""
    for L in title_lines + header_lines:
        m = TITLE_RE.search(L["text"])
        if m and m.start() > 3:
            t = L["text"][:m.start()].strip(" :-–|")
            if 3 <= len(t) <= 120:
                return t
    return None


# ------------------------------------------------------------------ options
def line_chars(L):
    """(char, colour) pairs for a line, whitespace collapsed exactly like L['text']."""
    out = []
    for s in L["spans"]:
        for ch in s["text"]:
            if ch.isspace():
                if out and out[-1][0] != " ":
                    out.append((" ", None))
            else:
                out.append((ch, s["colour"]))
    while out and out[0][0] == " ":
        out.pop(0)
    while out and out[-1][0] == " ":
        out.pop()
    return out


def make_option(label, chars):
    return {"label": label.upper(), "chars": list(chars)}


def finish_option(o):
    """Option text + share of red characters (label excluded)."""
    visible = [c for c in o["chars"] if c[0] != " "]
    red = sum(1 for c in visible if c[1] == "red")
    return {"label": o["label"], "text": "".join(c[0] for c in o["chars"]).strip(),
            "red_ratio": round(red / len(visible), 2) if visible else 0.0}


def close_below(prev, L):
    """True if L sits directly under prev on the same page (a wrapped line)."""
    return L["page"] == prev["page"] and (L["y0"] - prev["y1"]) < max(4, 0.6 * (prev["y1"] - prev["y0"]))


def parse_labelled_options(q):
    """Format with a./b./c./d. (or (A)(B) on one line). Returns (stem, options, rest_lines)."""
    lines = q["lines"]
    stem, options, rest = [], [], []
    state, prev = "stem", None
    for idx, L in enumerate(lines):
        text, green = L["text"], is_green(L)
        m = LABEL_RE.match(text)
        if state == "stem":
            inline = list(INLINE_RE.finditer(text))
            if idx > 0 and not green and len(inline) >= 2 and inline[0].group(1).lower() == "a":
                chars = line_chars(L)
                if inline[0].start() > 0:
                    stem.append(text[:inline[0].start()].strip())
                for k, mm in enumerate(inline):
                    end = inline[k + 1].start() if k + 1 < len(inline) else len(chars)
                    options.append(make_option(mm.group(1), chars[mm.end():end]))
                state = "rest"
            elif idx > 0 and not green and m and m.group(1).lower() == "a":
                options.append(make_option("a", line_chars(L)[m.start(2):]))
                state = "options"
            else:
                stem.append(q["stem0"] if idx == 0 else text)
        elif state == "options":
            nxt = chr(ord(options[-1]["label"].lower()) + 1)
            if not green and m and m.group(1).lower() == nxt:
                options.append(make_option(nxt, line_chars(L)[m.start(2):]))
            elif not green and not ANSWER_MARK_RE.match(text) and close_below(prev, L):
                options[-1]["chars"] += [(" ", None)] + line_chars(L)
            else:
                state = "rest"
                rest.append(L)
        else:
            rest.append(L)
        prev = L
    return "\n".join(s for s in stem if s), [finish_option(o) for o in options], rest


def fix_stray_o(text, doc_text):
    """Drop a leading 'O' (radio-button artifact) if the word without it appears elsewhere."""
    m = re.match(r"^O([A-Z][\w\-]*)", text)
    if not m:
        return text, False
    others = doc_text.replace(text, "")
    without_o = re.search(r"\b" + re.escape(m.group(1)) + r"\b", others)
    with_o = re.search(r"\b" + re.escape("O" + m.group(1)) + r"\b", others)
    return (text[1:], True) if without_o and not with_o else (text, False)


def parse_unlabelled_options(q, doc_text):
    """Quiz-portal format: options are grey lines without labels, separated by big gaps."""
    lines = q["lines"]
    stem, opts, rest, prev_opt = [], [], [], None
    for idx, L in enumerate(lines):
        if is_option_style(L) and not rest:
            if prev_opt and L["page"] == prev_opt["page"] and L["y0"] - prev_opt["y1"] < 20:
                opts[-1]["chars"] += [(" ", None)] + line_chars(L)  # wrapped option line
            else:
                opts.append(make_option(chr(ord("a") + len(opts)), line_chars(L)))
            prev_opt = L
        elif opts or rest:
            rest.append(L)
        else:
            stem.append(q["stem0"] if idx == 0 else L["text"])
    options, warnings = [finish_option(o) for o in opts], []
    for o in options:
        o["text"], fixed = fix_stray_o(o["text"], doc_text)
        if fixed:
            warnings.append(f"Removed stray 'O' from option {o['label']}")
    return "\n".join(stem), options, rest, warnings


# ------------------------------------------------------------------ answers
def find_marker(lines):
    """Index of the first answer line + its text (with wrapped continuation lines)."""
    for k, L in enumerate(lines):
        m = MARKER_RE.match(L["text"])
        if m and k > 0:
            text, prev = m.group(2), L
            for L2 in lines[k + 1:]:
                if (main_colour(L2) == main_colour(L) and L2["page"] == prev["page"]
                        and L2["y0"] - prev["y1"] < 20 and not MARKER_RE.match(L2["text"])
                        and not EXPLAIN_RE.match(L2["text"])):
                    text, prev = text + " " + L2["text"], L2
                else:
                    break
            return k, text.strip()
    return None, None


def parse_numeric(text):
    t = re.sub(r"type\s*:\s*numeric\s*:?", "", text, flags=re.I)
    t = t.replace("−", "-").replace(",", "")
    nums = NUM_RE.findall(t)
    if not nums:
        return None
    v, r = float(nums[0]), RANGE_RE.search(t)
    lo, hi = (float(r.group(1)), float(r.group(2))) if r else (v, v)
    return {"value": v, "min": min(lo, hi), "max": max(lo, hi)}


def letter_list(answer_text, labels):
    """'A and D' / 'a, b, and c' / '(a) & (c)' / 'Option B' -> ['A', 'D'], else None."""
    a = answer_text.lower()
    tokens = [t for t in re.split(r"[\s,&/;+]+", a) if t]
    tokens = [t.strip("().") for t in tokens if t.strip("().") not in LETTER_FILLER]
    if not tokens or not all(re.fullmatch(r"[a-e]", t) for t in tokens):
        return None
    found = sorted({t.upper() for t in tokens})
    return found if all(f in labels for f in found) else None


def match_options(ans_text, options):
    """Match answer text to option labels. Returns (labels, how) - how is 'letter', 'text' or 'fuzzy'."""
    labels = {o["label"] for o in options}
    a = norm_ans(ans_text)
    letters = letter_list(a, labels)
    if letters:
        return letters, "letter"
    m = re.match(r"^\(?([a-e])\)?[\.\):]\s+(.+)$", a)  # 'c) 21' or 'c. Immediate addressing'
    if m and m.group(1).upper() in labels:
        return [m.group(1).upper()], "letter"
    hits = [o["label"] for o in options if norm_ans(o["text"]) and
            re.search(r"(?<!\w)" + re.escape(norm_ans(o["text"])) + r"(?!\w)", a)]
    if hits:
        return hits, "text"
    ratio = lambda x, y: difflib.SequenceMatcher(None, norm_ans(x), norm_ans(y)).ratio()  # noqa: E731
    numbers = lambda t: re.findall(r"\d+", t)  # noqa: E731
    fuzzy = []
    for part in [p for p in re.split(r"[,;]", a) if p.strip()]:
        pool = [o for o in options if numbers(o["text"]) == numbers(part)] or options
        best = max(pool, key=lambda o: ratio(part, o["text"]))
        if ratio(part, best["text"]) >= 0.8:
            fuzzy.append(best["label"])
    return sorted(set(fuzzy)), "fuzzy"


def detect_answer(q):
    """Return (type, answer, source). type: single / multiple / numeric / unknown."""
    opts, warn = q["options"], q["warnings"]
    red = [o["label"] for o in opts if o["red_ratio"] > 0.5]
    k, text = find_marker(q["lines"])
    if red:
        if k is not None and text:
            labels, how = match_options(text, opts)
            if labels and how != "fuzzy" and set(labels) != set(red):
                warn.append(f"Red-marked option(s) {', '.join(red)} disagree with the answer line "
                            f"'{text[:40]}' - please check")
        return ("multiple" if len(red) > 1 else "single"), red, "red text"
    if k is None:
        warn.append("No answer found")
        return "unknown", None, None
    if opts:
        labels, how = match_options(text, opts)
        if not labels:
            num = parse_numeric(text) if re.fullmatch(r"[\s\d.,\-–to]+", text, re.I) else None
            if num and not any(NUM_RE.search(o["text"]) for o in opts):
                warn.append("Answer is a number but the question has options - check the question type")
                return "numeric", num, "answer line"
            warn.append(f"Answer not matched to any option: '{text[:60]}'")
            return "unknown", None, "answer line"
        if how == "fuzzy":
            warn.append(f"Fuzzy-matched answer '{text[:40]}' -> {labels}")
        return ("multiple" if len(labels) > 1 else "single"), labels, "answer line"
    num = parse_numeric(text)
    if num:
        return "numeric", num, "answer line"
    warn.append(f"Could not read answer: '{text[:60]}'")
    return "unknown", None, "answer line"


# ------------------------------------------------------------------ explanations
def smart_join(lines, right_margin):
    """Join a line to the previous one only if the previous line was wrapped at the margin."""
    out, prev = "", None
    for L in lines:
        t = L["text"].strip()
        if not t:
            continue
        wrapped = prev is not None and prev["x1"] >= 0.85 * right_margin and (
            re.search(r"[A-Za-z,\-%]$", prev["text"].strip()) or t[0].islower())
        out = t if not out else out + (" " if wrapped else "\n") + t
        prev = L
    return out


def get_explanation(q, right_margin):
    """Green text after the options; otherwise black text after the answer that starts
    with 'Explanation'/'Solution'."""
    green = [L for L in q["rest"] if main_colour(L) == "green" and id(L) not in q["figure_lines"]]
    if green:
        return smart_join(green, right_margin) or None
    k, _ = find_marker(q["lines"])
    if k is None:
        return None
    after = [L for L in q["lines"][k + 1:] if id(L) not in q["figure_lines"] and main_colour(L) != "red"]
    if after and EXPLAIN_RE.match(after[0]["text"]):
        text = smart_join(after, right_margin)
        text = re.sub(r"^(explanation|solution|reason|justification|detailed solution)\s*[:\-.]?\s*",
                      "", text, flags=re.I)
        return text.strip() or None
    return None


# ------------------------------------------------------------------ figures
def has_colour(reg, colours):
    return any(s["colour"] in colours for L in reg["lines"] for s in L["spans"])


def table_regions(lines, tol=4):
    """Regions where >= 2 rows each have >= 2 real pieces side by side (markers like 'I.' don't count)."""
    by_page = defaultdict(list)
    for L in lines:
        by_page[L["page"]].append(L)
    regions = []
    for p, ls in by_page.items():
        rows = []
        for L in sorted(ls, key=lambda L: (L["y0"], L["x0"])):
            if rows and abs(rows[-1][0]["y0"] - L["y0"]) < tol:
                rows[-1].append(L)
            else:
                rows.append([L])
        multi = [k for k, r in enumerate(rows)
                 if sum(not MARKER_ONLY_RE.match(L["text"]) for L in r) >= 2]
        groups, cur = [], []
        for k in multi:
            if cur and k - cur[-1] > 3:
                groups.append(cur)
                cur = []
            cur.append(k)
        if cur:
            groups.append(cur)
        for g in groups:
            if len(g) < 2:
                continue
            members = [L for r in rows[g[0]:g[-1] + 1] for L in r]
            rect = pymupdf.Rect(min(L["x0"] for L in members), min(L["y0"] for L in members),
                                max(L["x1"] for L in members), max(L["y1"] for L in members))
            regions.append({"page": p, "rect": rect, "lines": members})
    return regions


def crop_png(doc, page_no, rect, page_lines, grow=True, pad=6, dpi=200):
    """PNG of part of a page.

    - grow: extend to table borders / cell shading drawn around the text
    - text lines just above/below the figure are kept out of the picture
    Returns {'png': bytes, 'width': points} (width is used to show it at true size).
    """
    page = doc[page_no - 1]
    W_, H_ = page.rect.width, page.rect.height
    r = pymupdf.Rect(rect)
    if grow:
        drawings = [d["rect"] + (-1, -1, 1, 1) for d in page.get_drawings()]
        drawings = [d for d in drawings if d.width < 0.9 * W_ and d.height < 0.9 * H_]
        for _ in range(3):
            near = r + (-25, -25, 25, 25)
            for dr in drawings:
                if dr.intersects(near):
                    r |= dr
    clip = (r + (-pad, -pad, pad, pad)) & page.rect
    neighbours = [pymupdf.Rect(L["x0"], L["y0"], L["x1"], L["y1"]) for L in page_lines if L["page"] == page_no]
    neighbours += [pymupdf.Rect(im["bbox"]) for im in page.get_image_info()]
    for lr in neighbours:  # trim neighbouring text/images out of the crop
        cy = (lr.y0 + lr.y1) / 2
        if r.y0 <= cy <= r.y1 or not lr.intersects(clip):
            continue
        if cy < r.y0:
            clip.y0 = max(clip.y0, lr.y1 + 0.5)
        else:
            clip.y1 = min(clip.y1, lr.y0 - 0.5)
    if clip.is_empty or clip.width < 2 or clip.height < 2:
        return None
    pix = page.get_pixmap(clip=clip, dpi=dpi)
    return {"png": pix.tobytes("png"), "width": round(clip.width, 1), "page": page_no}


def content_images(doc):
    """Embedded images that are not logos or divider lines: [(page, rect)]."""
    out = []
    for pno, page in enumerate(doc, 1):
        for img in page.get_image_info():
            r = pymupdf.Rect(img["bbox"])
            if r.height >= 10 and not (r.y0 < 110 and r.width < 100):
                out.append((pno, r))
    return out


def reveals_answer(reg, q):
    """True if a figure contains the answer value / correct option text."""
    a = q["answer"]
    if isinstance(a, dict):
        targets = {f"{a['value']:g}"}
    elif isinstance(a, list):
        targets = {norm_ans(o["text"]) for o in q["options"] if o["label"] in a and norm_ans(o["text"])}
    else:
        return False
    text = norm_ans(" ".join(L["text"] for L in reg["lines"]))
    return any(re.search(r"(?<![\w.])" + re.escape(t) + r"(?![\w.])", text) for t in targets)


def add_figures(doc, q, page_lines):
    """Tables/diagrams drawn with text -> pictures, on the question or explanation side."""
    q["question_figures"], q["explanation_figures"], q["figure_lines"] = [], [], set()
    rest_ids = {id(L) for L in q["rest"]}
    q_side = [L for L in q["lines"] if id(L) not in rest_ids]
    for side, part in [("question", q_side), ("explanation", q["rest"])]:
        for reg in table_regions(part):
            target = side
            if side == "question" and has_colour(reg, {"red"}):
                q["warnings"].append("Table in question contains red text - kept as text")
                continue
            if side == "question" and reveals_answer(reg, q):
                target = "explanation"
                q["warnings"].append("Question figure shows the answer - moved to explanation")
            elif side == "explanation" and not has_colour(reg, {"red", "green"}):
                q["warnings"].append("Figure after the answer may belong to the question - please check")
            fig = crop_png(doc, reg["page"], reg["rect"], page_lines)
            if fig:
                q[f"{target}_figures"].append(fig)
            q["figure_lines"] |= {id(L) for L in reg["lines"]}


def add_embedded_images(doc, questions, page_lines):
    """Real images in the PDF go to the question they appear in (question or explanation side)."""
    for pno, r in content_images(doc):
        owner = None
        for q in questions:
            if (q["lines"][0]["page"], q["lines"][0]["y0"]) <= (pno, r.y0):
                owner = q
        if owner:
            rest_start = (owner["rest"][0]["page"], owner["rest"][0]["y0"]) if owner["rest"] else (999, 0)
            side = "explanation" if (pno, r.y0) >= rest_start else "question"
            fig = crop_png(doc, pno, r, page_lines, grow=False, pad=2)
            if fig:
                owner[f"{side}_figures"].append(fig)


def stem_lines(q):
    """Question-text lines: before options/answer, not green, not shown as a figure."""
    rest_ids, out = {id(L) for L in q["rest"]}, []
    for idx, L in enumerate(q["lines"]):
        if id(L) in rest_ids:
            break
        if idx > 0 and q["options"]:
            m = LABEL_RE.match(L["text"])
            if (m and m.group(1).lower() == "a") or len(INLINE_RE.findall(L["text"])) >= 2 or is_option_style(L):
                break
        if idx > 0 and MARKER_RE.match(L["text"]):
            break
        if is_green(L) or id(L) in q["figure_lines"] or main_colour(L) == "red":
            continue
        out.append(dict(L, text=q["stem0"]) if idx == 0 else L)
    return out


# ------------------------------------------------------------------ one document
def parse_document(doc, path):
    """Parse one open PDF. Returns a dict with name, course, questions and warnings.

    Each question dict has: number, type, question, options [{label, text}],
    answer (list of labels | {value,min,max} | None), answer_source,
    explanation, question_figures, explanation_figures, page, warnings.
    """
    from .reader import read_pdf_lines

    kept, removed, has_text = read_pdf_lines(doc)
    if not has_text:
        return {"name": set_name([], [], path), "course": None, "questions": [],
                "warnings": ["No selectable text found - this looks like a scanned PDF. "
                             "Scanned PDFs are not supported yet."],
                "unsupported": True}
    title_lines, questions, doc_warnings = split_questions(kept)
    right_margin = max(L["x1"] for L in kept) if kept else 1
    doc_text = "\n".join(L["text"] for L in kept)
    for q in questions:
        q["stem"], q["options"], q["rest"] = parse_labelled_options(q)
        if not q["options"]:
            stem, opts, rest, w = parse_unlabelled_options(q, doc_text)
            if opts:
                q["stem"], q["options"], q["rest"] = stem, opts, rest
                q["warnings"] += w
        q["type"], q["answer"], q["answer_source"] = detect_answer(q)
        if not q["options"] and q["type"] == "numeric":
            k, _ = find_marker(q["lines"])
            q["rest"] = q["lines"][k:]
        add_figures(doc, q, kept)
        q["explanation"] = get_explanation(q, right_margin)
    add_embedded_images(doc, questions, kept)

    records = []
    for q in questions:
        text = smart_join(stem_lines(q), right_margin).strip()
        if not text and not q["question_figures"]:
            q["warnings"].append("Question text not found")
        if q["type"] in ("single", "multiple") and len(q["options"]) < 2:
            q["warnings"].append("Fewer than two options were found")
        records.append({
            "number": q["number"], "type": q["type"], "question": text,
            "options": [{"label": o["label"], "text": o["text"]} for o in q["options"]],
            "answer": q["answer"], "answer_source": q["answer_source"],
            "explanation": q["explanation"],
            "question_figures": q["question_figures"],
            "explanation_figures": q["explanation_figures"],
            "page": q["lines"][0]["page"],
            "warnings": list(dict.fromkeys(q["warnings"])),
        })
    if not records:
        doc_warnings.append("No numbered questions were found in this PDF")
    return {"name": set_name(title_lines, removed, path), "course": course_title(title_lines, removed),
            "questions": records, "warnings": doc_warnings, "unsupported": False}


def apply_corrections(records, corrections, set_id):
    """Manual fixes keyed by question number for one document (kept from the notebook;
    the web app does this through the review screen instead)."""
    for r in records:
        fix = corrections.get(f"{set_id}-{r['number']}")
        if not fix:
            continue
        for k, v in fix.items():
            if k == "options":
                for o in r["options"]:
                    o["text"] = v.get(o["label"], o["text"])
            elif k != "note":
                r[k] = v
        r["warnings"].append("Manually corrected: " + fix.get("note", ""))
    return records
