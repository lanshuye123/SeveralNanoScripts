import { WorkbenchRuntime, formatBytes, formatDuration } from "./runtime.js";
import { Terminal } from "./terminal.js";
import { FilesystemManager } from "./fs-manager.js";

const $ = (id) => document.getElementById(id);

const el = {
  siteTitle: $("site-title"),
  siteSubtitle: $("site-subtitle"),
  filesButton: $("files-button"),
  themeToggle: $("theme-toggle"),
  aboutButton: $("about-button"),
  searchInput: $("search-input"),
  scriptCount: $("script-count"),
  scriptList: $("script-list"),
  listEmpty: $("list-empty"),
  listEmptyText: $("list-empty-text"),
  clearSearch: $("clear-search"),
  runtimeDot: $("runtime-dot"),
  runtimeStatus: $("runtime-status"),
  retryButton: $("retry-button"),
  scriptPath: $("script-path"),
  scriptTitle: $("script-title"),
  scriptSummary: $("script-summary"),
  scriptBadges: $("script-badges"),
  helpButton: $("help-button"),
  examples: $("examples"),
  terminal: $("terminal"),
  terminalOutput: $("terminal-output"),
  terminalInput: $("terminal-input"),
  terminalPrompt: $("terminal-prompt"),
  terminalSend: $("terminal-send"),
  terminalCwd: $("terminal-cwd"),
  terminalStatusText: $("terminal-status-text"),
  terminalHint: $("terminal-hint"),
  terminalExit: $("terminal-exit"),
  replButton: $("repl-button"),
  clearButton: $("clear-button"),
  helpDialog: $("help-dialog"),
  helpKicker: $("help-kicker"),
  helpTitle: $("help-title"),
  helpBody: $("help-body"),
  helpCopy: $("help-copy"),
  aboutDialog: $("about-dialog"),
  aboutPyodide: $("about-pyodide"),
  aboutPython: $("about-python"),
  aboutCommit: $("about-commit"),
  aboutGenerated: $("about-generated"),
  aboutRepo: $("about-repo"),
  toast: $("toast"),
  fsToast: $("fs-toast"),
};

const state = {
  manifest: null,
  runtime: null,
  fs: null,
  terminal: null,
  ready: false,
  selectedId: null,
  search: "",
  cwd: "/work",
  running: false,
  shellBusy: false,
  replActive: false,
  lastFocus: null,
};

let toastTimer = 0;
let themeMedia = null;

// ---------------------------------------------------------------------------
// Basic helpers
// ---------------------------------------------------------------------------
function messageOf(error) {
  if (!error) return "未知错误";
  if (typeof error === "string") return error;
  return error.message || String(error);
}

function toast(text) {
  el.toast.textContent = text;
  el.toast.classList.add("show");
  if (el.fsToast) {
    el.fsToast.textContent = text;
    el.fsToast.classList.add("show");
  }
  clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => {
    el.toast.classList.remove("show");
    el.fsToast?.classList.remove("show");
  }, 2600);
}

function normalizePath(path) {
  const parts = [];
  for (const part of String(path || "/").split("/")) {
    if (!part || part === ".") continue;
    if (part === "..") parts.pop();
    else parts.push(part);
  }
  return `/${parts.join("/")}`;
}

function resolvePath(input) {
  let value = String(input || "").trim();
  if (!value) return state.cwd;
  if (value === "~") return "/work";
  if (value.startsWith("~/")) value = `/work/${value.slice(2)}`;
  if (value.startsWith("/")) return normalizePath(value);
  return normalizePath(`${state.cwd}/${value}`);
}

function quoteArg(value) {
  const text = String(value);
  return /[\s"'\\]/.test(text) ? `"${text.replace(/(["\\])/g, "\\$1")}"` : text;
}

function tokenize(line) {
  const result = [];
  let token = "";
  let quote = null;
  let escaped = false;
  let started = false;
  for (const char of line) {
    if (escaped) {
      token += char;
      escaped = false;
      started = true;
      continue;
    }
    if (quote !== "'" && char === "\\") {
      escaped = true;
      continue;
    }
    if (quote) {
      if (char === quote) quote = null;
      else token += char;
      started = true;
      continue;
    }
    if (char === '"' || char === "'") {
      quote = char;
      started = true;
      continue;
    }
    if (/\s/.test(char)) {
      if (started) {
        result.push(token);
        token = "";
        started = false;
      }
      continue;
    }
    token += char;
    started = true;
  }
  if (escaped) token += "\\";
  if (quote) throw new Error("引号未闭合");
  if (started || token) result.push(token);
  return result;
}

function selectedScript() {
  return state.manifest?.scripts.find((script) => script.id === state.selectedId) || null;
}

function setRuntimeState(label, value, tone) {
  el.runtimeStatus.textContent = label;
  if (tone) el.runtimeDot.dataset.state = tone;
  el.terminalStatusText.textContent = value || label;
}

function setHint(text) {
  el.terminalHint.textContent = text;
}

function setCwd(path) {
  state.cwd = normalizePath(path);
  el.terminalCwd.textContent = state.cwd;
}

function setExit(code, elapsed = "") {
  el.terminalExit.textContent =
    code === null || code === undefined
      ? ""
      : `退出码 ${code}${elapsed ? ` · ${elapsed}` : ""}`;
}

function defaultHint() {
  return "Enter 运行 · Ctrl+C 中断";
}

function isMobile() {
  return window.matchMedia("(max-width: 900px)").matches;
}

function focusTerminal() {
  if (!isMobile()) state.terminal.focus();
}

function defaultCommand(script) {
  if (!script) return "";
  const args = script.hasDemo ? " --demo" : "";
  return `python ${quoteArg(script.file)}${args}`;
}

function exampleCommand(script, example) {
  const args = example.args ? ` ${example.args}` : "";
  return `python ${quoteArg(script.file)}${args}`;
}

function copyText(text) {
  if (navigator.clipboard && window.isSecureContext) {
    return navigator.clipboard.writeText(text);
  }
  return new Promise((resolve, reject) => {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    try {
      document.execCommand("copy") ? resolve() : reject(new Error("复制失败"));
    } catch (error) {
      reject(error);
    } finally {
      area.remove();
    }
  });
}

function formatDate(iso) {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

// ---------------------------------------------------------------------------
// Theme
// ---------------------------------------------------------------------------
function themeIcon(theme) {
  if (theme === "light") {
    return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z"></path></svg>';
  }
  return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"></circle><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"></path></svg>';
}

function currentTheme() {
  return document.documentElement.dataset.theme === "light" ? "light" : "dark";
}

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  el.themeToggle.innerHTML = themeIcon(theme);
  const label = theme === "light" ? "切换到深色主题" : "切换到浅色主题";
  el.themeToggle.setAttribute("aria-label", label);
  el.themeToggle.title = label;
}

function initTheme() {
  let theme = currentTheme();
  try {
    const stored = localStorage.getItem("workbench-theme");
    if (stored === "light" || stored === "dark") theme = stored;
  } catch (error) {
    /* keep inline head theme */
  }
  applyTheme(theme);
  themeMedia = window.matchMedia("(prefers-color-scheme: light)");
  themeMedia.addEventListener?.("change", () => {
    let stored = null;
    try {
      stored = localStorage.getItem("workbench-theme");
    } catch (error) {
      stored = null;
    }
    if (stored !== "light" && stored !== "dark") {
      applyTheme(themeMedia.matches ? "light" : "dark");
    }
  });
  el.themeToggle.addEventListener("click", () => {
    const next = currentTheme() === "light" ? "dark" : "light";
    applyTheme(next);
    try {
      localStorage.setItem("workbench-theme", next);
    } catch (error) {
      /* session only */
    }
  });
}

// ---------------------------------------------------------------------------
// Manifest, sidebar, script selection
// ---------------------------------------------------------------------------
async function loadManifest() {
  const response = await fetch("./manifest.json", { cache: "no-store" });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

function applySite(manifest) {
  const site = manifest.site || {};
  el.siteTitle.textContent = site.title || "SeveralNanoScripts";
  el.siteSubtitle.textContent = site.subtitle || "脚本计算台";
  document.title = `${site.title || "SeveralNanoScripts"} · ${site.subtitle || "脚本计算台"}`;
  el.aboutPyodide.textContent = site.pyodide?.version || "—";
  el.aboutCommit.textContent = site.commit || "—";
  el.aboutGenerated.textContent = site.generatedAt ? ` · ${formatDate(site.generatedAt)}` : "";
  el.aboutRepo.href = site.repo || "https://github.com/";
}

function matchesQuery(script, query) {
  if (!query) return true;
  const haystack = [
    script.title,
    script.file,
    script.summary,
    ...(script.tags || []),
    ...(script.thirdParty || []),
  ]
    .join(" ")
    .toLowerCase();
  return haystack.includes(query);
}

function renderScripts() {
  const scripts = state.manifest?.scripts || [];
  const query = state.search.trim().toLowerCase();
  const filtered = scripts.filter((script) => matchesQuery(script, query));

  el.scriptList.replaceChildren();
  for (const script of filtered) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "script-item";
    button.dataset.id = script.id;
    button.setAttribute("aria-current", script.id === state.selectedId ? "true" : "false");

    const top = document.createElement("div");
    top.className = "script-item-top";
    const title = document.createElement("span");
    title.className = "script-item-title";
    title.textContent = script.title;
    top.appendChild(title);
    if (script.version) {
      const version = document.createElement("span");
      version.className = "script-item-version";
      version.textContent = `v${script.version}`;
      top.appendChild(version);
    }

    const file = document.createElement("div");
    file.className = "script-item-file";
    file.textContent = script.file;

    const summary = document.createElement("div");
    summary.className = "script-item-summary";
    summary.textContent = script.summary || "";

    const badges = document.createElement("div");
    badges.className = "script-item-badges";
    const definitions = [];
    if (script.hasDemo) definitions.push(["演示", "accent"]);
    if (script.hasSelftest) definitions.push(["自检", ""]);
    if (script.interactive) definitions.push(["交互输入", ""]);
    if (script.thirdParty?.length) definitions.push([`依赖 ${script.thirdParty.join("、")}`, "amber"]);
    for (const [label, tone] of definitions) {
      const badge = document.createElement("span");
      badge.className = `badge ${tone}`.trim();
      badge.textContent = label;
      badges.appendChild(badge);
    }

    button.append(top, file);
    if (script.summary) button.appendChild(summary);
    if (badges.children.length) button.appendChild(badges);
    button.addEventListener("click", () => selectScript(script.id));
    el.scriptList.appendChild(button);
  }

  el.scriptCount.textContent = query
    ? `${filtered.length} / ${scripts.length} 个脚本`
    : `${scripts.length} 个脚本`;
  const noResults = filtered.length === 0;
  el.listEmpty.hidden = !noResults;
  if (noResults) {
    el.listEmptyText.textContent =
      scripts.length === 0 ? "仓库里还没有可运行的脚本" : "没有匹配的脚本";
    el.clearSearch.hidden = scripts.length === 0 || !query;
  }
}

function selectScript(id, { updateHash = true } = {}) {
  if (state.running || state.shellBusy || state.replActive) return;
  const script = state.manifest?.scripts.find((item) => item.id === id);
  if (!script) return;
  state.selectedId = id;

  for (const button of el.scriptList.querySelectorAll(".script-item")) {
    button.setAttribute("aria-current", button.dataset.id === id ? "true" : "false");
  }

  el.scriptPath.textContent = script.file;
  el.scriptTitle.textContent = script.title;
  el.scriptSummary.textContent = script.summary || "";
  document.title = `${script.name} · ${state.manifest.site.title}`;
  renderBadges(script);
  renderExamples(script);

  if (state.ready && state.terminal) {
    state.terminal.input.value = defaultCommand(script);
    state.terminal.resize();
    focusTerminal();
  }

  if (updateHash) {
    try {
      history.replaceState(null, "", `#${encodeURIComponent(script.id)}`);
    } catch (error) {
      /* file:// may reject */
    }
  }
}

function renderBadges(script) {
  el.scriptBadges.replaceChildren();
  const definitions = [];
  if (script.version) definitions.push([`v${script.version}`, ""]);
  if (script.hasDemo) definitions.push(["内置演示", "accent"]);
  if (script.hasSelftest) definitions.push(["自检", ""]);
  if (script.interactive) definitions.push(["交互输入", ""]);
  if (script.thirdParty?.length) {
    definitions.push([`自动加载 ${script.thirdParty.join("、")}`, "amber"]);
  }
  for (const [label, tone] of definitions) {
    const badge = document.createElement("span");
    badge.className = `badge ${tone}`.trim();
    badge.textContent = label;
    el.scriptBadges.appendChild(badge);
  }
}

function renderExamples(script) {
  el.examples.replaceChildren();
  const examples = script.examples || [];
  if (examples.length === 0) return;
  const label = document.createElement("span");
  label.className = "examples-label";
  label.textContent = "示例";
  el.examples.appendChild(label);
  for (const example of examples) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "example-chip";
    button.textContent = example.label || example.args;
    button.title = exampleCommand(script, example);
    button.addEventListener("click", () => {
      if (!state.ready) {
        toast("Pyodide 载入完成后可以运行");
        return;
      }
      if (state.running || state.replActive || state.shellBusy) {
        toast("终端正在运行，请稍候");
        return;
      }
      state.terminal.setMode("shell");
      state.terminal.input.value = exampleCommand(script, example);
      state.terminal.resize();
      focusTerminal();
    });
    el.examples.appendChild(button);
  }
}

// ---------------------------------------------------------------------------
// Terminal callbacks
// ---------------------------------------------------------------------------
function interrupt() {
  const active =
    state.running ||
    state.terminal.mode === "stdin" ||
    state.terminal.mode === "busy" ||
    state.terminal.mode === "repl-busy";
  if (state.runtime && active) {
    state.runtime.sendInterrupt();
    state.terminal.ensureNewline();
    state.terminal.writeLine("^C", "terminal-meta");
    setHint("正在中断…");
  } else {
    state.terminal.input.value = "";
    state.terminal.resize();
  }
}

function handleEof() {
  const mode = state.terminal.mode;
  if (mode === "stdin") {
    state.runtime.sendStdinEof();
    state.terminal.setMode(state.replActive ? "repl-busy" : "busy");
    setHint("运行中 · Ctrl+C 中断");
  } else if (mode === "repl" && state.terminal.input.value === "") {
    endRepl();
  }
}

function submitStdin(line, prompt) {
  state.terminal.stdinLine(prompt, line);
  try {
    state.runtime.sendStdinLine(line);
  } catch (error) {
    state.terminal.writeLine(`输入失败：${messageOf(error)}`, "terminal-stderr");
    return;
  }
  state.terminal.setMode(state.replActive ? "repl-busy" : "busy");
  setHint("运行中 · Ctrl+C 中断");
  setRuntimeState("运行中", state.replActive ? "REPL 运行中" : "运行中", "loading");
}

function startRepl() {
  if (!state.ready) {
    toast("Pyodide 载入完成后可以进入 REPL");
    return;
  }
  if (state.running) {
    toast("脚本正在运行");
    return;
  }
  state.replActive = true;
  setExit(null);
  state.terminal.input.value = "";
  state.terminal.resize();
  state.terminal.writeLine(
    `Python ${state.runtime.pythonVersion} · Pyodide ${state.manifest.site.pyodide.version}`,
    "terminal-meta",
  );
  state.terminal.setMode("repl");
  setRuntimeState("REPL", "REPL 就绪", "ready");
  setHint("Ctrl+D 退出 REPL · Ctrl+C 中断");
  state.terminal.focus();
}

function endRepl() {
  state.replActive = false;
  state.terminal.setMode("shell");
  setRuntimeState("就绪", "就绪", "ready");
  setHint(defaultHint());
  state.runtime?.replReset?.().catch(() => {});
  state.terminal.focus();
}

async function submitRepl(line) {
  if (!state.replActive || !state.ready) return;
  const prompt = state.terminal.promptText;
  state.terminal.commandLine(line, prompt);
  state.terminal.pushHistory(line);
  state.terminal.setMode("repl-busy");
  setRuntimeState("REPL", "REPL 运行中", "loading");
  setHint("Ctrl+C 中断");
  try {
    const result = await state.runtime.replPush(line);
    if (result === "incomplete") {
      state.terminal.setMode("repl", "...");
      setHint("输入空行结束多行语句 · Ctrl+C 中断");
    } else if (result === "exit") {
      endRepl();
    } else if (result.startsWith("error:")) {
      state.terminal.ensureNewline();
      state.terminal.writeLine(result.slice(6), "terminal-stderr");
      state.terminal.setMode("repl");
      setHint("Ctrl+D 退出 REPL · Ctrl+C 中断");
    } else {
      state.terminal.setMode("repl");
      setHint("Ctrl+D 退出 REPL · Ctrl+C 中断");
    }
    setRuntimeState("REPL", "REPL 就绪", "ready");
  } catch (error) {
    state.terminal.ensureNewline();
    state.terminal.writeLine(`REPL 失败：${messageOf(error)}`, "terminal-stderr");
    state.terminal.setMode("repl");
    setRuntimeState("REPL", "REPL 就绪", "ready");
  } finally {
    state.terminal.focus();
  }
}

async function handleSubmit(payload) {
  if (payload.mode === "stdin") {
    submitStdin(payload.line, payload.prompt);
    return;
  }
  if (payload.mode === "repl") {
    submitRepl(payload.line);
    return;
  }
  if (payload.mode === "shell") {
    runShell(payload.line);
  }
}

// ---------------------------------------------------------------------------
// Shell
// ---------------------------------------------------------------------------
async function runShell(line) {
  const command = line.trim();
  if (!command) return;
  state.terminal.commandLine(command, "$");
  state.terminal.pushHistory(command);

  let parts;
  try {
    parts = tokenize(command);
  } catch (error) {
    state.terminal.writeLine(`命令错误：${messageOf(error)}`, "terminal-stderr");
    return;
  }
  if (parts.length === 0) return;
  const name = parts[0].toLowerCase();
  const args = parts.slice(1);

  if (name === "help" || name === "?") {
    printHelp();
    return;
  }
  if (name === "clear" || name === "cls") {
    state.terminal.clear();
    return;
  }
  if (name === "python" || name === "python3" || name === "py") {
    await pythonCommand(args);
    return;
  }

  if (state.shellBusy || state.running) return;
  state.shellBusy = true;
  state.terminal.setMode("busy");
  setHint("处理中");
  try {
    if (name === "pwd") {
      state.terminal.writeLine(state.cwd);
    } else if (name === "cd") {
      await cmdCd(args);
    } else if (name === "ls" || name === "dir") {
      await cmdLs(args);
    } else if (name === "cat" || name === "type") {
      await cmdCat(args);
    } else if (name === "mkdir") {
      await cmdMkdir(args);
    } else if (name === "rm" || name === "del") {
      await cmdRm(args);
    } else if (name === "mv") {
      await cmdMv(args);
    } else if (name === "cp") {
      await cmdCp(args);
    } else if (name === "touch") {
      await cmdTouch(args);
    } else if (name === "echo") {
      await cmdEcho(args);
    } else if (name === "scripts") {
      printScripts();
    } else if (name === "mount") {
      state.fs.open("/mnt");
      await state.fs.mountLocalDirectory();
    } else if (name === "unmount") {
      await cmdUnmount(args);
    } else if (name === "sync") {
      await cmdSync(args);
    } else if (name === "mounts") {
      printMounts();
    } else {
      state.terminal.writeLine(`命令不存在：${parts[0]}`, "terminal-stderr");
      state.terminal.writeLine("输入 help 查看可用命令。", "terminal-meta");
    }
  } catch (error) {
    state.terminal.writeLine(`命令失败：${messageOf(error)}`, "terminal-stderr");
  } finally {
    state.shellBusy = false;
    if (!state.running && !state.replActive) {
      state.terminal.setMode("shell");
      setHint(defaultHint());
      setRuntimeState("就绪", "就绪", "ready");
    }
  }
}

function printHelp() {
  const lines = [
    "python <脚本> [参数]   运行脚本",
    "python                 进入 Python REPL",
    "ls [目录]  cd [目录]  pwd",
    "cat <文件>  mkdir <目录>",
    "rm [-r] <路径>  mv <源> <目标>  cp <源> <目标>",
    "touch <文件>  echo <文本> [> 文件]",
    "scripts                列出脚本",
    "mount  mounts  unmount <名称>  sync <名称>",
    "clear                  清空终端",
  ];
  for (const line of lines) state.terminal.writeLine(line);
}

function printScripts() {
  for (const script of state.manifest.scripts) {
    state.terminal.writeLine(
      `${script.file.padEnd(28)} python ${quoteArg(script.file)}`,
    );
  }
}

function printMounts() {
  if (state.fs.mounts.size === 0) {
    state.terminal.writeLine("没有本地挂载。", "terminal-meta");
    return;
  }
  for (const mount of state.fs.mounts.values()) {
    state.terminal.writeLine(
      `${mount.name.padEnd(20)} ${mount.path}  ${mount.handle ? "可写" : "导入副本"}`,
    );
  }
}

async function cmdCd(args) {
  const target = resolvePath(args[0] || "~");
  const info = await state.runtime.stat(target);
  if (info.type !== "dir") throw new Error("不是目录");
  setCwd(target);
}

async function cmdLs(args) {
  const target = resolvePath(args[0] || ".");
  const result = await state.runtime.list(target);
  if (result.entries.length === 0) return;
  for (const entry of result.entries) {
    const name = entry.type === "dir" ? `${entry.name}/` : entry.name;
    const size = entry.type === "dir" ? "" : formatBytes(entry.size);
    state.terminal.writeLine(
      `${entry.type === "dir" ? "DIR " : "FILE"}  ${name.padEnd(32)} ${size}`,
    );
  }
}

async function cmdCat(args) {
  if (!args[0]) throw new Error("需要文件名");
  const path = resolvePath(args[0]);
  const info = await state.runtime.stat(path);
  if (info.type === "dir") throw new Error("这是目录");
  if (info.size > 500000) throw new Error("文件超过 500 KB");
  const text = await state.runtime.readText(path);
  state.terminal.write("stdout", text);
  state.terminal.ensureNewline();
}

async function cmdMkdir(args) {
  if (!args[0]) throw new Error("需要目录名");
  for (const name of args) {
    await state.runtime.mkdir(resolvePath(name));
  }
}

async function cmdRm(args) {
  const recursive = args.some((item) => item === "-r" || item === "-rf" || item === "-fr");
  const targets = args.filter((item) => !item.startsWith("-"));
  if (targets.length === 0) throw new Error("需要路径");
  for (const target of targets) {
    await state.runtime.remove(resolvePath(target), recursive);
  }
}

async function cmdMv(args) {
  if (args.length < 2) throw new Error("需要源和目标");
  await state.runtime.rename(resolvePath(args[0]), resolvePath(args[1]));
}

async function cmdCp(args) {
  if (args.length < 2) throw new Error("需要源和目标");
  await state.runtime.copy(resolvePath(args[0]), resolvePath(args[1]));
}

async function cmdTouch(args) {
  if (!args[0]) throw new Error("需要文件名");
  for (const name of args) {
    const path = resolvePath(name);
    if (!(await state.runtime.exists(path))) {
      await state.runtime.writeText(path, "");
    }
  }
}

async function cmdEcho(args) {
  const redirectIndex = args.findIndex((item) => item === ">" || item === ">>");
  if (redirectIndex >= 0) {
    const append = args[redirectIndex] === ">>";
    const target = args[redirectIndex + 1];
    if (!target) throw new Error("缺少重定向目标");
    const text = `${args.slice(0, redirectIndex).join(" ")}\n`;
    const path = resolvePath(target);
    if (append && (await state.runtime.exists(path))) {
      const previous = await state.runtime.readText(path);
      await state.runtime.writeText(path, previous + text);
    } else {
      await state.runtime.writeText(path, text);
    }
    return;
  }
  state.terminal.writeLine(args.join(" "));
}

async function cmdUnmount(args) {
  const name = args[0];
  if (!name) throw new Error("需要挂载名称");
  await state.fs.unmount(name);
}

async function cmdSync(args) {
  const name = args[0] || state.fs.currentMount()?.name;
  if (!name) throw new Error("需要挂载名称");
  await state.fs.syncMount(name);
}

async function resolveScript(name) {
  if (!name) return null;
  const direct = state.manifest.scripts.find(
    (script) =>
      script.name === name ||
      script.file === name ||
      script.id === name ||
      script.name === `${name}.py`,
  );
  if (!name.includes("/") && direct) {
    return {
      path: `/scripts/${direct.file}`,
      displayName: name,
      script: direct,
    };
  }

  const candidates = [resolvePath(name)];
  if (!name.endsWith(".py")) candidates.push(resolvePath(`${name}.py`));
  for (const candidate of candidates) {
    try {
      const info = await state.runtime.stat(candidate);
      if (info.type === "file") {
        const script = state.manifest.scripts.find(
          (item) => `/scripts/${item.file}` === candidate,
        );
        return { path: candidate, displayName: name, script };
      }
    } catch (error) {
      /* try next */
    }
  }
  if (direct) {
    return {
      path: `/scripts/${direct.file}`,
      displayName: name,
      script: direct,
    };
  }
  return null;
}

async function pythonCommand(args) {
  if (args.length === 0) {
    startRepl();
    return;
  }
  if (["-h", "--help"].includes(args[0])) {
    state.terminal.writeLine("python <脚本> [参数]");
    state.terminal.writeLine("python                  进入 Python REPL");
    return;
  }
  if (["-V", "--version"].includes(args[0])) {
    state.terminal.writeLine(`Python ${state.runtime.pythonVersion}`);
    return;
  }
  if (!state.ready) {
    toast("Pyodide 载入完成后可以运行脚本");
    return;
  }
  const resolved = await resolveScript(args[0]);
  if (!resolved) {
    state.terminal.writeLine(`找不到脚本：${args[0]}`, "terminal-stderr");
    return;
  }
  await runScript(resolved, args.slice(1));
}

async function runScript(resolved, args) {
  if (state.running) return;
  state.running = true;
  setExit(null);
  state.terminal.setMode("busy");
  setRuntimeState("运行中", "运行中", "loading");
  setHint("Ctrl+C 中断");
  const started = performance.now();
  try {
    const code = await state.runtime.runScript({
      path: resolved.path,
      args,
      cwd: state.cwd,
      displayName: resolved.displayName,
      thirdParty: resolved.script?.thirdParty || [],
    });
    const elapsed = formatDuration(performance.now() - started);
    state.terminal.ensureNewline();
    state.terminal.writeLine(`[退出码 ${code} · ${elapsed}]`, "terminal-meta");
    setExit(code, elapsed);
  } catch (error) {
    state.terminal.ensureNewline();
    state.terminal.writeLine(`运行失败：${messageOf(error)}`, "terminal-stderr");
    setExit(1);
  } finally {
    state.running = false;
    state.terminal.setMode("shell");
    setHint(defaultHint());
    setRuntimeState("就绪", "就绪", "ready");
    focusTerminal();
  }
}

// ---------------------------------------------------------------------------
// Boot and runtime
// ---------------------------------------------------------------------------
async function fetchScriptSources(scripts) {
  return Promise.all(
    scripts.map(async (script) => {
      const url = new URL(script.source, document.baseURI);
      url.searchParams.set("v", script.sha256.slice(0, 12));
      const response = await fetch(url, { cache: "force-cache" });
      if (!response.ok) throw new Error(`${script.file}：HTTP ${response.status}`);
      return { file: script.file, source: await response.text() };
    }),
  );
}

function applyRuntimeCallbacks() {
  state.runtime = new WorkbenchRuntime({
    manifest: state.manifest,
    onOutput: (stream, text) => state.terminal.write(stream, text),
    onStdinRequest: (prompt) => {
      state.terminal.setMode("stdin", prompt);
      setRuntimeState("等待输入", "等待输入", "loading");
      setHint("Ctrl+D 结束输入 · Ctrl+C 中断");
      state.terminal.focus();
    },
    onStdinUnavailable: () => {
      state.terminal.writeLine(
        "当前浏览器不支持交互输入。使用 Chrome 或 Edge 通过 HTTPS 打开可获得完整终端。",
        "terminal-stderr",
      );
      if (state.running || state.replActive) {
        state.terminal.setMode(state.replActive ? "repl-busy" : "busy");
      }
    },
    onFatal: (error) => {
      state.ready = false;
      state.terminal.ensureNewline();
      state.terminal.writeLine(`运行环境失败：${messageOf(error)}`, "terminal-stderr");
      state.terminal.setMode("busy");
      setRuntimeState("载入失败", "载入失败", "error");
      el.retryButton.hidden = false;
    },
  });
}

async function startRuntime() {
  state.terminal.setMode("busy");
  state.terminal.writeLine("正在载入 Pyodide…", "terminal-meta");
  setRuntimeState("载入 Pyodide", "载入 Pyodide", "loading");
  setHint("正在载入 Pyodide");
  try {
    const sources = await fetchScriptSources(state.manifest.scripts);
    applyRuntimeCallbacks();
    await state.runtime.start({
      indexURL: state.manifest.site.pyodide.indexURL,
      scripts: sources,
    });
    state.ready = true;
    el.aboutPython.textContent = state.runtime.pythonVersion || "—";
    el.retryButton.hidden = true;
    state.terminal.setMode("shell");
    writeWelcome();
    if (!state.runtime.interactive) {
      state.terminal.writeLine(
        "当前浏览器不支持交互输入。使用 Chrome 或 Edge 通过 HTTPS 打开可获得完整终端。",
        "terminal-stderr",
      );
    }
    const script = selectedScript();
    if (script) {
      state.terminal.input.value = defaultCommand(script);
      state.terminal.resize();
    }
    focusTerminal();
    setRuntimeState("就绪", "就绪", "ready");
    setHint(defaultHint());
    window.__workbench = {
      state,
      get ready() {
        return state.ready;
      },
      get runtime() {
        return state.runtime;
      },
      get terminal() {
        return state.terminal;
      },
      get fs() {
        return state.fs;
      },
      selectScript,
      runShell,
      startRepl,
    };
  } catch (error) {
    state.ready = false;
    console.error(error);
    state.terminal.ensureNewline();
    state.terminal.writeLine(`Pyodide 载入失败：${messageOf(error)}`, "terminal-stderr");
    state.terminal.setMode("busy");
    setRuntimeState("载入失败", "载入失败", "error");
    setHint("检查网络后重试");
    el.retryButton.hidden = false;
  }
}

function writeWelcome() {
  state.terminal.writeLine("SeveralNanoScripts 计算台", "terminal-meta");
  state.terminal.writeLine(
    `Pyodide ${state.manifest.site.pyodide.version} · Python ${state.runtime.pythonVersion}`,
    "terminal-meta",
  );
  state.terminal.writeLine("输入 help 查看命令。", "terminal-meta");
}

function openHelp() {
  const script = selectedScript();
  if (!script) return;
  state.lastFocus = document.activeElement;
  el.helpKicker.textContent = script.file;
  el.helpTitle.textContent = `${script.title} · 帮助`;
  el.helpBody.textContent = script.help || script.doc || "这个脚本没有提供 --help。";
  el.helpDialog.showModal();
}

function openAbout() {
  state.lastFocus = document.activeElement;
  el.aboutDialog.showModal();
}

function closeDialog(dialog) {
  dialog.close();
  if (state.lastFocus instanceof HTMLElement) state.lastFocus.focus();
}

function bindEvents() {
  el.searchInput.addEventListener("input", () => {
    state.search = el.searchInput.value;
    renderScripts();
  });
  el.searchInput.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      el.searchInput.value = "";
      state.search = "";
      renderScripts();
    }
  });
  el.clearSearch.addEventListener("click", () => {
    el.searchInput.value = "";
    state.search = "";
    renderScripts();
    el.searchInput.focus();
  });

  el.helpButton.addEventListener("click", openHelp);
  el.filesButton.addEventListener("click", () => {
    if (!state.ready) {
      toast("Pyodide 载入完成后可以打开文件系统");
      return;
    }
    if (
      state.running ||
      state.shellBusy ||
      state.terminal.mode === "repl-busy" ||
      state.terminal.mode === "stdin"
    ) {
      toast("终端正在运行，请稍候");
      return;
    }
    state.fs.open();
  });
  el.replButton.addEventListener("click", () => {
    if (state.replActive) {
      state.terminal.focus();
      return;
    }
    if (state.running || state.shellBusy) {
      toast("终端正在运行，请稍候");
      return;
    }
    startRepl();
  });
  el.clearButton.addEventListener("click", () => state.terminal.clear());
  el.retryButton.addEventListener("click", () => window.location.reload());
  el.aboutButton.addEventListener("click", openAbout);

  el.helpCopy.addEventListener("click", async () => {
    try {
      await copyText(el.helpBody.textContent || "");
      el.helpCopy.textContent = "已复制";
      window.setTimeout(() => {
        el.helpCopy.textContent = "复制帮助";
      }, 1800);
    } catch (error) {
      toast(`复制失败：${messageOf(error)}`);
    }
  });

  for (const dialog of [el.helpDialog, el.aboutDialog]) {
    for (const button of dialog.querySelectorAll("[data-close-dialog]")) {
      button.addEventListener("click", () => closeDialog(dialog));
    }
    dialog.addEventListener("click", (event) => {
      if (event.target === dialog) closeDialog(dialog);
    });
  }

  document.addEventListener("keydown", (event) => {
    if (event.defaultPrevented || event.isComposing) return;
    const tag = document.activeElement?.tagName;
    const typing =
      tag === "INPUT" || tag === "TEXTAREA" || document.activeElement?.isContentEditable;
    if (event.key === "/" && !typing && !document.querySelector("dialog[open]")) {
      event.preventDefault();
      el.searchInput.focus();
    }
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "c") {
      if (state.running || state.replActive || state.terminal?.mode.endsWith("busy")) {
        event.preventDefault();
        interrupt();
      }
    }
    if (event.ctrlKey && event.key.toLowerCase() === "d") {
      if (state.terminal?.mode === "stdin") {
        event.preventDefault();
        handleEof();
      } else if (
        state.replActive &&
        state.terminal?.mode === "repl" &&
        state.terminal.input.value === ""
      ) {
        event.preventDefault();
        endRepl();
      }
    }
  });

  window.addEventListener("hashchange", () => {
    const id = decodeURIComponent(window.location.hash.slice(1));
    if (id && id !== state.selectedId) selectScript(id, { updateHash: false });
  });
}

// ---------------------------------------------------------------------------
// Boot
// ---------------------------------------------------------------------------
async function boot() {
  initTheme();
  bindEvents();
  state.terminal = new Terminal({
    output: el.terminalOutput,
    input: el.terminalInput,
    prompt: el.terminalPrompt,
    sendButton: el.terminalSend,
    hint: el.terminalHint,
    onSubmit: handleSubmit,
    onInterrupt: interrupt,
    onEof: handleEof,
    onClear: () => {
      if (state.terminal.mode === "stdin") {
        setHint("Ctrl+D 结束输入 · Ctrl+C 中断");
      } else if (state.replActive) {
        setHint("Ctrl+D 退出 REPL · Ctrl+C 中断");
      } else if (state.running) {
        setHint("运行中 · Ctrl+C 中断");
      } else {
        setHint(defaultHint());
      }
    },
  });
  state.terminal.setMode("busy");
  state.terminal.setHint("正在载入");

  state.fs = new FilesystemManager({
    getRuntime: () => state.runtime,
    isReady: () => state.ready,
    onBusy: (busy) => {
      if (busy) setHint("文件系统处理中");
      else if (!state.running && !state.replActive) setHint(defaultHint());
    },
    toast,
  });

  try {
    state.manifest = await loadManifest();
  } catch (error) {
    console.error(error);
    state.terminal.ensureNewline();
    state.terminal.writeLine(`无法读取 manifest.json：${messageOf(error)}`, "terminal-stderr");
    state.terminal.setMode("busy");
    setRuntimeState("载入失败", "载入失败", "error");
    el.retryButton.hidden = false;
    el.scriptCount.textContent = "0 个脚本";
    return;
  }

  applySite(state.manifest);
  const scripts = state.manifest.scripts || [];
  if (scripts.length === 0) {
    renderScripts();
    state.terminal.writeLine("仓库里还没有可运行的脚本。", "terminal-stderr");
    state.terminal.setMode("busy");
    setRuntimeState("没有脚本", "没有脚本", "error");
    return;
  }

  renderScripts();
  const hashed = decodeURIComponent(window.location.hash.slice(1));
  const initial = scripts.find((script) => script.id === hashed) || scripts[0];
  selectScript(initial.id, { updateHash: false });

  if (window.__coiReady) {
    try {
      await window.__coiReady;
    } catch (error) {
      /* start without SharedArrayBuffer */
    }
  }
  await startRuntime();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", boot);
} else {
  boot();
}
