/* LocalChat front end — plain JavaScript, no libraries, so it works fully offline. */
const $ = (id) => document.getElementById(id);

const state = {
  model: null,
  models: [],
  messages: [],          // conversation sent to the model: [{role, content}]
  docs: [],
  busy: false,
  controller: null,
  embedReady: false,
};

/* ------------------------------------------------------------------ helpers */

function escapeHtml(s) {
  return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function fmtMs(ms) {
  if (ms == null) return "–";
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

function nearBottom() {
  const m = $("messages");
  return m.scrollHeight - m.scrollTop - m.clientHeight < 120;
}

function scrollToBottom(force = false) {
  const m = $("messages");
  if (force || nearBottom()) m.scrollTop = m.scrollHeight;
}

/* ------------------------------------------------------------------ tiny Markdown renderer */

function inline(escaped) {
  const codes = [];
  let s = escaped.replace(/`([^`\n]+)`/g, (_, c) => { codes.push(c); return `\u0000${codes.length - 1}\u0000`; });
  s = s.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/__(.+?)__/g, "<strong>$1</strong>");
  s = s.replace(/(^|[^*\w])\*(?!\s)([^*\n]+?)\*(?!\*)/g, "$1<em>$2</em>");
  s = s.replace(/(^|[^\w])_(?!\s)([^_\n]+?)_(?!\w)/g, "$1<em>$2</em>");
  s = s.replace(/\[(\d{1,2})\]/g, '<span class="cite">$1</span>');
  return s.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codes[i]}</code>`);
}

const RE = {
  fence: /^\s*```\s*([\w+#.-]*)/,
  heading: /^(#{1,4})\s+(.*)/,
  ul: /^\s*[-*+]\s+(.*)/,
  ol: /^\s*(\d+)[.)]\s+(.*)/,
  quote: /^>\s?(.*)/,
  rule: /^\s*([-*_])(\s*\1){2,}\s*$/,
};
const isBlockStart = (l) => RE.fence.test(l) || RE.heading.test(l) || RE.ul.test(l) || RE.ol.test(l) || RE.quote.test(l) || RE.rule.test(l);

function renderMarkdown(src) {
  const lines = src.replace(/\r/g, "").split("\n");
  let html = "";
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    let m;
    if ((m = line.match(RE.fence))) {
      const buf = [];
      i++;
      while (i < lines.length && !/^\s*```/.test(lines[i])) buf.push(lines[i++]);
      i++;
      const lang = m[1] ? `<span class="lang">${escapeHtml(m[1])}</span>` : "";
      html += `<pre>${lang}<code>${escapeHtml(buf.join("\n"))}</code></pre>`;
    } else if ((m = line.match(RE.heading))) {
      const n = m[1].length;
      html += `<h${n}>${inline(escapeHtml(m[2]))}</h${n}>`;
      i++;
    } else if (RE.rule.test(line)) {
      html += "<hr>";
      i++;
    } else if (RE.ul.test(line) || RE.ol.test(line)) {
      const ordered = RE.ol.test(line);
      const start = ordered ? parseInt(line.match(RE.ol)[1], 10) : 1;
      const items = [];
      while (i < lines.length) {
        const l = lines[i];
        const im = ordered ? l.match(RE.ol) : l.match(RE.ul);
        if (im) items.push(ordered ? im[2] : im[1]);
        else if (l.trim() && /^\s{2,}/.test(l) && items.length) items[items.length - 1] += "\n" + l.trim();
        else if (!l.trim() && i + 1 < lines.length && (ordered ? RE.ol : RE.ul).test(lines[i + 1])) { i++; continue; }
        else break;
        i++;
      }
      const lis = items.map((t) => `<li>${t.split("\n").map((x) => inline(escapeHtml(x))).join("<br>")}</li>`).join("");
      html += ordered ? `<ol${start !== 1 ? ` start="${start}"` : ""}>${lis}</ol>` : `<ul>${lis}</ul>`;
    } else if (RE.quote.test(line)) {
      const buf = [];
      while (i < lines.length && (m = lines[i].match(RE.quote))) { buf.push(m[1]); i++; }
      html += `<blockquote>${buf.map((x) => inline(escapeHtml(x))).join("<br>")}</blockquote>`;
    } else if (!line.trim()) {
      i++;
    } else if (i + 1 < lines.length && /^\s*(=+|-{2,})\s*$/.test(lines[i + 1])) {
      // "Setext" heading: a line underlined with ===== or -----
      html += `<h2>${inline(escapeHtml(line.trim()))}</h2>`;
      i += 2;
    } else {
      const buf = [line];
      i++;
      while (i < lines.length && lines[i].trim() && !isBlockStart(lines[i])) buf.push(lines[i++]);
      html += `<p>${buf.map((x) => inline(escapeHtml(x))).join("<br>")}</p>`;
    }
  }
  return html;
}

/* ------------------------------------------------------------------ status & models */

async function refreshHealth() {
  let h;
  try {
    h = await (await fetch("/api/health")).json();
  } catch {
    h = { ollama: false, error: "The LocalChat server isn't responding." };
  }
  const status = $("status");
  $("ollamaUrl").textContent = (h.url || "localhost").replace(/^https?:\/\//, "");

  if (!h.ollama) {
    status.className = "status status--down";
    $("statusText").textContent = "Ollama is not running";
    status.title = h.error || "";
    $("model").innerHTML = "<option>Start Ollama first</option>";
    $("model").disabled = true;
    state.model = null;
    updateComposer();
    if (!state.quit) setTimeout(refreshHealth, 3000); // keep checking until Ollama is up
    return;
  }

  status.className = "status status--ok";
  $("statusText").textContent = `Ollama connected · v${h.version}`;
  status.title = h.url;

  state.models = h.models;
  const select = $("model");
  if (!h.models.length) {
    select.innerHTML = "<option>No models installed</option>";
    select.disabled = true;
    state.model = null;
    $("modelMeta").textContent = "";
  } else {
    const keep = state.model && h.models.some((m) => m.name === state.model) ? state.model : h.default_model;
    select.innerHTML = h.models.map((m) => `<option value="${escapeHtml(m.name)}">${escapeHtml(m.name)}</option>`).join("");
    select.disabled = false;
    select.value = keep;
    setModel(keep);
  }

  state.embedReady = h.embed_model_available;
  if (!state.pulling) renderDownloads(h);

  state.docs = h.documents || [];
  renderDocs();
  updateComposer();
}

/* ------------------------------------------------------------------ one-click model downloads */

const DL_ICON = `<svg viewBox="0 0 24 24" width="15" height="15"><path d="M12 4v11m0 0l-4-4m4 4l4-4M5 20h14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>`;

function dlButton(name, label, size, primary) {
  return `<button class="dl${primary ? " dl--primary" : ""}" data-model="${escapeHtml(name)}">
    <span class="dl__bar"></span>${DL_ICON}<span class="dl__label">${escapeHtml(label)}</span><span class="dl__size">${escapeHtml(size)}</span>
  </button>`;
}

function renderDownloads(h) {
  const none = !h.models.length;
  const suggested = h.suggested_models || [];
  const buttons = suggested.map((m, i) => dlButton(m.name, m.label, m.size, none && i === 0)).join("");
  $("getModels").innerHTML = !suggested.length
    ? ""
    : none
    ? `<p class="getmodels__title getmodels__title--strong">Download a model to start chatting</p>${buttons}`
    : `<details class="more"><summary>Add another model</summary><div class="getmodels">${buttons}</div></details>`;
  $("getEmbed").innerHTML = h.embed_model_available
    ? ""
    : `<p class="getmodels__title">PDF questions need the embedding model</p>` +
      dlButton(h.embed_model, "Embedding model", h.embed_model_size || "", !none);
}

function shortStatus(status) {
  if (/manifest/.test(status)) return "starting…";
  if (/verifying/.test(status)) return "verifying…";
  if (/writing|removing/.test(status)) return "finishing…";
  if (status === "success") return "done";
  return status.length > 14 ? "working…" : status;
}

async function pullModel(btn) {
  if (state.pulling) return;
  state.pulling = true;
  document.querySelectorAll(".dl").forEach((b) => (b.disabled = true));
  const name = btn.dataset.model;
  const bar = btn.querySelector(".dl__bar");
  const size = btn.querySelector(".dl__size");
  btn.querySelector(".dl__label").textContent = `Downloading ${name}`;
  size.textContent = "starting…";
  const warn = $("embedWarning");
  try {
    const res = await fetch("/api/pull", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model: name }),
    });
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let nl;
      while ((nl = buffer.indexOf("\n")) >= 0) {
        const line = buffer.slice(0, nl).trim();
        buffer = buffer.slice(nl + 1);
        if (!line) continue;
        const ev = JSON.parse(line);
        if (ev.type === "error") throw new Error(ev.message);
        if (ev.type === "progress") {
          if (ev.percent != null) {
            bar.style.width = `${ev.percent}%`;
            size.textContent = `${Math.floor(ev.percent)}%`;
          } else size.textContent = shortStatus(ev.status);
        }
      }
    }
    warn.hidden = true;
  } catch (e) {
    warn.hidden = false;
    warn.innerHTML = inline(escapeHtml(`Download failed: ${e.message}`));
  } finally {
    state.pulling = false;
    await refreshHealth();
  }
}

function setModel(name) {
  state.model = name;
  const m = state.models.find((x) => x.name === name);
  $("headerModel").textContent = name || "—";
  $("modelMeta").textContent = m ? [m.parameters, m.quantization, m.size_gb ? `${m.size_gb} GB` : ""].filter(Boolean).join(" · ") : "";
}

/* ------------------------------------------------------------------ documents */

function renderDocs() {
  $("docList").innerHTML = state.docs
    .map(
      (d) => `<li class="doc">
        <span class="doc__icon">PDF</span>
        <div class="doc__body">
          <div class="doc__name" title="${escapeHtml(d.name)}">${escapeHtml(d.name)}</div>
          <div class="doc__meta">${d.pages} pages · ${d.chunks} chunks</div>
        </div>
        <button class="doc__remove" data-id="${d.id}" title="Remove">×</button>
      </li>`
    )
    .join("");
  const active = state.docs.length && $("useDocs").checked;
  $("docBadge").hidden = !active;
  $("docBadge").textContent = `${state.docs.length} PDF${state.docs.length > 1 ? "s" : ""} in context`;
}

async function uploadPdf(file) {
  if (!file) return;
  const zone = $("dropzone");
  const text = $("dropText");
  const warn = $("embedWarning");
  if (!/\.pdf$/i.test(file.name)) {
    warn.hidden = false;
    warn.textContent = "Only PDF files are supported.";
    return;
  }
  zone.classList.add("is-busy");
  text.innerHTML = `Reading and embedding <b>${escapeHtml(file.name)}</b>…`;
  const form = new FormData();
  form.append("file", file);
  try {
    const res = await fetch("/api/documents", { method: "POST", body: form });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Upload failed");
    state.docs = state.docs.filter((d) => d.name !== data.name).concat(data);
    renderDocs();
    warn.hidden = true;
    text.innerHTML = `<b>Added</b> · ${data.pages} pages, ${data.chunks} chunks in ${fmtMs(data.processing_ms)}`;
    setTimeout(() => (text.innerHTML = "<b>Upload a PDF</b> or drop it here"), 4000);
  } catch (e) {
    warn.hidden = false;
    warn.innerHTML = inline(escapeHtml(e.message));
    text.innerHTML = "<b>Upload a PDF</b> or drop it here";
  } finally {
    zone.classList.remove("is-busy");
    $("fileInput").value = "";
  }
}

async function removeDoc(id) {
  await fetch(`/api/documents/${id}`, { method: "DELETE" });
  state.docs = state.docs.filter((d) => d.id !== id);
  renderDocs();
}

/* ------------------------------------------------------------------ messages */

function hideWelcome() {
  const w = $("welcome");
  if (w) w.remove();
}

function addUserMessage(text) {
  const el = document.createElement("div");
  el.className = "msg msg--user";
  el.innerHTML = `<div class="bubble"></div>`;
  el.querySelector(".bubble").textContent = text;
  $("messages").appendChild(el);
  scrollToBottom(true);
}

function addAssistantMessage(waitingLabel) {
  const el = document.createElement("div");
  el.className = "msg msg--assistant";
  el.innerHTML = `
    <div class="avatar" aria-hidden="true"><span></span><span></span><span></span></div>
    <div class="body">
      <div class="content"><span class="thinking"><i></i><i></i><i></i></span><span class="thinking-label">${waitingLabel}</span></div>
      <div class="extras"></div>
      <div class="msg__footer"></div>
    </div>`;
  $("messages").appendChild(el);
  scrollToBottom(true);
  return {
    content: el.querySelector(".content"),
    extras: el.querySelector(".extras"),
    footer: el.querySelector(".msg__footer"),
    label: el.querySelector(".thinking-label"),
  };
}

function renderSources(view, sources) {
  if (!sources.length) {
    view.extras.innerHTML = `<p class="no-sources">No matching passages in your documents, so the model answered from general knowledge.</p>`;
    return;
  }
  const items = sources
    .map(
      (s, i) => `<li class="source">
        <div class="source__head"><span class="cite">${i + 1}</span>${escapeHtml(s.doc)} · page ${s.page}
          <span class="source__score">similarity ${s.score.toFixed(2)}</span></div>
        <div class="source__text">${escapeHtml(s.text)}</div>
      </li>`
    )
    .join("");
  view.extras.innerHTML = `<details class="sources"><summary>${sources.length} source${sources.length > 1 ? "s" : ""} from your documents</summary><ol>${items}</ol></details>`;
}

function renderStats(view, s, stopped) {
  const tags = [];
  if (s?.tokens_per_sec) tags.push(`<span class="tag tag--speed">${s.tokens_per_sec} tok/s</span>`);
  if (s?.time_to_first_token_ms != null) tags.push(`<span class="tag">first token ${fmtMs(s.time_to_first_token_ms)}</span>`);
  if (s?.total_ms != null) tags.push(`<span class="tag">total ${fmtMs(s.total_ms)}</span>`);
  if (s?.output_tokens) tags.push(`<span class="tag">${s.output_tokens} tokens</span>`);
  if (s?.retrieval_ms != null) tags.push(`<span class="tag">search ${fmtMs(s.retrieval_ms)}</span>`);
  if (s?.model_load_ms > 1000) tags.push(`<span class="tag">model loaded in ${fmtMs(s.model_load_ms)}</span>`);
  if (stopped) tags.push(`<span class="tag tag--stopped">stopped</span>`);
  view.footer.innerHTML = tags.join("");

  if (!s) return;
  const set = (id, v) => { const el = $(id); el.textContent = v; el.parentElement.classList.remove("flash"); void el.offsetWidth; el.parentElement.classList.add("flash"); };
  set("sSpeed", s.tokens_per_sec ?? "–");
  set("sFirst", fmtMs(s.time_to_first_token_ms));
  set("sTotal", fmtMs(s.total_ms));
  set("sOut", s.output_tokens ?? "–");
  set("sPrompt", s.prompt_tokens ?? "–");
}

function showError(view, message) {
  view.content.classList.remove("streaming");
  view.content.innerHTML = `<div class="error">${inline(escapeHtml(message))}</div>`;
}

/* ------------------------------------------------------------------ chat */

function setBusy(busy) {
  state.busy = busy;
  $("send").classList.toggle("is-stop", busy);
  $("send").title = busy ? "Stop generating" : "Send (Enter)";
  updateComposer();
}

function updateComposer() {
  const hasText = $("input").value.trim().length > 0;
  $("send").disabled = !state.busy && (!hasText || !state.model);
}

async function sendMessage(text) {
  text = text.trim();
  if (!text || state.busy || !state.model) return;

  hideWelcome();
  state.messages.push({ role: "user", content: text });
  addUserMessage(text);
  $("input").value = "";
  autoResize();

  const useDocs = $("useDocs").checked && state.docs.length > 0;
  const view = addAssistantMessage(useDocs ? "Searching your documents…" : "Thinking…");
  const slowTimer = setTimeout(() => { if (view.label) view.label.textContent = "Loading the model into memory (first message can take a few seconds)…"; }, 3500);

  setBusy(true);
  state.controller = new AbortController();
  let answer = "";
  let stats = null;
  let failed = false;
  let stopped = false;
  let frame = null;
  const paint = () => {
    frame = null;
    view.content.innerHTML = renderMarkdown(answer);
    scrollToBottom();
  };

  const handle = (ev) => {
    if (ev.type === "sources") {
      renderSources(view, ev.sources);
      if (view.label) view.label.textContent = "Thinking…";
    } else if (ev.type === "token") {
      if (!answer) { clearTimeout(slowTimer); view.content.classList.add("streaming"); }
      answer += ev.content;
      if (!frame) frame = requestAnimationFrame(paint);
    } else if (ev.type === "done") {
      stats = ev.stats;
    } else if (ev.type === "error") {
      failed = true;
      showError(view, ev.message);
    }
  };

  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        model: state.model,
        messages: state.messages,
        temperature: parseFloat($("temperature").value),
        use_documents: useDocs,
      }),
      signal: state.controller.signal,
    });
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      throw new Error(typeof body.detail === "string" ? body.detail : `Server error (${res.status})`);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let nl;
      while ((nl = buffer.indexOf("\n")) >= 0) {
        const line = buffer.slice(0, nl).trim();
        buffer = buffer.slice(nl + 1);
        if (line) handle(JSON.parse(line));
      }
    }
  } catch (e) {
    if (e.name === "AbortError") stopped = true;
    else { failed = true; showError(view, e.message); }
  } finally {
    clearTimeout(slowTimer);
    if (frame) cancelAnimationFrame(frame);
    if (!failed) {
      if (answer) paint();
      else if (stopped) view.content.innerHTML = `<p class="no-sources">Stopped before the model answered.</p>`;
    }
    view.content.classList.remove("streaming");

    if (answer) state.messages.push({ role: "assistant", content: answer });
    else state.messages.pop(); // no answer: drop the question so the history stays clean
    if (answer || stats) renderStats(view, stats, stopped);

    state.controller = null;
    setBusy(false);
    $("input").focus();
  }
}

function newChat() {
  if (state.controller) state.controller.abort();
  state.messages = [];
  $("messages").innerHTML = "";
  $("messages").appendChild(welcomeTemplate.cloneNode(true));
  bindSuggestions();
  $("input").focus();
}

/* ------------------------------------------------------------------ wiring */

function autoResize() {
  const t = $("input");
  t.style.height = "auto";
  t.style.height = Math.min(t.scrollHeight, 200) + "px";
  updateComposer();
}

function bindSuggestions() {
  document.querySelectorAll(".suggestion").forEach((b) =>
    b.addEventListener("click", () => sendMessage(b.dataset.prompt))
  );
}

$("composer").addEventListener("submit", (e) => {
  e.preventDefault();
  if (state.busy) state.controller?.abort();
  else sendMessage($("input").value);
});

$("input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    if (!state.busy) sendMessage($("input").value);
  }
});
$("input").addEventListener("input", autoResize);

$("model").addEventListener("change", (e) => setModel(e.target.value));
$("temperature").addEventListener("input", (e) => ($("tempValue").textContent = parseFloat(e.target.value).toFixed(1)));
$("useDocs").addEventListener("change", renderDocs);
document.querySelector(".sidebar").addEventListener("click", (e) => {
  const btn = e.target.closest(".dl");
  if (btn && !btn.disabled) pullModel(btn);
});
$("quit").addEventListener("click", async () => {
  state.quit = true;
  state.controller?.abort();
  try { await fetch("/api/shutdown", { method: "POST" }); } catch {}
  $("stopped").hidden = false;
});
$("newChat").addEventListener("click", newChat);

$("fileInput").addEventListener("change", (e) => uploadPdf(e.target.files[0]));
$("docList").addEventListener("click", (e) => {
  const btn = e.target.closest(".doc__remove");
  if (btn) removeDoc(btn.dataset.id);
});

const zone = $("dropzone");
["dragenter", "dragover"].forEach((t) => zone.addEventListener(t, (e) => { e.preventDefault(); zone.classList.add("is-over"); }));
["dragleave", "drop"].forEach((t) => zone.addEventListener(t, (e) => { e.preventDefault(); zone.classList.remove("is-over"); }));
zone.addEventListener("drop", (e) => uploadPdf(e.dataTransfer.files[0]));
// Dropping a file anywhere else on the page should not open it in the browser.
window.addEventListener("dragover", (e) => e.preventDefault());
window.addEventListener("drop", (e) => e.preventDefault());

const welcomeTemplate = $("welcome").cloneNode(true);
bindSuggestions();
refreshHealth();
$("input").focus();
