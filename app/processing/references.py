"""Options that refer to other options.

Shuffling must not change what an option means:

* Position words ("All of the above", "None of these", "Both of the above")
  -> the option is *pinned* to its original position; the others shuffle around it.
* An option made only of other options' letters ("Both A and C", "(a) & (c) only",
  "A and B") -> the letters are rewritten to the shuffled display letters at render
  time, using the option's ``ref_labels`` and ``ref_template``.
* Any other mention of an option letter we can't safely rewrite
  ("Option A is wrong because ...") -> the whole question keeps its original order.
"""
from __future__ import annotations

import re

POSITION_RE = re.compile(
    r"\b(of\s+the\s+above|of\s+these|of\s+them|above|below|previous\s+options?|preceding)\b", re.I)
WORD_RE = re.compile(r"\(?\b[A-Za-z]+\b\)?|[,&/]")
FILLER = {"both", "only", "and", "or", "option", "options", "are", "is", "the", "correct", "true", "all"}
UNSAFE_RE = [
    re.compile(r"\b(?:options?|choices?)\s*\(?([A-E])\)?(?![\w])", re.I),
    re.compile(r"\(([a-eA-E])\)"),
    re.compile(r"(?<![\w'])([A-E])\s*(?:,|and|&|or)\s*([A-E])(?![\w'])"),
]


def analyse_option(text: str, labels: set[str]):
    """Return dict(pinned, ref_labels, ref_template, unsafe) for one option text."""
    out = {"pinned": False, "ref_labels": None, "ref_template": None, "unsafe": False}
    if POSITION_RE.search(text):
        out["pinned"] = True
    # pure letter-list option: every word is a filler or a single letter that is another option's label
    tokens = re.findall(r"\(?[A-Za-z]+\)?|[,&/]", text)
    letters = []
    pure = bool(tokens)
    fillers = 0
    for t in tokens:
        bare = t.strip("()")
        if bare.lower() in FILLER or bare in {",", "&", "/"}:
            fillers += 1
            continue
        if len(bare) == 1 and bare.upper() in labels and (bare.isupper() or t.startswith("(")):
            letters.append(bare.upper())
            continue
        pure = False
        break
    # a lone letter ("C" as in the C language) is content, not a reference
    if pure and letters and (len(letters) >= 2 or fillers):
        i = 0

        def repl(m):
            nonlocal i
            i += 1
            return f"{m.group(1)}{{{i - 1}}}{m.group(3)}"
        tpl = re.sub(r"(\(?)\b([A-Ea-e])\b(\)?)", repl, text)
        out["ref_labels"] = letters
        out["ref_template"] = tpl
        return out
    if not out["pinned"]:
        for rx in UNSAFE_RE:
            for m in rx.finditer(text):
                if any(g and g.upper() in labels for g in m.groups()):
                    out["unsafe"] = True
    return out


STEM_NAMES_RE = re.compile(r"(?<![\w'])([A-E])\s*(?:,|and|&)\s*([A-E])(?![\w'])")


def analyse_question(options, stem: str = ""):
    """options: list of dicts with 'label' and 'text'.

    Returns (per_option_info, shuffle_mode, warning_or_None). shuffle_mode is
    'shuffle' or 'keep'. If the question stem itself names things with capital
    letters ("data words A, B, C and D"), letters in the options are those names,
    not references to other options.
    """
    labels = {o["label"] for o in options}
    if stem and STEM_NAMES_RE.search(stem):
        info = [{"pinned": bool(POSITION_RE.search(o["text"] or "")), "ref_labels": None,
                 "ref_template": None, "unsafe": False} for o in options]
        return info, "shuffle", None
    info = [analyse_option(o["text"] or "", labels) for o in options]
    if any(i["unsafe"] for i in info):
        return info, "keep", "An option mentions another option by its letter - original option order kept"
    return info, "shuffle", None


def render_reference(template: str, ref_labels: list[str], label_map: dict[str, str]) -> str:
    """Fill a reference template with display letters. label_map: original label -> display label."""
    try:
        return template.format(*[label_map.get(l, l) for l in ref_labels])
    except (IndexError, KeyError, ValueError):
        return template
