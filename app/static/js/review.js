/* Review screen: compare extracted questions with the PDF, fix answers, edit, exclude, reorder. */
(function () {
  "use strict";
  const { api, h, fill, icon, toast, figure } = App;
  const root = document.getElementById("review");
  const uploadId = root.dataset.uploadId;
  let data = null;
  let filter = "all";
  const editing = new Set();

  const STATUS = {
    verified: ["ok", "Verified"],
    needs_review: ["warn", "Needs review"],
    missing_answer: ["bad", "Missing answer"],
    unsupported: ["bad", "Unsupported format"],
    failed: ["bad", "Extraction failed"],
    excluded: ["", "Excluded"],
  };
  const TYPE = { single: "Single correct", multiple: "Multiple correct", numeric: "Numerical", unknown: "Unknown type" };
  const FILTERS = [["all", "All"], ["attention", "Needs attention"], ["verified", "Verified"], ["excluded", "Excluded"]];

  async function load(keepScroll) {
    const y = window.scrollY;
    try {
      data = await api("GET", `/api/uploads/${encodeURIComponent(uploadId)}/review`);
    } catch (e) {
      fill(root, h("div.empty", h("h2", "Couldn't load questions"), h("p", e.message)));
      return;
    }
    render();
    if (keepScroll) window.scrollTo(0, y);
    else if (location.hash) document.querySelector(location.hash)?.scrollIntoView();
  }

  const needsAttention = (q) => ["needs_review", "missing_answer", "unsupported", "failed"].includes(q.status);
  const visible = (q) => filter === "all" || (filter === "attention" && needsAttention(q)) ||
    (filter === "verified" && q.status === "verified") || (filter === "excluded" && q.excluded);

  function render() {
    const all = data.assignments.flatMap((a) => a.questions);
    const attention = all.filter(needsAttention).length;
    fill(root, 
      h("div.dash-head",
        h("div", h("h1", "Check extracted questions"),
          h("p.muted", `${all.length} questions in ${data.assignments.length} assignment(s). ` +
            (attention ? `${attention} need your attention.` : "Everything looks good."))),
        h("div.btn-row",
          h("button.btn.btn-ghost", { type: "button", onclick: approveAll }, icon("check"), "Mark all with answers as checked"),
          h("a.btn", { href: `/u/${uploadId}` }, "Done – go to assignments"))),
      h("p.small.muted", "Correct answers are shown here so you can check them. They stay hidden during practice and exams."),
      h("div.filter-row", { role: "group", "aria-label": "Filter questions" }, FILTERS.map(([k, label]) =>
        h("button", { type: "button", "aria-pressed": String(filter === k), onclick: () => { filter = k; render(); } }, label))),
      h("div.review-grid",
        h("nav.sheet.review-nav", { "aria-label": "Assignments" }, data.assignments.map((a) => {
          const att = a.questions.filter(needsAttention).length;
          return h("a", { href: `#a${a.id}` }, h("span", a.name),
            att ? h("span.pill.warn", String(att)) : h("span.muted.small", String(a.question_count)));
        })),
        h("div", data.assignments.some((a) => a.questions.some(visible))
          ? data.assignments.map(assignmentBlock)
          : h("div.sheet.empty", h("h2", "Nothing here"), h("p.muted", filter === "attention"
            ? "No questions need your attention. You're ready to practise." : "No questions match this filter.")))));
  }

  function assignmentBlock(a) {
    const qs = a.questions.filter(visible);
    if (filter !== "all" && !qs.length) return null;  // keep filtered views short
    return h("section", { id: `a${a.id}` },
      h("div.rq-head",
        h("h2.h-sm", a.name),
        h("span.muted.small", `${a.source_filename} · ${a.question_count} questions · ${a.pages.length} page(s)`)),
      a.warnings.length ? h("div.notice.mt", a.warnings.join(" ")) : null,
      qs.length ? qs.map((q) => questionCard(a, q)) : h("p.muted", "No questions match this filter."));
  }

  function questionCard(a, q) {
    const [cls, txt] = STATUS[q.status] || ["", q.status];
    const qFigs = q.figures.filter((f) => f.kind === "question_figure");
    const eFigs = q.figures.filter((f) => f.kind === "explanation_figure");
    const idx = a.questions.indexOf(q);
    const card = h("article.sheet.rq" + (q.excluded ? ".excluded" : ""), { id: `q${q.id}` },
      h("div.rq-head",
        h("h3", `Question ${q.number}`, h("span.muted.small", `  ${TYPE[q.type] || q.type}`)),
        h("span.pill" + (cls ? "." + cls : ""), txt)),
      q.warnings.length ? h("ul.rq-warn", q.warnings.map((w) => h("li", w))) : null,
      editing.has(q.id) ? editor(q) : readView(q, qFigs, eFigs),
      editing.has(q.id) ? null : h("div.btn-row.mt",
        h("button.btn.btn-small", { type: "button", onclick: () => { editing.add(q.id); render(); } }, icon("edit"), "Edit"),
        (!q.excluded && q.status !== "verified" && q.playable)
          ? h("button.btn.btn-small.btn-ghost", { type: "button", onclick: () => patch(q, { approved: true }, "Marked as checked") }, icon("check"), "Looks right") : null,
        h("button.btn.btn-small.btn-ghost", { type: "button", onclick: () => patch(q, { excluded: !q.excluded }, q.excluded ? "Included again" : "Excluded from practice") },
          q.excluded ? "Include" : "Exclude"),
        h("button.btn.btn-small.btn-quiet", { type: "button", onclick: () => showPage(a, q.source_page) }, icon("file"), `Compare with PDF page ${q.source_page}`),
        h("button.btn.btn-small.btn-quiet", { type: "button", disabled: idx === 0, "aria-label": "Move up", onclick: () => move(a, idx, -1) }, "↑"),
        h("button.btn.btn-small.btn-quiet", { type: "button", disabled: idx === a.questions.length - 1, "aria-label": "Move down", onclick: () => move(a, idx, 1) }, "↓")));
    return card;
  }

  function readView(q, qFigs, eFigs) {
    return h("div",
      q.text ? h("p.rq-text", q.text) : h("p.rq-text.muted", "(no question text found)"),
      qFigs.length ? h("div.rq-figs", qFigs.map((f) => h("figure", figure(f), h("figcaption", "Shown with the question")))) : null,
      q.type === "numeric"
        ? h("p", h("strong", "Answer: "), q.numeric.min === null ? h("span.muted", "not set")
          : (q.numeric.min === q.numeric.max ? String(q.numeric.min) : `${q.numeric.min} to ${q.numeric.max}`))
        : h("ul.rq-opts", q.options.map((o) => h("li" + (o.is_correct ? ".correct" : ""),
          h("span.bubble", o.label), h("span", o.text, o.is_correct ? "  ✓" : "", o.pinned ? h("span.small.muted", "  (stays in place when shuffled)") : null)))),
      q.shuffle_mode === "keep" ? h("p.small.muted", "Options keep their original order because they refer to each other.") : null,
      q.explanation ? h("div.rq-exp", h("strong", "Explanation: "), q.explanation) : h("p.small.muted", "No explanation in the PDF."),
      eFigs.length ? h("div.rq-figs", eFigs.map((f) => h("figure", figure(f), h("figcaption", "Shown after answering")))) : null);
  }

  function editor(q) {
    let type = q.type === "unknown" ? (q.options.length ? "single" : "numeric") : q.type;
    const opts = q.options.map((o) => ({ id: o.id, text: o.text, is_correct: o.is_correct }));
    if (!opts.length && type !== "numeric") opts.push({ text: "", is_correct: false }, { text: "", is_correct: false });
    const wrap = h("div.editor");
    const text = h("textarea", { rows: "4" });
    text.value = q.text;
    const exp = h("textarea", { rows: "3", placeholder: "Optional – shown after answering" });
    exp.value = q.explanation;
    const typeSel = h("select", Object.entries(TYPE).filter(([k]) => k !== "unknown").map(([k, v]) =>
      h("option", { value: k, selected: k === type }, v)));
    const optBox = h("div.stack");
    const numBox = h("div.num3",
      h("label.field", "Correct value", h("input#nv", { type: "text", inputmode: "decimal", value: q.numeric.value ?? "" })),
      h("label.field", "Accept from (optional)", h("input#nmin", { type: "text", inputmode: "decimal", value: q.numeric.min ?? "" })),
      h("label.field", "Accept up to (optional)", h("input#nmax", { type: "text", inputmode: "decimal", value: q.numeric.max ?? "" })));
    const keep = h("input", { type: "checkbox", checked: q.shuffle_mode === "keep" });

    function drawOptions() {
      const multi = typeSel.value === "multiple";
      fill(optBox, ...opts.map((o, i) => {
        const t = h("input", { type: "text", value: o.text, "aria-label": `Option ${String.fromCharCode(65 + i)}`, oninput: (e) => { o.text = e.target.value; } });
        const c = h("input", { type: multi ? "checkbox" : "radio", name: `c${q.id}`, checked: o.is_correct,
          onchange: (e) => { if (!multi) opts.forEach((x) => { x.is_correct = false; }); o.is_correct = e.target.checked; } });
        return h("div.opt-edit", h("span.bubble", String.fromCharCode(65 + i)), t,
          h("div.btn-row", h("label", c, "Correct"),
            h("button.btn.btn-quiet.btn-small", { type: "button", "aria-label": "Remove option", onclick: () => { opts.splice(i, 1); drawOptions(); } }, icon("trash"))));
      }), h("div", h("button.btn.btn-quiet.btn-small", { type: "button", onclick: () => { opts.push({ text: "", is_correct: false }); drawOptions(); } }, "+ Add option")));
    }
    function sync() {
      const numeric = typeSel.value === "numeric";
      optBox.hidden = numeric;
      numBox.hidden = !numeric;
      drawOptions();
    }
    typeSel.addEventListener("change", sync);
    sync();

    async function save() {
      const body = { text: text.value, explanation: exp.value, type: typeSel.value, shuffle_mode: keep.checked ? "keep" : "shuffle" };
      if (typeSel.value === "numeric") {
        body.options = [];
        body.numeric = { value: wrap.querySelector("#nv").value, min: wrap.querySelector("#nmin").value, max: wrap.querySelector("#nmax").value };
        if (!body.numeric.value && !body.numeric.min) return toast("Enter the correct value.", true);
      } else {
        body.options = opts.filter((o) => o.text.trim());
        if (body.options.length < 2) return toast("Add at least two options.", true);
        if (!body.options.some((o) => o.is_correct)) return toast("Tick the correct option.", true);
      }
      try {
        await api("PATCH", `/api/questions/${q.id}`, body);
        editing.delete(q.id);
        toast("Question saved");
        load(true);
      } catch (e) { toast(e.message, true); }
    }

    wrap.append(
      h("label.field", "Question text", text),
      h("label.field", "Question type", typeSel),
      optBox, numBox,
      h("label.consent", keep, h("span", "Keep the original option order (use when options refer to each other by letter)")),
      h("label.field", "Explanation", exp),
      h("div.btn-row",
        h("button.btn", { type: "button", onclick: save }, "Save question"),
        h("button.btn.btn-ghost", { type: "button", onclick: () => { editing.delete(q.id); render(); } }, "Cancel")));
    return wrap;
  }

  async function patch(q, body, msg) {
    try { await api("PATCH", `/api/questions/${q.id}`, body); toast(msg); load(true); }
    catch (e) { toast(e.message, true); }
  }

  async function move(a, idx, dir) {
    const ids = a.questions.map((q) => q.id);
    [ids[idx], ids[idx + dir]] = [ids[idx + dir], ids[idx]];
    try { await api("POST", `/api/assignments/${a.id}/reorder`, { question_ids: ids }); load(true); }
    catch (e) { toast(e.message, true); }
  }

  async function approveAll() {
    try {
      const r = await api("POST", `/api/uploads/${encodeURIComponent(uploadId)}/approve-all`);
      toast(r.approved ? `${r.approved} question(s) marked as checked` : "Nothing left to mark");
      load(true);
    } catch (e) { toast(e.message, true); }
  }

  function showPage(a, page) {
    let current = page;
    const img = h("img.figure", { alt: "" });
    const label = h("strong");
    const prev = h("button.btn.btn-ghost.btn-small", { type: "button", onclick: () => go(-1) }, icon("left"), "Previous");
    const next = h("button.btn.btn-ghost.btn-small", { type: "button", onclick: () => go(1) }, "Next", icon("right"));
    function go(d) {
      current = Math.min(Math.max(1, current + d), a.pages.length);
      const p = a.pages.find((x) => x.page === current);
      img.src = p ? p.url : "";
      img.alt = `${a.name}, page ${current} of the original PDF`;
      label.textContent = `${a.name} · page ${current} of ${a.pages.length}`;
      prev.disabled = current <= 1;
      next.disabled = current >= a.pages.length;
    }
    const close = () => { back.remove(); document.removeEventListener("keydown", onKey); };
    const onKey = (e) => { if (e.key === "Escape") close(); if (e.key === "ArrowLeft") go(-1); if (e.key === "ArrowRight") go(1); };
    const back = h("div.page-viewer", { onclick: (e) => { if (e.target === back) close(); } },
      h("div.pv-in", { role: "dialog", "aria-modal": "true", "aria-label": "Original PDF page" },
        h("div.pv-bar", label, h("div.btn-row", prev, next, h("button.btn.btn-small", { type: "button", onclick: close }, "Close"))),
        img));
    document.body.append(back);
    document.addEventListener("keydown", onKey);
    go(0);
  }

  load();
})();
