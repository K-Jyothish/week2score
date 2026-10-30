/* My uploads + progress across all attempts. */
(function () {
  "use strict";
  const { api, h, fill, fmtDate, pct } = App;
  const root = document.getElementById("library");

  async function load() {
    let uploads, attempts;
    try {
      [{ uploads }, { attempts }] = await Promise.all([api("GET", "/api/uploads"), api("GET", "/api/history")]);
    } catch (e) {
      fill(root, h("p.notice.err", e.message));
      return;
    }
    if (!uploads.length) {
      fill(root, h("div.sheet.empty",
        h("h2", "Nothing uploaded yet"),
        h("p.muted", "Upload your assignment solution PDFs to turn them into practice sessions."),
        h("a.btn", { href: "/upload" }, "Upload PDFs")));
      return;
    }
    const finished = attempts.filter((a) => a.status === "submitted");
    const active = attempts.filter((a) => a.status === "active");
    const avg = finished.length ? finished.reduce((n, a) => n + (a.accuracy || 0), 0) / finished.length : null;
    const label = { ready: ["ok", "Ready"], processing: ["info", "Reading…"], queued: ["info", "Waiting"], failed: ["bad", "Failed"] };

    fill(root, 
      h("div.stat-grid",
        h("div.stat", h("b", String(uploads.length)), h("span", "uploads")),
        h("div.stat", h("b", String(finished.length)), h("span", "finished attempts")),
        h("div.stat", h("b", pct(avg === null ? null : Math.round(avg * 10) / 10)), h("span", "average accuracy"))),
      active.length ? h("section.mt", h("h2.h-sm", "Continue where you left off"),
        h("div.sheet.processing-card", h("ul.history-list", active.map((a) => h("li",
          h("div", h("strong", a.title), h("div.small.muted", `${a.mode === "exam" ? "Exam" : "Practice"} · ${a.answered}/${a.total} answered · started ${fmtDate(a.created_at)}`)),
          h("a.btn.btn-small", { href: `/quiz/${a.id}` }, "Resume")))))) : null,
      h("section.mt", h("h2.h-sm", "Uploads"),
        h("div.sheet", h("ul.a-list", uploads.map((u) => {
          const [cls, txt] = label[u.status] || ["", u.status];
          return h("li.a-row",
            h("span"),
            h("div", h("h3", u.title),
              h("div.a-meta", h("span", `${u.assignment_count} assignments · ${u.question_count} questions`),
                h("span.pill." + cls, txt), h("span", `uploaded ${fmtDate(u.created_at)}`),
                u.expires_at ? h("span", `deleted after ${fmtDate(u.expires_at)}`) : null)),
            h("div.a-actions", h("a.btn.btn-small", { href: `/u/${u.id}` }, "Open")));
        })))),
      finished.length ? h("section.mt", h("h2.h-sm", "Recent results"),
        h("div.sheet.processing-card", h("ul.history-list", finished.slice(0, 15).map((a) => h("li",
          h("div", h("strong", a.title), h("div.small.muted",
            `${a.mode === "exam" ? "Exam" : "Practice"} · ${fmtDate(a.created_at)} · ${a.correct}/${a.total} correct · accuracy ${pct(a.accuracy)}`)),
          h("a.btn.btn-small.btn-ghost", { href: `/quiz/${a.id}/results` }, "Results")))))) : null);
  }
  load();
})();
