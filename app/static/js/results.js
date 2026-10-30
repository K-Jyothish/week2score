/* Results: score ring, counts, per-assignment bars, answer strip and follow-up practice. */
(function () {
  "use strict";
  const { api, h, fill, toast, fmtDuration, pct, fmtDate } = App;
  const root = document.getElementById("results");
  const quizId = root.dataset.quizId;
  const NS = "http://www.w3.org/2000/svg";

  function svg(tag, attrs, ...kids) {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
    kids.forEach((k) => el.append(k instanceof Node ? k : document.createTextNode(k)));
    return el;
  }

  function ring(value, label) {
    const r = 66, c = 2 * Math.PI * r;
    const v = value === null ? 0 : value;
    return svg("svg", { class: "ring", viewBox: "0 0 160 160", role: "img", "aria-label": `${label}: ${pct(value)}` },
      svg("circle", { class: "track", cx: 80, cy: 80, r }),
      svg("circle", { class: "val", cx: 80, cy: 80, r, "stroke-dasharray": `${(c * v) / 100} ${c}` }),
      svg("text", { x: 80, y: 74 }, pct(value)),
      svg("text", { x: 80, y: 102, class: "sub" }, label));
  }

  async function load() {
    let d;
    try { d = await api("GET", `/api/quizzes/${encodeURIComponent(quizId)}/results`); }
    catch (e) {
      if (e.code === "not_submitted") { window.location.href = `/quiz/${quizId}`; return; }
      fill(root, h("div.empty", h("h2", "Results not available"), h("p", e.message)));
      return;
    }
    const r = d.results;
    const stat = (v, label, cls) => h("div.stat" + (cls ? "." + cls : ""), h("b", String(v)), h("span", label));
    const retryBtn = (which, label, n) => n ? h("button.btn" + (which === "all" ? "" : ".btn-ghost"),
      { type: "button", onclick: () => retry(which) }, label) : null;
    const wrong = r.incorrect, skipped = r.unanswered, marked = r.items.filter((i) => i.marked).length;

    fill(root, 
      h("div.dash-head",
        h("div", h("h1", d.mode === "exam" ? "Exam results" : "Practice results"),
          h("p.muted", `${d.title} · finished ${fmtDate(d.submitted_at)}` + (r.auto_submitted ? " · submitted automatically when time ran out" : ""))),
        h("div.btn-row",
          h("a.btn.btn-ghost", { href: `/quiz/${quizId}#q0` }, "Review answers"),
          h("a.btn.btn-ghost", { href: `/u/${d.upload_id}` }, "Back to assignments"))),
      h("section.sheet.result-hero",
        ring(r.accuracy, "accuracy"),
        h("div",
          h("p", h("strong", `${r.correct} of ${r.attempted} attempted questions correct`),
            ` – accuracy ${pct(r.accuracy)}. Overall you scored ${r.correct} of ${r.total} (${pct(r.score)}).`),
          h("div.stat-grid",
            stat(r.total, "questions"), stat(r.attempted, "attempted"), stat(r.correct, "correct", "ok"),
            stat(r.incorrect, "incorrect", "bad"), stat(r.unanswered, "unanswered"),
            stat(fmtDuration(r.time_taken), r.time_limit ? `of ${fmtDuration(r.time_limit)} used` : "time taken")))),
      h("p.small.muted.mt", "Accuracy counts only the questions you answered. Score counts every question in the session."),
      h("section.section",
        h("h2.h-sm", "Keep practising"),
        h("div.btn-row",
          retryBtn("incorrect", `Retry ${wrong} incorrect`, wrong),
          retryBtn("unanswered", `Answer ${skipped} skipped`, skipped),
          retryBtn("incorrect_unanswered", "Incorrect and skipped together", wrong && skipped ? wrong + skipped : 0),
          retryBtn("marked", `Practise ${marked} marked`, marked),
          retryBtn("all", "Retry everything (new option order)", r.total))),
      h("section",
        h("h2.h-sm", "By assignment"),
        h("div.sheet.processing-card.bars", r.assignments.map((a) => h("div.bar-row",
          h("span", a.name),
          h("div.bar", { role: "img", "aria-label": `${a.correct} correct, ${a.incorrect} incorrect, ${a.total - a.attempted} unanswered of ${a.total}` },
            h("span.c", { style: `width:${(a.correct / a.total) * 100}%` }),
            h("span.w", { style: `width:${(a.incorrect / a.total) * 100}%` })),
          h("span.small", `${a.correct}/${a.total}`))))),
      h("section.section",
        h("h2.h-sm", "Question by question"),
        h("div.answer-strip", r.items.map((it) => h("a.nb" + (it.is_correct === true ? ".correct" : it.is_correct === false ? ".wrong" : ".visited") + (it.marked ? ".marked" : ""),
          { href: `/quiz/${quizId}#q${it.position}`, "aria-label": `Question ${it.position + 1}: ${it.is_correct === true ? "correct" : it.is_correct === false ? "incorrect" : "not answered"}` },
          String(it.position + 1)))),
        h("p.small.muted.mt", "Green is correct, red is incorrect, white was not answered. Select a number to see that question with its explanation.")));
  }

  async function retry(which) {
    try {
      const r = await api("POST", `/api/quizzes/${encodeURIComponent(quizId)}/retry`, { which });
      window.location.href = `/quiz/${encodeURIComponent(r.id)}`;
    } catch (e) { toast(e.message, true); }
  }

  load();
})();
