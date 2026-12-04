/**
 * Main-thread client for the Pyodide terminal worker.
 */

const DATA_CAPACITY = 1024 * 1024;
const STATE_LINE = 2;
const STATE_EOF = 3;
const STATE_INTERRUPT = 4;

function messageOf(error) {
  if (!error) return "未知错误";
  if (typeof error === "string") return error;
  return error.message || String(error);
}

export class WorkbenchRuntime {
  constructor({ manifest, onOutput, onStdinRequest, onStdinUnavailable, onFatal }) {
    this.manifest = manifest;
    this.worker = null;
    this.control = null;
    this.data = null;
    this.interrupt = null;
    this.pending = new Map();
    this.nextId = 1;
    this.waitingForInput = false;
    this.interactive = false;
    this.pythonVersion = "";
    this.onOutput = onOutput || (() => {});
    this.onStdinRequest = onStdinRequest || (() => {});
    this.onStdinUnavailable = onStdinUnavailable || (() => {});
    this.onFatal = onFatal || (() => {});
    this.readyPromise = null;
    this.readyResolve = null;
    this.readyReject = null;
  }

  async start({ indexURL, scripts }) {
    const workerURL = new URL("./worker.js", import.meta.url);
    workerURL.searchParams.set(
      "v",
      this.manifest.site.generatedAt || this.manifest.site.commit || "dev",
    );
    this.worker = new Worker(workerURL, {
      type: "module",
      name: "several-nano-scripts",
    });
    this.worker.onmessage = (event) => this.handleMessage(event.data);
    this.worker.onerror = (event) => {
      const error = event.message || "Worker 载入失败";
      this.failReady(error);
      this.rejectAll(new Error(error));
      this.onFatal(error);
    };

    this.readyPromise = new Promise((resolve, reject) => {
      this.readyResolve = resolve;
      this.readyReject = reject;
    });

    let controlSab = null;
    let dataSab = null;
    let interruptSab = null;
    try {
      if (typeof SharedArrayBuffer !== "undefined" && globalThis.crossOriginIsolated) {
        controlSab = new SharedArrayBuffer(16);
        dataSab = new SharedArrayBuffer(DATA_CAPACITY);
        interruptSab = new SharedArrayBuffer(1);
        this.control = new Int32Array(controlSab);
        this.data = new Uint8Array(dataSab);
        this.interrupt = new Uint8Array(interruptSab);
        this.interactive = true;
      }
    } catch (error) {
      this.interactive = false;
    }

    this.post({
      type: "init",
      indexURL,
      scripts,
      controlSab,
      dataSab,
      interruptSab,
    });

    const timeout = new Promise((_, reject) => {
      window.setTimeout(() => reject(new Error("Pyodide 载入超时")), 180000);
    });
    await Promise.race([this.readyPromise, timeout]);
    return this;
  }

  handleMessage(message) {
    if (!message || typeof message !== "object") return;
    switch (message.type) {
      case "ready":
        this.interactive = Boolean(message.interactive);
        this.pythonVersion = String(message.pythonVersion || "");
        this.readyResolve?.(this);
        break;
      case "fatal":
        this.failReady(message.error);
        this.rejectAll(new Error(messageOf(message.error)));
        this.onFatal(message.error);
        break;
      case "output":
        this.onOutput(String(message.stream || "stdout"), String(message.text || ""));
        break;
      case "stdin-request":
        this.waitingForInput = true;
        this.onStdinRequest(String(message.prompt || ""));
        break;
      case "stdin-unavailable":
        this.interactive = false;
        this.waitingForInput = false;
        this.onStdinUnavailable();
        break;
      case "rpc-result": {
        const pending = this.pending.get(message.id);
        if (!pending) break;
        this.pending.delete(message.id);
        pending.resolve(message.result);
        break;
      }
      case "rpc-error": {
        const pending = this.pending.get(message.id);
        if (!pending) break;
        this.pending.delete(message.id);
        pending.reject(new Error(message.error || "Worker 调用失败"));
        break;
      }
      default:
        break;
    }
  }

  failReady(error) {
    this.readyReject?.(new Error(messageOf(error)));
  }

  rejectAll(error) {
    for (const pending of this.pending.values()) {
      pending.reject(error);
    }
    this.pending.clear();
  }

  post(message) {
    if (!this.worker) throw new Error("Worker 尚未创建");
    this.worker.postMessage(message);
  }

  call(method, params = {}) {
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      try {
        this.post({ type: "rpc", id, method, params });
      } catch (error) {
        this.pending.delete(id);
        reject(error);
      }
    });
  }

  sendStdinLine(line) {
    if (!this.interactive || !this.control || !this.data) {
      throw new Error("当前浏览器不支持交互输入");
    }
    const bytes = new TextEncoder().encode(String(line));
    if (bytes.length > DATA_CAPACITY) {
      throw new Error("输入过长");
    }
    this.data.set(bytes, 0);
    Atomics.store(this.control, 1, bytes.length);
    Atomics.store(this.control, 0, STATE_LINE);
    Atomics.notify(this.control, 0);
    this.waitingForInput = false;
  }

  sendStdinEof() {
    if (!this.control) return;
    Atomics.store(this.control, 0, STATE_EOF);
    Atomics.notify(this.control, 0);
    this.waitingForInput = false;
  }

  sendInterrupt() {
    if (this.waitingForInput && this.control) {
      Atomics.store(this.control, 0, STATE_INTERRUPT);
      Atomics.notify(this.control, 0);
      this.waitingForInput = false;
      return;
    }
    if (this.interrupt) this.interrupt[0] = 2;
  }

  runScript({ path, args, cwd, displayName, thirdParty }) {
    return this.call("run", {
      path,
      args: args || [],
      cwd,
      displayName,
      thirdParty: thirdParty || [],
    });
  }

  replPush(line) {
    return this.call("repl", { line });
  }

  replReset() {
    return this.call("repl.reset", {});
  }

  list(path) {
    return this.call("fs.list", { path });
  }

  stat(path) {
    return this.call("fs.stat", { path });
  }

  readText(path) {
    return this.call("fs.readText", { path });
  }

  readBinary(path) {
    return this.call("fs.readBinary", { path });
  }

  writeFile(path, data) {
    return this.call("fs.writeFile", { path, data });
  }

  writeText(path, text) {
    return this.call("fs.writeText", { path, text });
  }

  mkdir(path) {
    return this.call("fs.mkdir", { path });
  }

  remove(path, recursive = true) {
    return this.call("fs.remove", { path, recursive });
  }

  rename(from, to) {
    return this.call("fs.rename", { from, to });
  }

  copy(from, to) {
    return this.call("fs.copy", { from, to });
  }

  exists(path) {
    return this.call("fs.exists", { path });
  }

  dispose() {
    this.worker?.terminate();
    this.worker = null;
    this.rejectAll(new Error("Worker 已停止"));
  }
}

export function formatBytes(size) {
  if (!Number.isFinite(size)) return "";
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / 1024 / 1024).toFixed(2)} MB`;
}

export function formatDuration(ms) {
  if (!Number.isFinite(ms) || ms < 0) return "";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(2)} s`;
}
