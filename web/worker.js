/**
 * Pyodide worker for the mocked terminal.
 *
 * Terminal input is blocking: Python's input() calls workbenchPrompt, which
 * waits on a SharedArrayBuffer written by the page. Output and filesystem RPCs
 * travel over postMessage.
 */

let pyodide = null;
let control = null;
let data = null;
let interrupt = null;
let replProxy = null;
const encoder = new TextEncoder();
const decoder = new TextDecoder();

const STATE_IDLE = 0;
const STATE_WAITING = 1;
const STATE_LINE = 2;
const STATE_EOF = 3;
const STATE_INTERRUPT = 4;

function messageOf(error) {
  if (!error) return "未知错误";
  if (typeof error === "string") return error;
  return error.message || String(error);
}

function normalizePath(path) {
  const value = String(path || "/");
  const parts = [];
  for (const part of value.split("/")) {
    if (!part || part === ".") continue;
    if (part === "..") {
      parts.pop();
      continue;
    }
    parts.push(part);
  }
  return `/${parts.join("/")}`;
}

function joinPath(base, name) {
  return normalizePath(`${base}/${name}`);
}

function assertWritable(path) {
  const normalized = normalizePath(path);
  if (normalized === "/scripts" || normalized.startsWith("/scripts/")) {
    throw new Error("/scripts 是只读的");
  }
}

function assertNotRoot(path, action) {
  const normalized = normalizePath(path);
  if (["/", "/scripts", "/work", "/mnt"].includes(normalized)) {
    throw new Error(`不能${action}系统目录`);
  }
}

function statEntry(path) {
  const normalized = normalizePath(path);
  const stat = pyodide.FS.stat(normalized);
  const isDir = pyodide.FS.isDir(stat.mode);
  return {
    name: normalized.split("/").filter(Boolean).pop() || "/",
    path: normalized,
    type: isDir ? "dir" : "file",
    size: isDir ? 0 : stat.size,
    mtime: stat.mtime ? new Date(stat.mtime).getTime() : 0,
  };
}

function listPath(path) {
  const normalized = normalizePath(path);
  const stat = pyodide.FS.stat(normalized);
  if (!pyodide.FS.isDir(stat.mode)) throw new Error("不是目录");
  const entries = pyodide.FS.readdir(normalized)
    .filter((name) => name !== "." && name !== "..")
    .map((name) => statEntry(joinPath(normalized, name)))
    .sort((left, right) => {
      if (left.type !== right.type) return left.type === "dir" ? -1 : 1;
      return left.name.localeCompare(right.name, "zh-CN");
    });
  return { path: normalized, entries };
}

function readText(path) {
  const normalized = normalizePath(path);
  return decoder.decode(pyodide.FS.readFile(normalized));
}

function readBinary(path) {
  const normalized = normalizePath(path);
  return pyodide.FS.readFile(normalized).slice();
}

function writeFile(path, value) {
  const normalized = normalizePath(path);
  assertWritable(normalized);
  const parent = normalized.slice(0, normalized.lastIndexOf("/")) || "/";
  pyodide.FS.mkdirTree(parent);
  const bytes =
    value instanceof Uint8Array
      ? value
      : value instanceof ArrayBuffer
        ? new Uint8Array(value)
        : new Uint8Array(value);
  pyodide.FS.writeFile(normalized, bytes);
  return statEntry(normalized);
}

function writeText(path, text) {
  return writeFile(path, encoder.encode(String(text)));
}

function makeDir(path) {
  const normalized = normalizePath(path);
  assertWritable(normalized);
  pyodide.FS.mkdirTree(normalized);
  return statEntry(normalized);
}

function removeRecursive(path) {
  const normalized = normalizePath(path);
  const stat = pyodide.FS.stat(normalized);
  if (pyodide.FS.isDir(stat.mode)) {
    for (const name of pyodide.FS.readdir(normalized)) {
      if (name === "." || name === "..") continue;
      removeRecursive(joinPath(normalized, name));
    }
    pyodide.FS.rmdir(normalized);
  } else {
    pyodide.FS.unlink(normalized);
  }
}

function removePath(path, recursive) {
  const normalized = normalizePath(path);
  assertWritable(normalized);
  assertNotRoot(normalized, "删除");
  const stat = pyodide.FS.stat(normalized);
  if (!pyodide.FS.isDir(stat.mode)) {
    pyodide.FS.unlink(normalized);
    return true;
  }
  const children = pyodide.FS.readdir(normalized).filter((name) => name !== "." && name !== "..");
  if (children.length > 0 && !recursive) {
    throw new Error("目录不为空");
  }
  if (recursive) removeRecursive(normalized);
  else pyodide.FS.rmdir(normalized);
  return true;
}

function renamePath(from, to) {
  const source = normalizePath(from);
  const target = normalizePath(to);
  assertWritable(source);
  assertWritable(target);
  assertNotRoot(source, "移动");
  assertNotRoot(target, "覆盖");
  pyodide.FS.mkdirTree(target.slice(0, target.lastIndexOf("/")) || "/");
  pyodide.FS.rename(source, target);
  return statEntry(target);
}

function copyRecursive(from, to) {
  const source = normalizePath(from);
  const target = normalizePath(to);
  const stat = pyodide.FS.stat(source);
  if (pyodide.FS.isDir(stat.mode)) {
    pyodide.FS.mkdirTree(target);
    for (const name of pyodide.FS.readdir(source)) {
      if (name === "." || name === "..") continue;
      copyRecursive(joinPath(source, name), joinPath(target, name));
    }
  } else {
    writeFile(target, pyodide.FS.readFile(source));
  }
}

function blockingReadLine(message) {
  if (!control || !data) {
    self.postMessage({ type: "stdin-unavailable" });
    throw new Error("EOF");
  }
  const prompt = message == null ? "" : String(message);
  Atomics.store(control, 1, 0);
  Atomics.store(control, 0, STATE_WAITING);
  self.postMessage({ type: "stdin-request", prompt });
  while (Atomics.load(control, 0) === STATE_WAITING) {
    Atomics.wait(control, 0, STATE_WAITING);
  }
  const state = Atomics.load(control, 0);
  if (state === STATE_LINE) {
    const length = Atomics.load(control, 1);
    const bytes = data.slice(0, length);
    Atomics.store(control, 0, STATE_IDLE);
    return decoder.decode(bytes);
  }
  if (state === STATE_EOF) {
    Atomics.store(control, 0, STATE_IDLE);
    throw new Error("EOF");
  }
  Atomics.store(control, 0, STATE_IDLE);
  throw new Error("KeyboardInterrupt");
}

async function init(message) {
  try {
    if (message.controlSab) control = new Int32Array(message.controlSab);
    if (message.dataSab) data = new Uint8Array(message.dataSab);
    if (message.interruptSab) interrupt = new Uint8Array(message.interruptSab);

    const module = await import(`${message.indexURL}pyodide.mjs`);
    pyodide = await module.loadPyodide({ indexURL: message.indexURL });
    if (interrupt) pyodide.setInterruptBuffer(interrupt);

    for (const directory of ["/scripts", "/work", "/mnt"]) {
      pyodide.FS.mkdirTree(directory);
    }

    for (const script of message.scripts || []) {
      const target = `/scripts/${script.file}`;
      const slash = target.lastIndexOf("/");
      if (slash > 0) pyodide.FS.mkdirTree(target.slice(0, slash));
      pyodide.FS.writeFile(target, script.source, { encoding: "utf8" });
      try {
        pyodide.FS.chmod(target, 0o444);
      } catch (error) {
        /* MEMFS permissions are advisory in some builds. */
      }
    }
    try {
      pyodide.FS.chmod("/scripts", 0o555);
    } catch (error) {
      /* MEMFS permissions are advisory in some builds. */
    }

    globalThis.workbenchEmit = (stream, text) => {
      self.postMessage({ type: "output", stream: String(stream), text: String(text) });
    };
    globalThis.workbenchPrompt = (prompt) => blockingReadLine(prompt);

    const bootstrapURL = new URL("./bootstrap.py", self.location.href);
    const response = await fetch(bootstrapURL, { cache: "no-cache" });
    if (!response.ok) throw new Error(`无法读取 bootstrap.py（HTTP ${response.status}）`);
    await pyodide.runPythonAsync(await response.text());

    const pythonVersion = String(
      pyodide.runPython("import sys; sys.version.split()[0]"),
    );
    self.postMessage({
      type: "ready",
      pythonVersion,
      interactive: Boolean(control && data),
    });
  } catch (error) {
    self.postMessage({ type: "fatal", error: messageOf(error) });
  }
}

async function handleRun(params) {
  const source = readText(params.path);
  if (params.thirdParty && params.thirdParty.length > 0) {
    await pyodide.loadPackagesFromImports(source);
  }
  const fn = pyodide.globals.get("run_script");
  const pyArgs = pyodide.toPy(params.args || []);
  try {
    const result = fn(
      params.path,
      pyArgs,
      params.cwd || "/work",
      params.displayName || "",
    );
    return Number(result);
  } finally {
    pyArgs.destroy();
    fn.destroy();
  }
}

async function handleRepl(params) {
  if (!replProxy) replProxy = pyodide.globals.get("repl_push");
  const status = await replProxy(String(params.line || ""));
  return String(status);
}

const methods = {
  "fs.list": (params) => listPath(params.path),
  "fs.stat": (params) => statEntry(params.path),
  "fs.readText": (params) => readText(params.path),
  "fs.readBinary": (params) => readBinary(params.path),
  "fs.writeFile": (params) => writeFile(params.path, params.data),
  "fs.writeText": (params) => writeText(params.path, params.text),
  "fs.mkdir": (params) => makeDir(params.path),
  "fs.remove": (params) => removePath(params.path, Boolean(params.recursive)),
  "fs.rename": (params) => renamePath(params.from, params.to),
  "fs.copy": (params) => {
    assertWritable(params.to);
    assertNotRoot(params.to, "覆盖");
    copyRecursive(params.from, params.to);
    return true;
  },
  "fs.exists": (params) => pyodide.FS.analyzePath(normalizePath(params.path)).exists,
  run: handleRun,
  repl: handleRepl,
  "repl.reset": () => pyodide.runPython("repl_reset()"),
};

async function handleRpc(message) {
  const { id, method, params } = message;
  try {
    const handler = methods[method];
    if (!handler) throw new Error(`未知方法：${method}`);
    const result = await handler(params || {});
    self.postMessage({ type: "rpc-result", id, result });
  } catch (error) {
    self.postMessage({ type: "rpc-error", id, error: messageOf(error) });
  }
}

self.onmessage = async (event) => {
  const message = event.data;
  if (!message || typeof message !== "object") return;
  if (message.type === "init") {
    await init(message);
    return;
  }
  if (message.type === "rpc") {
    await handleRpc(message);
  }
};
