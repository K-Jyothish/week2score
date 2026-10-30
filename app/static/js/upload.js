/* Upload page: choose/drop files, remove before upload, upload with progress, then go to the dashboard. */
(function () {
  "use strict";
  const { h, fill } = App;
  const input = document.getElementById("file-input");
  const drop = document.getElementById("drop");
  const list = document.getElementById("file-list");
  const btn = document.getElementById("upload-btn");
  const consent = document.getElementById("consent");
  const errBox = document.getElementById("upload-error");
  let files = [];

  const sizeText = (b) => b > 1048576 ? `${(b / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1024))} KB`;

  function addFiles(fileList) {
    errBox.hidden = true;
    for (const f of fileList) {
      const ok = /\.(pdf|zip)$/i.test(f.name);
      if (!ok) { showError(`${f.name} isn't a PDF or ZIP, so it was left out.`); continue; }
      if (!files.some((x) => x.name === f.name && x.size === f.size)) files.push(f);
    }
    render();
  }

  function render() {
    fill(list, ...files.map((f, i) => {
      const zip = /\.zip$/i.test(f.name);
      return h("li",
        h("span.ftype" + (zip ? ".zip" : ""), zip ? "ZIP" : "PDF"),
        h("span.fname", { title: f.name }, f.name),
        h("span.small.muted", sizeText(f.size)),
        h("button.btn.btn-quiet.btn-small", { type: "button", "aria-label": `Remove ${f.name}`,
          onclick: () => { files.splice(i, 1); render(); } }, "Remove"));
    }));
    btn.disabled = !files.length || !consent.checked;
  }

  function showError(msg) { errBox.textContent = msg; errBox.hidden = false; }

  input.addEventListener("change", () => { addFiles(input.files); input.value = ""; });
  consent.addEventListener("change", render);
  drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } });
  ["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", (e) => addFiles(e.dataTransfer.files));

  document.getElementById("upload-form").addEventListener("submit", (e) => {
    e.preventDefault();
    if (!files.length) return showError("Choose at least one PDF or ZIP file.");
    if (!consent.checked) return showError("Please confirm you have the right to upload these files.");
    errBox.hidden = true;
    btn.disabled = true;
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f, f.name));
    const prog = document.getElementById("upload-progress");
    const bar = document.getElementById("upload-bar");
    const label = document.getElementById("upload-label");
    prog.hidden = false;
    // XHR (not fetch) so we can show upload progress
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/uploads");
    xhr.setRequestHeader("X-CSRF-Token", document.querySelector('meta[name="csrf-token"]').content);
    xhr.upload.onprogress = (ev) => {
      if (ev.lengthComputable) {
        const p = Math.round((ev.loaded / ev.total) * 100);
        bar.style.width = p + "%";
        label.textContent = p < 100 ? `Uploading… ${p}%` : "Upload complete. Starting to read your PDFs…";
      }
    };
    xhr.onload = () => {
      let data = null;
      try { data = JSON.parse(xhr.responseText); } catch (err) { /* ignore */ }
      if (xhr.status === 202 && data) {
        window.location.href = `/u/${encodeURIComponent(data.id)}`;
      } else {
        prog.hidden = true;
        btn.disabled = false;
        showError((data && data.error && data.error.message) ||
          (xhr.status === 413 ? "The files are too large. Try fewer files at once." : "The upload failed. Please try again."));
      }
    };
    xhr.onerror = () => { prog.hidden = true; btn.disabled = false; showError("Connection lost while uploading. Please try again."); };
    xhr.send(fd);
  });
})();
