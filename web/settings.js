"use strict";

let configProfile = null;
let savedConfig = {}, editedConfig = {}, group = "engine";
let savingConfig = false;
const own = (obj, key) => Object.prototype.hasOwnProperty.call(obj, key);

function initializeAdvanced(profile) {
  configProfile = profile;
  savedConfig = {...profile.values};
  editedConfig = {...savedConfig};
  renderAdvanced();
}
function matchesEngine(field, name) {
  if (["OpenAI", "DeepSeek", "Bing"].includes(field.section)) return field.section === name;
  return !field.llm || name !== "Bing";
}
function jobOverrides(name) {
  if (!configProfile) return {};
  return Object.fromEntries(configProfile.fields.filter(f => matchesEngine(f, name) && own(savedConfig, f.key))
    .map(f => [f.key, savedConfig[f.key]]));
}
function syncAdvancedEngine() {
  if (!configProfile || !engine) return;
  fillSelect($("config-engine"), engine.engines.map(name => [name, name]));
  $("config-engine").value = $("engine").value;
  $("config-engine").disabled = !engine.engines.length;
  renderAdvanced();
}
$("config-engine").onchange = () => {
  $("engine").value = $("config-engine").value;
  savePrefs();
};
function describeValue(field, value) {
  if (value === null || value === undefined || value === "") return field.fallback || "引擎默认";
  if (field.kind === "bool") return (field.labels || ["关闭", "开启"])[value ? 1 : 0];
  if (field.kind === "choice") return field.choices[value] || String(value);
  if (field.kind === "csv") return "已载入 CSV · " + humanSize(new Blob([value]).size);
  return String(value);
}
function configError(message = "") {
  $("config-error").textContent = message;
  $("config-error").hidden = !message;
}
function configStatus() {
  const name = $("engine").value;
  const saved = Object.keys(jobOverrides(name)).length;
  const pending = configProfile.fields.some(f => editedConfig[f.key] !== savedConfig[f.key]);
  const count = configProfile.fields.filter(f => matchesEngine(f, name) && own(editedConfig, f.key)).length;
  $("advanced-link").textContent = saved ? "详细参数 · " + saved : "详细参数";
  $("config-note").textContent = (count ? "当前引擎已自定义 " + count + " 项" : "当前引擎沿用服务器默认值") + (pending ? " · 有未保存的修改" : "");
  $("config-reset").disabled = !Object.keys(editedConfig).length || savingConfig;
  $("config-save").disabled = savingConfig;
}
function editValue(field, row, value) {
  if (value === undefined) delete editedConfig[field.key];
  else editedConfig[field.key] = value;
  row.classList.toggle("changed", own(editedConfig, field.key));
  configError();
  configStatus();
}
function buildField(field) {
  const {key, kind} = field;
  const row = node("div", "param " + kind);
  row.classList.toggle("changed", own(editedConfig, key));
  const label = node("label", "", field.label);
  const id = "param-" + key;
  label.htmlFor = id;
  row.append(label);
  const value = editedConfig[key];
  const defaultText = describeValue(field, engine?.defaults?.[key]);
  const placeholder = "服务器默认 · " + defaultText;
  let control;
  if (kind === "bool" || kind === "choice") {
    control = node("select");
    const choices = kind === "bool" ? [["false",describeValue(field,false)],["true",describeValue(field,true)]] :
      Object.entries(field.choices).filter(([v]) => key !== "term_engine" || v === "main" || engine?.engines.includes(v));
    fillSelect(control, [["", placeholder], ...choices]);
    control.value = value === undefined ? "" : String(value);
    control.onchange = () => {
      const raw = control.value;
      editValue(field, row, raw === "" ? undefined : kind === "bool" ? raw === "true" : raw);
    };
    row.append(control);
  } else if (kind === "csv") {
    control = node("input");
    control.type = "file";
    control.accept = ".csv,text/csv";
    const line = node("div", "csv-row");
    const remove = action("清除术语表", () => { editValue(field, row, undefined); renderAdvanced(); });
    remove.hidden = !value;
    line.append(control, remove);
    row.append(line);
    if (value) row.append(node("small", "", describeValue(field, value)));
    control.onchange = async () => {
      const file = control.files[0];
      if (!file) return;
      try {
        if (file.size > field.limit) throw new Error("术语表最大支持 256 KB。");
        const content = new TextDecoder("utf-8", {fatal:true}).decode(await file.arrayBuffer()).trim();
        if (!content) throw new Error("术语 CSV 为空。");
        editValue(field, row, content);
        renderAdvanced();
      } catch (err) { configError(err instanceof TypeError ? "请使用 UTF-8 编码的术语 CSV。" : err.message); }
    };
  } else {
    control = node(kind === "long" ? "textarea" : "input");
    if (kind === "int" || kind === "number") {
      control.type = "number";
      control.step = kind === "int" ? "1" : "any";
      if (field.min !== undefined) control.min = field.min;
      if (field.max !== undefined) control.max = field.max;
    } else if (field.limit) {
      control.maxLength = field.limit;
    }
    control.placeholder = kind === "long" ? "沿用服务器提示词" : placeholder;
    control.value = value ?? "";
    control.oninput = () => {
      const raw = control.value;
      const number = kind === "int" || kind === "number";
      editValue(field, row, control.validity.badInput ? NaN : raw.trim() === "" ? undefined : number ? Number(raw) : raw);
    };
    row.append(control);
  }
  control.id = id;
  if (field.hint || field.min !== undefined) {
    const bounds = field.min === undefined ? "" : field.max === undefined ? "最小值 " + field.min : "范围 " + field.min + " 至 " + field.max;
    const hint = node("small", "", [field.hint, bounds].filter(Boolean).join(" "));
    hint.id = id + "-help";
    control.setAttribute("aria-describedby", hint.id);
    row.append(hint);
  }
  return row;
}
function renderAdvanced() {
  if (!configProfile) return;
  const groups = Object.entries(configProfile.groups);
  const tabs = groups.map(([id, title], index) => {
    const tab = action(title, () => choose(id));
    tab.id = "tab-" + id;
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-selected", String(id === group));
    tab.setAttribute("aria-controls", "config-fields");
    tab.tabIndex = id === group ? 0 : -1;
    tab.onkeydown = event => {
      const offsets = {ArrowLeft:-1, ArrowRight:1, Home:-index, End:groups.length - index - 1};
      if (own(offsets,event.key)) {
        event.preventDefault();
        choose(groups[(index + offsets[event.key] + groups.length) % groups.length][0]);
      }
    };
    return tab;
  });
  function choose(id) {
    group = id;
    renderAdvanced();
    $("tab-" + id).focus({preventScroll:true});
  }
  $("config-tabs").replaceChildren(...tabs);
  $("config-fields").setAttribute("aria-labelledby", "tab-" + group);
  const fields = configProfile.fields.filter(f => f.group === group && matchesEngine(f, $("engine").value));
  $("config-fields").replaceChildren(...fields.map(buildField));
  configStatus();
}
$("config-reset").onclick = () => {
  editedConfig = {};
  configError();
  renderAdvanced();
};
$("config-save").onclick = async () => {
  if (!configProfile || savingConfig) return;
  for (const f of configProfile.fields) {
    if (!own(editedConfig,f.key) || !["int","number"].includes(f.kind)) continue;
    const v = editedConfig[f.key];
    if (!Number.isFinite(v) || (f.kind === "int" && !Number.isInteger(v)) ||
        (f.min !== undefined && v < f.min) || (f.max !== undefined && v > f.max)) {
      group = f.group;
      renderAdvanced();
      $("param-" + f.key)?.focus();
      configError("请检查「" + f.label + "」的取值。");
      return;
    }
  }
  savingConfig = true;
  configStatus();
  try {
    const result = await api("/api/settings", {method:"PUT", headers:{"Content-Type":"application/json"}, body:JSON.stringify(editedConfig)});
    savedConfig = {...result.values};
    editedConfig = {...savedConfig};
    configError();
    location.hash = "#workspace";
    notify("参数已保存，将用于新提交的任务。");
  } catch (err) { configError(err.message); }
  finally { savingConfig = false; renderAdvanced(); }
};
async function openJobSettings(job) {
  try {
    const opts = await api("/api/jobs/" + job.id + "/settings");
    $("job-config-title").textContent = job.name;
    const list = node("dl", "setting-summary");
    const add = (name,value) => list.append(node("dt", "", name), node("dd", "", value));
    add("翻译引擎", opts.engine);
    add("语言", (languages[opts.source] || "自动识别") + " → " + languages[opts.target]);
    add("页码", opts.pages || "全部页面");
    add("输出文件", formatNames[opts.output]);
    const overrides = opts.advanced || {};
    if (!Object.keys(overrides).length) add("详细参数", "全部沿用服务器默认值");
    for (const f of configProfile.fields) {
      if (own(overrides, f.key)) add(f.label, describeValue(f, overrides[f.key]));
    }
    $("job-config-values").replaceChildren(list);
    $("job-config").showModal();
  } catch (err) { notify(err.message); }
}
$("job-config-close").onclick = () => $("job-config").close();
