"use strict";

const $ = id => document.getElementById(id);
const icons = {
  layout: '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18M9 9v12"/>',
  panel: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/>',
  history: '<path d="M3 11a9 9 0 1 1 2.4 7M3 4v7h7M12 7v5l3 2"/>',
  files: '<rect x="7" y="6" width="12" height="15" rx="2"/><path d="M5 17H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10M10 11h6M10 15h4"/>',
  file: '<path d="M5 3h9l5 5v12a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1zM14 3v6h5M8 13h8M8 17h6"/>',
  book: '<path d="M12 6c-3-2-6-2-9-1v13c3-1 6-1 9 1 3-2 6-2 9-1V5c-3-1-6-1-9 1zM12 6v13"/>',
  server: '<rect x="3" y="4" width="18" height="6" rx="2"/><rect x="3" y="14" width="18" height="6" rx="2"/><path d="M6.5 7h1M6.5 17h1"/>',
  sliders: '<path d="M3 7h4m4 0h10M3 17h10m4 0h4"/><circle cx="9" cy="7" r="2"/><circle cx="15" cy="17" r="2"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  folder: '<path d="M3 8V6a1.5 1.5 0 0 1 1.5-1.5H9l2 2h8a1.5 1.5 0 0 1 1.5 1.5v9.5A1.5 1.5 0 0 1 19 19H4.5A1.5 1.5 0 0 1 3 17.5z"/>',
  swap: '<path d="M3 8h16m-4-4 4 4-4 4M21 16H5l4-4m-4 4 4 4"/>',
  translate: '<path d="M3 6h11M8.5 3v3M5 9c1.5 3.5 4 5.5 7 7M12 6c-.8 5-3.5 9-8 12M13 21l4-10 4 10M14.5 17.5h5"/>',
  search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
  x: '<path d="m6 6 12 12M18 6 6 18"/>',
  left: '<path d="m14.5 5-7 7 7 7"/>', right: '<path d="m9.5 5 7 7-7 7"/>',
  download: '<path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/>',
  trash: '<path d="M3.5 6h17M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7"/>',
  archive: '<rect x="3" y="4" width="18" height="5" rx="1.5"/><path d="M5 9v11h14V9M10 13h4"/>',
};

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "ico");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = icons[name] || "";
  return svg;
}
document.querySelectorAll("[data-icon]").forEach(el => el.replaceWith(icon(el.dataset.icon)));

function node(tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== undefined) el.textContent = text;
  return el;
}
function action(label, handler, symbol, className = "text-action") {
  const el = node("button", className);
  el.type = "button";
  if (symbol) el.append(icon(symbol));
  if (className === "icon-button") {
    el.title = label;
    el.setAttribute("aria-label", label);
  } else {
    el.append(label);
  }
  el.addEventListener("click", handler);
  return el;
}
function empty(title, description, symbol = "archive") {
  const el = node("div", "empty");
  const copy = node("div");
  copy.append(node("strong", "", title), node("p", "", description));
  el.append(icon(symbol), copy);
  return el;
}
function fileMark() {
  const mark = node("div", "file-mark");
  mark.append(icon("file"));
  return mark;
}
let toastTimeout;
function notify(message) {
  $("toast").textContent = message;
  $("toast").hidden = false;
  clearTimeout(toastTimeout);
  toastTimeout = setTimeout(() => { $("toast").hidden = true; }, 3800);
}
function formError(message = "") {
  $("form-error").textContent = message;
  $("form-error").hidden = !message;
}
async function api(path, init = {}) {
  let response;
  try {
    const headers = {"X-Studio-Request":"1", ...init.headers};
    if (accountTag) headers["X-Studio-Account"] = accountTag;
    response = await fetch(path, {...init, headers});
  } catch {
    throw new Error("无法连接工作台，请重新打开 SSH 启动器。");
  }
  if (!response.ok) {
    if (response.status === 401) location.replace("/login" + location.hash);
    const body = await response.json().catch(() => ({}));
    if (body.code === "account_changed") location.reload();
    throw new Error(typeof body.detail === "string" ? body.detail : "请求失败，请稍后重试。");
  }
  return response.json();
}

const languages = {
  en: "英语", "zh-CN": "简体中文", "zh-TW": "繁體中文", ja: "日语", ko: "韩语", fr: "法语",
  de: "德语", es: "西班牙语", ru: "俄语", pt: "葡萄牙语", it: "意大利语",
};
const states = {queued:"排队中", running:"翻译中", cancelling:"取消中", done:"已完成", failed:"失败", cancelled:"已取消"};
const active = job => ["running", "queued", "cancelling"].includes(job.status);
const formatNames = {mono: "仅译文", dual: "双语对照", both: "译文和双语"};
let storeKey = "";
let accountTag = "";
let prefs = {};
let jobs = [], drafts = [], engine = null, busy = false, historyLoaded = false, connectionFailed = false;
let queueRevision = "", pollTimer, readerJob, readerMode, readerPage, engineRevision = "", polling = false;
let mutationCount = 0;
const isHistory = () => location.hash === "#history";
function fillSelect(el, entries) {
  el.replaceChildren(...entries.map(([value, label]) => new Option(label, value)));
}
fillSelect($("source"), [...Object.entries(languages), ["auto", "自动识别"]]);
fillSelect($("target"), Object.entries(languages));
function loadBasicPreferences(username) {
  storeKey = "duiye.settings.v2." + username;
  try { prefs = JSON.parse(localStorage.getItem(storeKey) || "{}") || {}; } catch {}
  $("source").value = prefs.source in languages || prefs.source === "auto" ? prefs.source : "en";
  $("target").value = prefs.target in languages ? prefs.target : "zh-CN";
  document.querySelectorAll("input[name=format]").forEach(el => { el.checked = el.value === (prefs.output in formatNames ? prefs.output : "both"); });
  $("swap").disabled = $("source").value === "auto";
}
function chosenFormat() {
  return document.querySelector("input[name=format]:checked").value;
}
function savePrefs() {
  if (!storeKey) return;
  prefs = {source:$("source").value, target:$("target").value, engine:$("engine").value, output:chosenFormat()};
  try { localStorage.setItem(storeKey, JSON.stringify(prefs)); } catch {}
  $("swap").disabled = $("source").value === "auto";
  formError();
  syncAdvancedEngine();
}
$("swap").disabled = $("source").value === "auto";
for (const control of [$("source"), $("target"), $("engine"), ...document.querySelectorAll("input[name=format]")]) {
  control.addEventListener("change", savePrefs);
}
$("swap").onclick = () => {
  const from = $("source").value;
  if (from === "auto") return;
  $("source").value = $("target").value;
  $("target").value = from;
  savePrefs();
};
$("page-mode").onchange = () => {
  $("range-box").hidden = $("page-mode").value !== "range";
  if (!$("range-box").hidden) $("page-range").focus();
  formError();
};
$("page-range").oninput = () => formError();

function syncEngine(info) {
  engine = info;
  const revision = JSON.stringify(info);
  if (revision !== engineRevision) {
    engineRevision = revision;
    const selected = $("engine").value;
    fillSelect($("engine"), info.engines.length
      ? info.engines.map(name => [name, name === info.default ? name + " · 服务器默认" : name])
      : [["", "翻译引擎离线"]]);
    $("engine").value = [selected, prefs.engine, info.default].find(name => info.engines.includes(name)) || "";
    $("engine-version").textContent = info.version ? "pdf2zh2 " + info.version : "pdf2zh2";
    syncAdvancedEngine();
  }
  connectionFailed = false;
  setConnection(info.online ? "引擎已连接" : "引擎离线", info.online ? "online" : "offline");
  setSubmit();
}
function setConnection(label, status) {
  $("connection").className = "connection " + status;
  $("connection").lastElementChild.textContent = label;
}
function setSubmit() {
  $("submit").disabled = busy || !drafts.length || !engine?.online || connectionFailed;
  $("submit").lastElementChild.textContent = busy ? "正在提交…" : drafts.length > 1 ? "开始翻译（" + drafts.length + " 份）" : "开始翻译";
  $("choose").disabled = busy;
  $("sample").disabled = busy;
}
function humanSize(bytes) {
  return bytes < 1024 * 1024 ? Math.max(1, Math.round(bytes / 1024)) + " KB" : (bytes / 1048576).toFixed(1) + " MB";
}
function renderDrafts() {
  $("file-count").textContent = drafts.length + " 份文件";
  $("dropzone").classList.toggle("compact", drafts.length > 0);
  $("dropzone").querySelector("h3").textContent = drafts.length ? "继续拖入 PDF" : "将 PDF 拖到这里";
  $("drafts").hidden = !drafts.length;
  const rows = drafts.map(draft => {
    const row = node("div", "draft");
    const body = node("div");
    const title = node("span", "filename", draft.file.name);
    title.title = draft.file.name;
    const size = node("small", "", humanSize(draft.file.size));
    body.append(title, size);
    draft.sizeLabel = size;
    if (draft.error) body.append(node("small", "inline-error", draft.error));
    const remove = action("移除 " + draft.file.name, () => {
      drafts = drafts.filter(item => item !== draft);
      if (!drafts.some(item => item.error)) formError();
      renderDrafts();
    }, "x", "icon-button");
    remove.disabled = busy;
    row.append(fileMark(), body, remove);
    return row;
  });
  $("drafts").replaceChildren(...rows);
  setSubmit();
}
function addFiles(files) {
  if (busy) return;
  const errors = [];
  for (const file of files) {
    if (!/\.pdf$/i.test(file.name) || file.size > 200 * 1024 * 1024 || !file.size) {
      errors.push(file.name + " 不是可用的 PDF，或超过了 200 MB。");
      continue;
    }
    if (drafts.some(item => item.file.name === file.name && item.file.size === file.size && item.file.lastModified === file.lastModified)) continue;
    drafts.push({id: crypto.randomUUID(), file});
  }
  formError(errors.join(" "));
  renderDrafts();
}
$("choose").onclick = () => $("picker").click();
$("picker").onchange = () => { addFiles($("picker").files); $("picker").value = ""; };
const drop = $("dropzone");
let dragDepth = 0;
drop.ondragenter = event => { event.preventDefault(); dragDepth++; drop.classList.add("dragging"); };
drop.ondragover = event => { event.preventDefault(); event.dataTransfer.dropEffect = "copy"; };
drop.ondragleave = event => { event.preventDefault(); if (--dragDepth <= 0) drop.classList.remove("dragging"); };
drop.ondrop = event => { event.preventDefault(); dragDepth = 0; drop.classList.remove("dragging"); addFiles(event.dataTransfer.files); };
$("sample").onclick = async () => {
  try {
    const response = await fetch("/api/sample.pdf");
    if (!response.ok) throw new Error();
    addFiles([new File([await response.blob()], "采样笔记 · 示例.pdf", {type:"application/pdf", lastModified:1})]);
    notify("已添加两页英文示例，可直接开始翻译。");
  } catch { formError("未能读取示例 PDF，请检查连接。"); }
};
function options() {
  let pages = "";
  if ($("page-mode").value === "first") pages = "1";
  if ($("page-mode").value === "range") {
    pages = $("page-range").value.replace(/\s/g, "").replaceAll("，", ",").replaceAll("–", "-");
    if (!/^[1-9]\d*(?:-[1-9]\d*)?(?:,[1-9]\d*(?:-[1-9]\d*)?)*$/.test(pages)) {
      throw new Error("请填写页码，例如 1-3,5。");
    }
  }
  if ($("source").value === $("target").value) throw new Error("请选择不同的原文和译文语言。");
  return {source:$("source").value, target:$("target").value, engine:$("engine").value, output:chosenFormat(),
    pages, advanced:jobOverrides($("engine").value)};
}
function upload(draft, spec) {
  const data = new FormData();
  data.append("request_id", draft.id);
  data.append("options", JSON.stringify(spec));
  data.append("file", draft.file);
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/jobs");
    xhr.setRequestHeader("X-Studio-Request", "1");
    if (accountTag) xhr.setRequestHeader("X-Studio-Account", accountTag);
    xhr.responseType = "json";
    xhr.upload.onprogress = event => {
      if (event.lengthComputable) {
        draft.sizeLabel.textContent = event.loaded === event.total ? "正在检查 PDF…" :
          "正在上传 " + Math.round(100 * event.loaded / event.total) + "%";
      }
    };
    xhr.onload = () => {
      if (xhr.status === 401) location.replace("/login" + location.hash);
      if (xhr.response?.code === "account_changed") location.reload();
      if (xhr.status >= 200 && xhr.status < 300 && xhr.response?.id) resolve(xhr.response);
      else reject(new Error(typeof xhr.response?.detail === "string" ? xhr.response.detail : "提交失败，请重试。"));
    };
    xhr.onerror = () => reject(new Error("上传连接已断开。恢复 SSH 连接后，可再次提交。"));
    xhr.send(data);
  });
}
function rememberJob(job) {
  mutationCount++;
  jobs = [job, ...jobs.filter(item => item.id !== job.id)].sort((a,b) => b.created - a.created);
  historyLoaded = true;
  queueRevision = JSON.stringify(jobs);
  renderJobs();
}
$("submit").onclick = async () => {
  if (busy || !drafts.length) return;
  let spec;
  try { spec = options(); } catch (err) { formError(err.message); return; }
  busy = true;
  formError();
  renderDrafts();
  let accepted = 0;
  for (const draft of [...drafts]) {
    try {
      rememberJob(await upload(draft, spec));
      drafts = drafts.filter(item => item !== draft);
      accepted++;
    } catch (err) {
      draft.error = err.message;
    }
    renderDrafts();
  }
  busy = false;
  renderDrafts();
  if (drafts.length) formError(accepted ? "部分文件未能提交，请查看文件旁的提示。" : "提交失败，请查看文件旁的提示。");
  if (accepted) notify("已提交 " + accepted + " 份文件。关闭页面后，服务器会继续翻译。");
  await refresh();
};

const knownStages = [
  [/parse.*pdf|load.*pdf/i,"读取 PDF"], [/detect.*scan|scan.*detect/i,"检测扫描页"],
  [/layout|segment/i,"分析页面布局"], [/paragraph.*translat|translat.*paragraph|translate text/i,"翻译正文"],
  [/paragraph/i,"识别段落"], [/formula|math/i,"识别公式"], [/font/i,"处理字体"],
  [/type.?set|reflow/i,"排版译文"], [/glossary|term/i,"提取术语"], [/save|write|generate pdf/i,"生成 PDF"],
];
function phase(job) {
  const match = knownStages.find(([pattern]) => pattern.test(job.stage));
  return match ? match[1] : job.stage || states[job.status];
}
const dates = new Intl.DateTimeFormat("zh-CN", {month:"numeric", day:"numeric", hour:"2-digit", minute:"2-digit", hour12:false});
function jobRow(job) {
  const row = node("article", "job-row");
  const data = node("div");
  const name = node("span", "filename", job.name);
  name.title = job.name;
  const meta = node("div", "job-meta");
  meta.append(node("span", "status " + job.status, states[job.status]), node("span", "", job.options.engine),
    node("span", "", job.options.pages ? "第 " + job.options.pages + " 页" : job.pages + " 页"),
    node("span", "", dates.format(new Date(job.created * 1000))));
  data.append(name, meta);
  const actions = node("div", "job-actions");
  function add(label, fn, symbol, className) {
    const btn = action(label, fn, symbol, className);
    btn.dataset.focus = job.id + "-" + label;
    actions.append(btn);
  }
  add(job.status === "done" ? "阅读译文" : "查看原文", () => openReader(job), "book");
  if (job.status === "done") {
    const variant = job.outputs.dual ? "dual" : "mono";
    const link = node("a", "icon-button download-short");
    link.href = "/api/jobs/" + job.id + "/file/" + variant;
    link.download = "";
    link.title = variant === "dual" ? "下载双语 PDF" : "下载译文 PDF";
    link.setAttribute("aria-label", link.title);
    link.dataset.focus = job.id + "-download";
    link.append(icon("download"));
    actions.append(link);
  }
  if (["running", "queued"].includes(job.status)) add("取消", () => jobAction(job, "cancel"));
  if (["failed", "cancelled"].includes(job.status)) add("重试", () => jobAction(job, "retry"));
  if (isHistory()) add("查看任务参数", () => openJobSettings(job), "sliders", "icon-button");
  if (!active(job) && isHistory() && !job.example) add("删除任务", () => deleteJob(job), "trash", "icon-button");
  row.append(fileMark(), data, actions);
  if (job.status === "running" || job.status === "cancelling") {
    const extra = node("div", "job-extra");
    const label = node("div", "progress-label");
    const count = job.total > 0 && job.current != null ? " · " + job.current + "/" + job.total : "";
    label.append(node("span", "", phase(job) + count), node("span", "", job.progress + "%"));
    const bar = node("div", "bar");
    const fill = node("i");
    fill.style.width = Math.max(0, Math.min(100, job.progress)) + "%";
    bar.append(fill);
    extra.append(label, bar);
    row.append(extra);
  } else if (job.status === "failed" && job.error) {
    row.append(node("p", "job-extra error", job.error));
  }
  return row;
}
function renderJobs() {
  const focused = document.activeElement?.dataset.focus;
  const first = jobs.slice(0, 3);
  const loading = connectionFailed ? "工作台连接已断开" : "正在读取任务";
  const hint = connectionFailed ? "重新打开 Mac 启动器即可恢复连接。" : "正在从服务器获取记录。";
  const blank = () => historyLoaded ? empty("还没有翻译任务", "提交 PDF 后，翻译进度和结果会出现在这里。") : empty(loading, hint);
  $("recent-list").replaceChildren(...(first.length ? first.map(jobRow) : [blank()]));
  const query = $("search").value.trim().toLocaleLowerCase();
  const filter = $("filter").value;
  const matches = jobs.filter(job => job.name.toLocaleLowerCase().includes(query) &&
    (filter === "all" || (filter === "active" ? active(job) : job.status === filter)));
  $("history-list").replaceChildren(...(matches.length ? matches.map(jobRow) : [jobs.length
    ? empty("没有匹配的任务", "可调整关键词或状态筛选。", "search") : blank()]));
  const count = jobs.filter(active).length;
  $("active-count").hidden = !count;
  $("active-count").textContent = count;
  const visible = $(isHistory() ? "history-list" : "recent-list");
  if (focused) [...visible.querySelectorAll("[data-focus]")].find(el => el.dataset.focus === focused)?.focus({preventScroll:true});
}
async function jobAction(job, verb) {
  try {
    rememberJob(await api("/api/jobs/" + job.id + "/" + verb, {method:"POST"}));
    await refresh();
  } catch (err) { notify(err.message); }
}
function deleteJob(job) {
  const dialog = $("confirm-delete");
  dialog.returnValue = "";
  dialog.onclose = async () => {
    if (dialog.returnValue !== "delete") return;
    try { await api("/api/jobs/" + job.id, {method:"DELETE"}); await refresh(); }
    catch (err) { notify(err.message); }
  };
  dialog.showModal();
}
$("search").oninput = renderJobs;
$("filter").onchange = renderJobs;

const modeNames = {pair:"同步对照", mono:"译文", dual:"双语 PDF", source:"原文"};
function modes(job) {
  const result = ["source"];
  if (job.outputs.mono) result.unshift("pair", "mono");
  if (job.outputs.dual) result.splice(result.length - 1, 0, "dual");
  return result;
}
function openReader(job) {
  readerJob = job;
  readerMode = modes(job)[0];
  readerPage = 1;
  $("zoom").value = "100";
  $("reader-title").textContent = job.name;
  $("reader").showModal();
  document.body.style.overflow = "hidden";
  renderReader();
}
function sourcePageInPair(job, page) {
  if (!job.options.pages || job.outputs.mono === job.pages) return page;
  const selected = new Set();
  for (const part of job.options.pages.split(",")) {
    const [start, end = start] = part.split("-").map(Number);
    for (let number = start; number <= end; number++) selected.add(number);
  }
  return [...selected].sort((a,b) => a-b)[page-1] || page;
}
function renderReader() {
  const job = readerJob;
  const count = readerMode === "source" ? job.pages : readerMode === "pair"
    ? Math.min(job.pages, job.outputs.mono) : job.outputs[readerMode];
  readerPage = Math.min(readerPage, count);
  $("read-modes").replaceChildren(...modes(job).map(mode => {
    const el = action(modeNames[mode], () => { readerMode = mode; renderReader(); }, null, "reader-mode");
    el.setAttribute("aria-pressed", String(readerMode === mode));
    return el;
  }));
  $("jump").value = readerPage;
  $("jump").dataset.count = count;
  $("page-label").textContent = "/ " + count;
  $("previous").disabled = readerPage === 1;
  $("next").disabled = readerPage >= count;
  const spread = node("div", "spread" + (readerMode === "pair" ? " pair" : ""));
  const zoom = Number($("zoom").value);
  spread.style.width = zoom + "%";
  spread.style.maxWidth = readerMode === "pair" ? "none" : (920 * zoom / 100) + "px";
  const variants = readerMode === "pair" ? ["source", "mono"] : [readerMode];
  for (const kind of variants) {
    const actualPage = readerMode === "pair" && kind === "source" ? sourcePageInPair(job, readerPage) : readerPage;
    const figure = node("div", "sheet-view");
    figure.append(node("span", "", modeNames[kind] + " · 第 " + actualPage + " 页"));
    const img = node("img");
    img.alt = modeNames[kind] + "第 " + actualPage + " 页";
    img.src = "/api/jobs/" + job.id + "/preview/" + kind + "/" + actualPage;
    img.onerror = () => img.replaceWith(node("p", "inline-error", "预览加载失败，可下载 PDF 阅读。"));
    figure.append(img);
    spread.append(figure);
  }
  $("reader-body").replaceChildren(spread);
  $("reader-body").scrollTop = 0;
  const variantsToSave = ["source", ...["mono", "dual"].filter(k => job.outputs[k])];
  if (job.has_glossary) variantsToSave.push("glossary");
  $("downloads").replaceChildren(...variantsToSave.map(kind => {
    const el = node("a", "button quiet");
    el.href = "/api/jobs/" + job.id + "/file/" + kind;
    el.download = "";
    el.append(icon("download"), "下载" + (kind === "glossary" ? "术语表" : modeNames[kind]));
    return el;
  }));
}
$("reader-close").onclick = () => $("reader").close();
$("reader").onclose = () => { readerJob = null; document.body.style.overflow = ""; };
$("previous").onclick = () => { readerPage--; renderReader(); };
$("next").onclick = () => { readerPage++; renderReader(); };
$("zoom").onchange = renderReader;
function commitPage() {
  const value = Number($("jump").value);
  if (Number.isInteger(value) && value >= 1 && value <= Number($("jump").dataset.count) && value !== readerPage) {
    readerPage = value;
    renderReader();
  } else {
    $("jump").value = readerPage;
  }
}
$("jump").onblur = commitPage;
$("jump").onkeydown = event => {
  if (event.key === "Enter") {
    event.preventDefault();
    commitPage();
    $("jump").blur();
  }
};
$("reader").addEventListener("keydown", event => {
  if (event.target.matches("input, select")) return;
  if (event.key === "ArrowRight" && !$("next").disabled) { event.preventDefault(); $("next").click(); }
  if (event.key === "ArrowLeft" && !$("previous").disabled) { event.preventDefault(); $("previous").click(); }
});
function route() {
  const view = isHistory() ? "history" : location.hash === "#settings" ? "settings" : "workspace";
  $("crumb-view").textContent = {workspace:"翻译工作台", history:"任务记录", settings:"详细参数"}[view];
  document.title = "对页 · " + $("crumb-view").textContent;
  for (const name of ["workspace", "history", "settings"]) {
    $(name).hidden = name !== view;
    const el = $("nav-" + name);
    if (name === view) el.setAttribute("aria-current", "page");
    else el.removeAttribute("aria-current");
  }
  renderJobs();
  if (view === "settings") renderAdvanced();
  window.scrollTo(0, 0);
}
async function refresh() {
  if (polling) return;
  clearTimeout(pollTimer);
  polling = true;
  const before = mutationCount;
  try {
    const [items, info] = await Promise.all([api("/api/jobs"), api("/api/engine")]);
    syncEngine(info);
    const revision = JSON.stringify(items);
    if (before === mutationCount && (!historyLoaded || revision !== queueRevision)) {
      jobs = items;
      historyLoaded = true;
      queueRevision = revision;
      renderJobs();
    }
  } catch {
    connectionFailed = true;
    setConnection("连接已断开", "offline");
    setSubmit();
    if (!historyLoaded) renderJobs();
  } finally {
    polling = false;
    pollTimer = setTimeout(refresh, jobs.some(active) ? 1250 : 5000);
  }
}
async function startStudio() {
  try {
    const profile = await api("/api/settings");
    accountTag = profile.account_tag;
    $("account-name").textContent = profile.username;
    loadBasicPreferences(profile.username);
    initializeAdvanced(profile);
    route();
    renderDrafts();
    await refresh();
  } catch (err) {
    formError(err.message);
    setConnection("连接已断开", "offline");
  }
}
$("logout").onclick = async () => {
  try {
    await api("/api/auth/logout", {method:"POST"});
    location.replace("/login");
  } catch (err) { notify(err.message); }
};
window.addEventListener("pageshow", event => { if (event.persisted) location.reload(); });
window.addEventListener("hashchange", route);
document.addEventListener("visibilitychange", () => { if (!document.hidden && storeKey) refresh(); });
window.addEventListener("DOMContentLoaded", startStudio);
