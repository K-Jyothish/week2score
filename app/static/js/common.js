/* Shared helpers: API calls with CSRF, safe DOM building, toasts, mobile nav.
   All user/PDF text is inserted with textContent - never innerHTML - to prevent XSS. */
(function () {
  "use strict";
  const csrf = document.querySelector('meta[name="csrf-token"]').content;

  async function api(method, url, body, opts = {}) {
    const init = { method, headers: { "X-CSRF-Token": csrf }, credentials: "same-origin" };
    if (body instanceof FormData) init.body = body;
    else if (body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(body);
    }
    let res;
    try {
      res = await fetch(url, init);
    } catch (e) {
      throw new ApiError("You appear to be offline. Check your connection and try again.", 0, "network");
    }
    let data = null;
    try { data = await res.json(); } catch (e) { /* non-JSON */ }
    if (!res.ok) {
      const msg = (data && data.error && data.error.message) || `Request failed (${res.status})`;
      throw new ApiError(msg, res.status, data && data.error && data.error.code);
    }
    return data;
  }

  class ApiError extends Error {
    constructor(message, status, code) { super(message); this.status = status; this.code = code; }
  }

  /* h("div.cls", {attrs}, ...children) - tiny element builder; strings become text nodes */
  function h(tag, attrs, ...children) {
    // "tag#id.class1.class2"
    const name = (tag.match(/^[a-z][a-z0-9]*/i) || ["div"])[0];
    const el = document.createElement(name);
    const id = tag.match(/#([\w-]+)/);
    if (id) el.id = id[1];
    const classes = [...tag.matchAll(/\.([\w-]+)/g)].map((m) => m[1]);
    if (classes.length) el.className = classes.join(" ");
    if (attrs && (typeof attrs !== "object" || attrs instanceof Node || Array.isArray(attrs))) {
      children.unshift(attrs);
      attrs = null;
    }
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") el.className += (el.className ? " " : "") + v;
      else if (k === "text") el.textContent = v;
      else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
      else if (k === "dataset") Object.assign(el.dataset, v);
      else if (k === "style") el.style.cssText = v;  // CSSOM, allowed by the CSP (style attributes are not)
      else if (v === true) el.setAttribute(k, "");
      else el.setAttribute(k, v);
    }
    append(el, children);
    return el;
  }
  /* replace an element's children, skipping null/false (DOM replaceChildren would print "null") */
  function fill(el, ...children) {
    el.replaceChildren();
    return append(el, children);
  }
  function append(el, children) {
    for (const c of children.flat(Infinity)) {
      if (c === null || c === undefined || c === false) continue;
      el.append(c instanceof Node ? c : document.createTextNode(String(c)));
    }
    return el;
  }

  /* inline SVG icons (stroke-based, 24px grid) */
  const ICONS = {
    upload: "M12 16V4m0 0l-4 4m4-4l4 4M4 16v3a1 1 0 001 1h14a1 1 0 001-1v-3",
    file: "M14 3H7a2 2 0 00-2 2v14a2 2 0 002 2h10a2 2 0 002-2V8l-5-5zm0 0v5h5",
    check: "M5 12.5l4.5 4.5L19 7.5",
    x: "M6 6l12 12M18 6L6 18",
    flag: "M5 21V4m0 0h11l-2 4 2 4H5",
    bookmark: "M6 3h12v18l-6-4-6 4V3z",
    clock: "M12 7v5l3 2m6-2a9 9 0 11-18 0 9 9 0 0118 0z",
    shuffle: "M16 3h5v5M4 20L21 3M21 16v5h-5M15 15l6 6M4 4l5 5",
    eye: "M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12zm10 3a3 3 0 100-6 3 3 0 000 6z",
    lock: "M6 11h12v10H6V11zm2 0V7a4 4 0 118 0v4",
    bars: "M5 20V10m7 10V4m7 16v-7",
    image: "M4 5h16v14H4V5zm0 11l5-5 4 4 3-3 4 4M15 9h.01",
    edit: "M4 20h4L19 9l-4-4L4 16v4zM14 6l4 4",
    trash: "M4 7h16M10 11v6m4-6v6M6 7l1 13h10l1-13M9 7V4h6v3",
    left: "M15 18l-6-6 6-6",
    right: "M9 6l6 6-6 6",
    timer: "M10 2h4M12 14V9m7 4a7 7 0 11-14 0 7 7 0 0114 0z",
  };
  function icon(name) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    const p = document.createElementNS(ns, "path");
    p.setAttribute("d", ICONS[name] || "");
    p.setAttribute("stroke-linecap", "round");
    p.setAttribute("stroke-linejoin", "round");
    svg.append(p);
    return svg;
  }

  let toastTimer;
  function toast(message, isError) {
    const t = document.querySelector(".toast");
    t.textContent = message;
    t.classList.toggle("err", !!isError);
    t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { t.hidden = true; }, isError ? 6000 : 3000);
  }

  function confirmDialog({ title, body, confirm = "Confirm", cancel = "Cancel", danger = false }) {
    return new Promise((resolve) => {
      const prev = document.activeElement;
      const close = (v) => { back.remove(); document.removeEventListener("keydown", onKey); if (prev) prev.focus(); resolve(v); };
      const onKey = (e) => { if (e.key === "Escape") close(false); };
      const okBtn = h("button.btn" + (danger ? ".btn-danger" : ""), { type: "button", onclick: () => close(true) }, confirm);
      const back = h("div.dialog-back", { onclick: (e) => { if (e.target === back) close(false); } },
        h("div.dialog", { role: "dialog", "aria-modal": "true", "aria-labelledby": "dlg-title" },
          h("h2", { id: "dlg-title" }, title),
          body instanceof Node ? body : h("p", body),
          h("div.btn-row",
            h("button.btn.btn-ghost", { type: "button", onclick: () => close(false) }, cancel),
            okBtn)));
      document.body.append(back);
      document.addEventListener("keydown", onKey);
      okBtn.focus();
    });
  }

  function fmtDuration(sec) {
    if (sec === null || sec === undefined) return "–";
    sec = Math.max(0, Math.round(sec));
    const h_ = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
    const pad = (n) => String(n).padStart(2, "0");
    return h_ ? `${h_}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
  }
  function fmtDate(iso) {
    try {
      return new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
    } catch (e) { return iso; }
  }
  function pct(v) { return v === null || v === undefined ? "–" : `${Number(v).toFixed(v % 1 ? 1 : 0)}%`; }

  /* figure image shown at true PDF size, scaled down on small screens */
  function figure(f, alt) {
    return h("img.figure", { src: f.url, alt: alt || "Figure from the PDF", loading: "lazy",
      style: f.width ? `width:${Math.round(f.width * 1.25)}px` : null });
  }

  // mobile navigation
  const toggle = document.querySelector(".nav-toggle");
  if (toggle) toggle.addEventListener("click", () => {
    const nav = document.getElementById("site-nav");
    const open = nav.classList.toggle("open");
    toggle.setAttribute("aria-expanded", open);
  });

  window.App = { api, ApiError, h, append, fill, icon, toast, confirmDialog, fmtDuration, fmtDate, pct, figure };
})();
