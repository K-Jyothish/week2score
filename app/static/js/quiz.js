/* Quiz screen for practice and exam modes.
   The browser never holds the answer key: correctness, correct options and explanations
   arrive from the server only after a practice answer is checked or the exam is submitted.
   Only the current question number is remembered locally (to resume after a refresh). */
(function () {
  "use strict";
  const { api, h, fill, icon, toast, confirmDialog, fmtDuration, figure } = App;
  const root = document.getElementById("quiz");
  const quizId = root.dataset.quizId;
  const posKey = `pf:pos:${quizId}`;
  let S = null;            // session state from the server
  let cur = 0;             // current position
  let timerEnd = null;     // client clock time when the exam ends
  let timerHandle = null;
  let saving = Promise.resolve();
  let numTimer = null;

  const isExam = () => S.mode === "exam";
  const done = () => S.status === "submitted";
  const item = () => S.items[cur];

  // ------------------------------------------------------------------ boot
  async function load() {
    try {
      S = await api("GET", `/api/quizzes/${encodeURIComponent(quizId)}`);
    } catch (e) {
      fill(root, h("div.wrap.empty", h("h2", "Couldn't open this session"), h("p", e.message),
        h("a.btn", { href: "/library" }, "Go to my uploads")));
      return;
    }
    const fromHash = parseInt((location.hash.match(/^#q(\d+)$/) || [])[1], 10);
    let saved = null;
    try { saved = parseInt(localStorage.getItem(posKey), 10); } catch (e) { /* storage blocked */ }
    cur = !isNaN(fromHash) ? fromHash : (!isNaN(saved) ? saved : firstOpen());
    cur = Math.min(Math.max(0, cur), S.items.length - 1);
    if (S.time_remaining !== null && !done()) timerEnd = Date.now() + S.time_remaining * 1000;
    layout();
    show(cur);
    if (timerEnd) tick();
  }
  const firstOpen = () => Math.max(0, S.items.findIndex((i) => !i.answered && !i.checked));

  // ------------------------------------------------------------------ layout
  function layout() {
    const finishLabel = done() ? "See results" : isExam() ? "Submit exam" : "Finish practice";
    fill(root, 
      h("div.quiz-bar", h("div.wrap.quiz-bar-in",
        h("div.quiz-title", h("strong", S.title),
          h("span", done() ? "Reviewing answers" : isExam() ? (S.time_limit ? "Timed exam" : "Exam · untimed") : "Practice · answers checked as you go")),
        timerEnd ? h("div.timer#timer", { role: "timer", "aria-live": "off" }, "–:––") : null,
        h("button.btn" + (done() ? ".btn-ghost" : ""), { type: "button", onclick: done() ? toResults : finish }, finishLabel))),
      h("div.quiz-progress", h("span#qprog")),
      h("div.wrap.quiz-layout",
        h("div", h("section.sheet.qcard#qcard", { "aria-live": "polite" })),
        h("aside.sheet.navsheet#navsheet", { "aria-label": "Question navigator" },
          h("button.sheet-toggle#sheet-toggle", { type: "button", "aria-expanded": "false", onclick: toggleSheet },
            h("span#sheet-summary"), h("span", "Answer sheet")),
          h("h2", "Answer sheet"),
          h("div.nav-stats#nav-stats"),
          h("div.nav-bubbles#nav-bubbles"),
          h("div.legend",
            h("span", h("i.a"), !isExam() && !done() ? "Answered, not checked yet" : "Answered"),
            h("span", h("i.v"), "Seen, not answered"),
            h("span", h("i"), "Not seen yet"),
            h("span", h("i.m"), "Marked for review"),
            !isExam() || done() ? h("span", h("i.c"), "Correct") : null,
            !isExam() || done() ? h("span", h("i.w"), "Incorrect") : null))));
    drawNav();
  }

  function toggleSheet() {
    const ns = document.getElementById("navsheet");
    const open = ns.classList.toggle("open");
    document.getElementById("sheet-toggle").setAttribute("aria-expanded", String(open));
  }

  function drawNav() {
    const box = document.getElementById("nav-bubbles");
    if (!box) return;
    fill(box, ...S.items.map((it, i) => {
      const cls = ["nb"];
      if (it.visited || i === cur) cls.push("visited");
      if (it.answered) cls.push("answered");
      const fb = it.feedback;
      if (fb && fb.is_correct === true) cls.push("correct");
      if (fb && fb.is_correct === false) cls.push("wrong");
      if (it.marked) cls.push("marked");
      if (i === cur) cls.push("current");
      const state = [it.answered ? "answered" : "not answered", it.marked ? "marked for review" : null,
        fb && fb.is_correct === true ? "correct" : null, fb && fb.is_correct === false ? "incorrect" : null].filter(Boolean).join(", ");
      return h("button." + cls.join("."), { type: "button", "aria-label": `Question ${i + 1}, ${state}`,
        "aria-current": i === cur ? "step" : null, onclick: () => { show(i); closeSheetMobile(); } }, String(i + 1));
    }));
    const answered = S.items.filter((i) => i.answered).length;
    const marked = S.items.filter((i) => i.marked).length;
    fill(document.getElementById("nav-stats"), 
      h("div", h("b", String(answered)), h("small", "answered")),
      h("div", h("b", String(S.items.length - answered)), h("small", "left")),
      h("div", h("b", String(marked)), h("small", "marked")));
    document.getElementById("sheet-summary").textContent = `${answered}/${S.items.length} answered · Q${cur + 1}`;
    document.getElementById("qprog").style.width = `${(answered / S.items.length) * 100}%`;
  }
  function closeSheetMobile() {
    const ns = document.getElementById("navsheet");
    if (ns.classList.contains("open")) toggleSheet();
  }

  // ------------------------------------------------------------------ one question
  function show(i) {
    cur = i;
    try { localStorage.setItem(posKey, String(i)); } catch (e) { /* ignore */ }
    history.replaceState(null, "", `#q${i}`);
    const it = item();
    if (!it.visited && !done()) {
      it.visited = true;
      api("POST", `/api/quizzes/${quizId}/items/${i}/state`, { visited: true }).catch(() => {});
    }
    render();
    drawNav();
    document.getElementById("qcard").focus?.();
  }

  function render() {
    const it = item();
    const locked = done() || (!isExam() && it.checked);
    const card = document.getElementById("qcard");
    const multi = it.type === "multiple";
    const body = [];
    body.push(h("div.q-meta",
      h("span", h("span.q-num", `Question ${cur + 1}`), h("span.muted", ` of ${S.items.length}`)),
      h("span", `${it.assignment} · Q${it.number}`)));
    if (it.text) body.push(h("div.q-text", it.text));
    if (it.figures.length) body.push(h("div.q-figs", it.figures.map((f) => figure(f, `Figure for question ${cur + 1}`))));

    if (it.type === "numeric") {
      const inp = h("input#numans", { type: "text", inputmode: "decimal", autocomplete: "off", value: it.numeric_answer,
        "aria-label": "Your numerical answer", placeholder: "Type a number", disabled: locked,
        oninput: (e) => onNumeric(e.target.value),
        onkeydown: (e) => { if (e.key === "Enter" && !isExam() && !locked) { e.preventDefault(); check(); } } });
      body.push(h("p.q-hint", "Enter a number. Decimals like 0.5, negatives and 1e-3 are fine."));
      body.push(h("div.num-input", inp));
    } else {
      if (multi) body.push(h("p.q-hint", "More than one answer may be correct. Select all that apply."));
      const fb = it.feedback;
      const correctIds = fb ? new Set(fb.correct_option_ids) : null;
      const list = h("ul.options" + (locked ? ".locked" : ""), { role: multi ? "group" : "radiogroup", "aria-label": "Answer options" },
        it.options.map((o) => {
          const chosen = it.selected.includes(o.id);
          let state = "";
          let tag = null;
          if (correctIds) {
            if (correctIds.has(o.id)) { state = ".is-correct"; tag = chosen ? "Your answer · correct" : "Correct answer"; }
            else if (chosen) { state = ".is-wrong"; tag = "Your answer"; }
          }
          const inputEl = h("input", { type: multi ? "checkbox" : "radio", name: `q${cur}`, value: o.id, checked: chosen, disabled: locked,
            onchange: () => onChoose(o.id, multi) });
          return h("li", h("label.opt" + (multi ? ".multi" : "") + state,
            inputEl, h("span.bubble", o.label), h("span.opt-text", o.text), tag ? h("span.tag", tag) : null));
        }));
      body.push(list);
    }

    if (it.feedback) body.push(feedbackBox(it));

    // actions
    // row 1: tools for this question; row 2: navigation (Previous left, Check/Next right)
    const tools = [];
    if (!done()) {
      tools.push(h("button.btn.btn-small.btn-ghost.btn-mark", { type: "button", "aria-pressed": String(it.marked), onclick: toggleMark },
        icon("flag"), it.marked ? "Marked for review" : "Mark for review"));
    }
    tools.push(h("button.btn.btn-small.btn-quiet.btn-bm", { type: "button", "aria-pressed": String(it.bookmarked), onclick: toggleBookmark,
      title: "Bookmarks stay after this session" }, icon("bookmark"), it.bookmarked ? "Bookmarked" : "Bookmark"));
    if (!done() && !locked && it.answered) {
      tools.push(h("button.btn.btn-small.btn-quiet", { type: "button", onclick: clearAnswer }, "Clear answer"));
    }
    const right = [];
    if (!isExam() && !it.checked && !done()) {
      right.push(h("button.btn", { type: "button", disabled: !it.answered, onclick: check }, icon("check"), "Check answer"));
    }
    if (cur < S.items.length - 1) {
      right.push(h("button.btn" + (!isExam() && !it.checked && !done() ? ".btn-ghost" : ""), { type: "button", onclick: () => show(cur + 1) }, "Next question", icon("right")));
    } else if (!done()) {
      right.push(h("button.btn", { type: "button", onclick: finish }, isExam() ? "Submit exam" : "Finish practice"));
    } else {
      right.push(h("button.btn", { type: "button", onclick: toResults }, "See results"));
    }
    body.push(h("div.q-tools", tools));
    body.push(h("div.q-actions",
      h("div.left", h("button.btn.btn-ghost", { type: "button", disabled: cur === 0, onclick: () => show(cur - 1) }, icon("left"), "Previous")),
      h("div.right", right)));
    fill(card, ...body);
    card.setAttribute("tabindex", "-1");
  }

  function feedbackBox(it) {
    const fb = it.feedback;
    const ok = fb.is_correct === true, bad = fb.is_correct === false;
    let yours = "Not answered";
    let correct;
    if (it.type === "numeric") {
      yours = it.numeric_answer || "Not answered";
      correct = fb.correct_range ? `${fb.correct_value} (anything from ${fb.correct_range[0]} to ${fb.correct_range[1]} is accepted)` : String(fb.correct_value);
    } else {
      const labels = it.options.filter((o) => it.selected.includes(o.id)).map((o) => o.label);
      if (labels.length) yours = labels.join(", ");
      correct = fb.correct_labels.join(", ");
    }
    return h("div.feedback" + (ok ? ".ok" : bad ? ".bad" : ".none"),
      h("h3", ok ? "Correct" : bad ? "Incorrect" : "Not answered"),
      h("div", h("strong", "Your answer: "), yours),
      h("div", h("strong", "Correct answer: "), correct),
      fb.explanation ? [h("div.exp-label", "Explanation"), h("div.exp", fb.explanation)] : null,
      fb.explanation_figures.length ? h("div.q-figs.mt", fb.explanation_figures.map((f) => figure(f, "Figure from the explanation"))) : null);
  }

  // ------------------------------------------------------------------ actions
  function applyItem(resp) {
    const it = resp.item;
    S.items[it.position] = it;
    if (resp.status === "submitted" && S.status !== "submitted") { S.status = "submitted"; toResults(); return false; }
    return true;
  }

  function onChoose(optionId, multi) {
    const it = item();
    let ids;
    if (multi) ids = it.selected.includes(optionId) ? it.selected.filter((x) => x !== optionId) : it.selected.concat(optionId);
    else ids = [optionId];
    it.selected = ids;
    it.answered = ids.length > 0;
    drawNav();
    save({ option_ids: ids }, true);
  }

  function onNumeric(value) {
    const it = item();
    it.numeric_answer = value;
    it.answered = value.trim().length > 0;
    drawNav();
    clearTimeout(numTimer);
    numTimer = setTimeout(() => save({ value }, false), 450);
    const btn = [...document.querySelectorAll(".q-actions .btn")].find((b) => b.textContent.includes("Check answer"));
    if (btn) btn.disabled = !it.answered;
  }

  function save(payload, rerender) {
    const pos = cur;
    saving = saving.then(async () => {
      try {
        const r = await api("PUT", `/api/quizzes/${quizId}/items/${pos}/answer`, payload);
        if (applyItem(r) && rerender && pos === cur) render();
        drawNav();
      } catch (e) {
        toast(e.message, true);
        if (e.code === "submitted") { S.status = "submitted"; toResults(); }
      }
    });
    return saving;
  }

  async function check() {
    clearTimeout(numTimer);
    await saving;
    const it = item();
    const payload = it.type === "numeric" ? { value: it.numeric_answer } : { option_ids: it.selected };
    try {
      const r = await api("POST", `/api/quizzes/${quizId}/items/${cur}/check`, payload);
      applyItem(r);
      render();
      drawNav();
    } catch (e) { toast(e.message, true); }
  }

  async function clearAnswer() {
    try {
      const r = await api("DELETE", `/api/quizzes/${quizId}/items/${cur}/answer`);
      applyItem(r);
      render();
      drawNav();
    } catch (e) { toast(e.message, true); }
  }

  async function toggleMark() {
    const it = item();
    it.marked = !it.marked;
    render();
    drawNav();
    try { await api("POST", `/api/quizzes/${quizId}/items/${cur}/state`, { marked: it.marked }); }
    catch (e) { it.marked = !it.marked; render(); drawNav(); toast(e.message, true); }
  }

  async function toggleBookmark() {
    const it = item();
    try {
      await api(it.bookmarked ? "DELETE" : "PUT", `/api/bookmarks/${it.question_id}`);
      it.bookmarked = !it.bookmarked;
      toast(it.bookmarked ? "Bookmarked – practise bookmarks from the assignments page" : "Bookmark removed");
      render();
    } catch (e) { toast(e.message, true); }
  }

  async function finish() {
    clearTimeout(numTimer);
    await saving;
    const unanswered = S.items.map((it, i) => (!it.answered ? i : null)).filter((x) => x !== null);
    const marked = S.items.map((it, i) => (it.marked ? i : null)).filter((x) => x !== null);
    const jump = (i) => h("button.nb" + (S.items[i].answered ? ".answered" : ".visited") + (S.items[i].marked ? ".marked" : ""),
      { type: "button", onclick: () => { document.querySelector(".dialog-back").remove(); show(i); } }, String(i + 1));
    const body = h("div",
      h("p", `You have answered ${S.items.length - unanswered.length} of ${S.items.length} questions.` +
        (isExam() ? " Answers can't be changed after you submit." : " Unchecked answers will be marked now.")),
      unanswered.length ? [h("p", h("strong", `Unanswered (${unanswered.length}) – tap to go back:`)), h("div.nav-bubbles", unanswered.map(jump))] : null,
      marked.length ? [h("p.mt", h("strong", `Marked for review (${marked.length}):`)), h("div.nav-bubbles", marked.map(jump))] : null);
    const ok = await confirmDialog({ title: isExam() ? "Submit your exam?" : "Finish this practice?", body,
      confirm: isExam() ? "Submit exam" : "Finish", cancel: "Keep going" });
    if (ok) submit(false);
  }

  async function submit(auto) {
    try {
      await api("POST", `/api/quizzes/${quizId}/submit`);
      if (auto) toast("Time is up – your exam was submitted.");
      toResults();
    } catch (e) { toast(e.message, true); }
  }

  function toResults() {
    try { localStorage.removeItem(posKey); } catch (e) { /* ignore */ }
    window.location.href = `/quiz/${encodeURIComponent(quizId)}/results`;
  }

  function tick() {
    const el = document.getElementById("timer");
    const left = Math.max(0, Math.round((timerEnd - Date.now()) / 1000));
    if (el) {
      el.textContent = fmtDuration(left);
      el.classList.toggle("low", left <= 60);
      el.setAttribute("aria-label", `${Math.ceil(left / 60)} minutes left`);
    }
    if (left <= 0) { saving.then(() => submit(true)); return; }
    timerHandle = setTimeout(tick, 500);
  }

  // keyboard: ←/→ to move, 1–9 or A–I to pick an option (not while typing)
  document.addEventListener("keydown", (e) => {
    if (!S || e.target.closest("input[type=text], textarea, .dialog, .dialog-back") || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === "ArrowRight" && cur < S.items.length - 1) show(cur + 1);
    else if (e.key === "ArrowLeft" && cur > 0) show(cur - 1);
    else {
      const it = item();
      const locked = done() || (!isExam() && it.checked);
      if (locked || it.type === "numeric") return;
      let idx = -1;
      if (/^[1-9]$/.test(e.key)) idx = parseInt(e.key, 10) - 1;
      else if (/^[a-i]$/i.test(e.key)) idx = e.key.toLowerCase().charCodeAt(0) - 97;
      if (idx >= 0 && idx < it.options.length) { onChoose(it.options[idx].id, it.type === "multiple"); render(); }
    }
  });

  // warn before leaving mid-exam with a save in flight
  window.addEventListener("beforeunload", () => { clearTimeout(timerHandle); });
  load();
})();
