/* Dashboard: processing progress, then assignments, session planner and recent attempts. */
(function () {
  "use strict";
  const { api, h, fill, icon, toast, confirmDialog, fmtDate, pct } = App;
  const root = document.getElementById("dash");
  const uploadId = root.dataset.uploadId;
  let data = null;
  const selected = new Set();

  const STATUS = {
    ready: ["ok", "Ready"],
    needs_review: ["warn", "Check suggested"],
    action_needed: ["bad", "Needs fixing"],
    failed: ["bad", "No questions"],
  };

  async function load() {
    try {
      data = await api("GET", `/api/uploads/${encodeURIComponent(uploadId)}`);
    } catch (e) {
      fill(root, h("div.empty", h("h2", "Couldn't load this upload"), h("p", e.message)));
      return;
    }
    if (data.status === "queued" || data.status === "processing") {
      renderProcessing();
      setTimeout(load, 1200);
      return;
    }
    if (data.status === "failed") return renderFailed();
    if (!selected.size) data.assignments.forEach((a) => a.playable_count && selected.add(a.id));
    render();
    loadHistory();
  }

  function filesTable(files) {
    if (!files || !files.length) return null;
    const label = { ok: ["ok", "Read"], failed: ["bad", "Failed"], unsupported: ["warn", "Unsupported"], skipped: ["", "Skipped"] };
    return h("table.files-table",
      h("tbody", files.map((f) => {
        const [cls, txt] = label[f.status] || ["", f.status];
        return h("tr", h("td", f.filename), h("td", h("span.pill" + (cls ? "." + cls : ""), txt)),
          h("td.muted", f.message || (f.pages ? `${f.pages} page${f.pages === 1 ? "" : "s"}` : "")));
      })));
  }

  function renderProcessing() {
    fill(root, 
      h("div.page-head", h("h1", "Reading your PDFs"),
        h("p", "This usually takes a few seconds per file. You can leave this page open – it updates by itself.")),
      h("div.sheet.processing-card",
        h("div.btn-row", h("span.spinner"), h("strong", data.message || "Working…")),
        h("div.progress", { role: "progressbar", "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": String(data.progress) },
          h("span", { style: `width:${data.progress}%` })),
        h("p.small.muted", `${data.progress}% done`)));
  }

  function renderFailed() {
    fill(root, 
      h("div.page-head", h("h1", "We couldn't use these files"), h("p", data.message || "")),
      h("div.sheet.processing-card",
        filesTable(data.files),
        h("div.btn-row.mt",
          h("a.btn", { href: "/upload" }, "Upload different files"),
          h("button.btn.btn-danger", { type: "button", onclick: removeUpload }, "Delete this upload"))));
  }

  function attemptText(last) {
    if (!last) return null;
    return h("span", `Last ${last.mode}: ${last.correct}/${last.total} · ${fmtDate(last.when)}`);
  }

  function assignmentRow(a) {
    const [cls, txt] = STATUS[a.status] || ["", a.status];
    const held = a.question_count - a.playable_count;
    const box = h("input", { type: "checkbox", "aria-label": `Include ${a.name}`, checked: selected.has(a.id),
      disabled: !a.playable_count,
      onchange: (e) => { e.target.checked ? selected.add(a.id) : selected.delete(a.id); updatePlanner(); } });
    return h("li.a-row",
      box,
      h("div",
        h("h3", a.name),
        h("div.a-meta",
          h("span", `${a.question_count} question${a.question_count === 1 ? "" : "s"}`),
          h("span.pill." + cls, txt),
          held ? h("span", `${held} held back until fixed`) : null,
          attemptText(a.last_attempt))),
      h("div.a-actions",
        h("button.btn.btn-small", { type: "button", disabled: !a.playable_count, onclick: () => start({ assignment_ids: [a.id], mode: "practice" }) }, "Practice"),
        h("button.btn.btn-small.btn-ghost", { type: "button", disabled: !a.playable_count, onclick: () => start({ assignment_ids: [a.id], mode: "exam" }) }, "Exam"),
        h("a.btn.btn-small.btn-quiet", { href: `/u/${uploadId}/review#a${a.id}` }, "Review")));
  }

  function render() {
    const total = data.assignments.reduce((n, a) => n + a.question_count, 0);
    const playable = data.assignments.reduce((n, a) => n + a.playable_count, 0);
    const attention = data.assignments.filter((a) => a.status === "action_needed").length;
    const problemFiles = (data.files || []).filter((f) => f.status !== "ok");

    fill(root, 
      h("div.dash-head",
        h("div",
          h("h1", data.title),
          h("p.muted", `${data.assignments.length} assignment${data.assignments.length === 1 ? "" : "s"} · ${total} questions · uploaded ${fmtDate(data.created_at)}`)),
        h("div.btn-row",
          h("a.btn.btn-ghost", { href: `/u/${uploadId}/review` }, icon("eye"), "Check extracted questions"),
          h("button.btn.btn-danger", { type: "button", onclick: removeUpload }, "Delete"))),
      attention ? h("div.notice.mt", `${total - playable} question(s) have no answer we could read and are held back. `,
        h("a", { href: `/u/${uploadId}/review` }, "Fix or exclude them"), " to include them.") : null,
      h("div.dash-grid.mt",
        h("div",
          h("div.sheet", h("ul.a-list", data.assignments.map(assignmentRow))),
          problemFiles.length ? h("details.sheet.mt", { class: "processing-card" },
            h("summary", `${problemFiles.length} file(s) skipped or with problems`), filesTable(problemFiles)) : null,
          h("section.mt", h("h2.h-sm", "Recent attempts"), h("div#history.sheet.processing-card", h("p.muted", "Loading…")))),
        planner()));
    updatePlanner();
  }

  function planner() {
    const mode = (v, label, checked) => h("label", h("input", { type: "radio", name: "mode", value: v, checked }), label);
    return h("aside.sheet.planner", { "aria-label": "Start a session" },
      h("h2", "Build a session"),
      h("div.stack",
        h("div", h("div.count#plan-count", "0"), h("span.muted#plan-label", "questions selected")),
        h("div.seg", { role: "radiogroup", "aria-label": "Mode" }, mode("practice", "Practice", true), mode("exam", "Exam")),
        h("label.field#timer-field", { hidden: true }, "Time limit in minutes (exam only, blank = untimed)",
          h("input#plan-timer", { type: "number", min: "1", max: "600", inputmode: "numeric", placeholder: "Untimed" })),
        h("label.field", "Random questions (optional)",
          h("input#plan-random", { type: "number", min: "1", inputmode: "numeric", placeholder: "Use all", oninput: updatePlanner })),
        h("label.consent", h("input#plan-shuffle", { type: "checkbox" }), h("span", "Shuffle question order too")),
        h("button.btn.btn-big#plan-start", { type: "button", onclick: startPlanned }, "Start"),
        h("div.btn-row",
          h("button.btn.btn-quiet.btn-small", { type: "button", onclick: () => { data.assignments.forEach((a) => a.playable_count && selected.add(a.id)); render(); } }, "Select all"),
          h("button.btn.btn-quiet.btn-small", { type: "button", onclick: () => { selected.clear(); render(); } }, "Clear")),
        data.bookmark_count ? h("button.btn.btn-ghost", { type: "button", onclick: () => start({ source: "bookmarks", mode: "practice" }) },
          icon("bookmark"), `Practise ${data.bookmark_count} bookmarked`) : null));
  }

  function updatePlanner() {
    const count = data.assignments.filter((a) => selected.has(a.id)).reduce((n, a) => n + a.playable_count, 0);
    const rnd = parseInt(document.getElementById("plan-random")?.value, 10);
    const shown = rnd > 0 ? Math.min(rnd, count) : count;
    const c = document.getElementById("plan-count");
    if (!c) return;
    c.textContent = shown;
    document.getElementById("plan-label").textContent =
      `question${shown === 1 ? "" : "s"} from ${selected.size} assignment${selected.size === 1 ? "" : "s"}`;
    document.getElementById("plan-start").disabled = !count;
  }

  function startPlanned() {
    const mode = document.querySelector('input[name="mode"]:checked').value;
    start({
      mode,
      assignment_ids: data.assignments.filter((a) => selected.has(a.id)).map((a) => a.id),
      random_count: document.getElementById("plan-random").value || null,
      shuffle_questions: document.getElementById("plan-shuffle").checked,
      time_limit_minutes: mode === "exam" ? document.getElementById("plan-timer").value || null : null,
    });
  }

  async function start(body) {
    try {
      const r = await api("POST", "/api/quizzes", Object.assign({ upload_id: uploadId }, body));
      window.location.href = `/quiz/${encodeURIComponent(r.id)}`;
    } catch (e) { toast(e.message, true); }
  }

  async function loadHistory() {
    const box = document.getElementById("history");
    try {
      const { attempts } = await api("GET", `/api/history?upload_id=${encodeURIComponent(uploadId)}`);
      if (!attempts.length) { fill(box, h("p.muted", "No attempts yet. Pick an assignment and press Practice.")); return; }
      fill(box, h("ul.history-list", attempts.slice(0, 12).map((a) => h("li",
        h("div", h("strong", a.title.replace(`${data.title} · `, "")), h("div.small.muted",
          `${a.mode === "exam" ? "Exam" : "Practice"} · ${fmtDate(a.created_at)}` +
          (a.status === "submitted" ? ` · ${a.correct}/${a.total} correct · accuracy ${pct(a.accuracy)}` : ` · ${a.answered}/${a.total} answered`))),
        a.status === "submitted"
          ? h("a.btn.btn-small.btn-ghost", { href: `/quiz/${a.id}/results` }, "Results")
          : h("a.btn.btn-small", { href: `/quiz/${a.id}` }, "Resume")))));
    } catch (e) { fill(box, h("p.muted", e.message)); }
  }

  async function removeUpload() {
    const ok = await confirmDialog({ title: "Delete this upload?", danger: true, confirm: "Delete",
      body: "All questions, attempts and bookmarks from these files will be removed. This can't be undone." });
    if (!ok) return;
    try {
      await api("DELETE", `/api/uploads/${encodeURIComponent(uploadId)}`);
      window.location.href = "/library";
    } catch (e) { toast(e.message, true); }
  }

  root.addEventListener("change", (e) => {
    if (e.target.name === "mode") document.getElementById("timer-field").hidden = e.target.value !== "exam";
  });
  load();
})();
