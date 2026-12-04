/**
 * Mocked filesystem manager and local directory mounts.
 *
 * The virtual filesystem lives inside the Pyodide worker. Local directories are
 * copied into /mnt/<name> through the File System Access API; writes are synced
 * back only when the user asks for it.
 */

const TEXT_EXTENSIONS = new Set([
  "txt", "md", "py", "json", "csv", "tsv", "dat", "cif", "log", "yaml", "yml",
  "toml", "ini", "cfg", "conf", "sh", "js", "mjs", "css", "html", "xml", "tex",
]);
const MAX_EDIT_BYTES = 1024 * 1024;
const MAX_MOUNT_BYTES = 256 * 1024 * 1024;

function normalizePath(path) {
  const parts = [];
  for (const part of String(path || "/").split("/")) {
    if (!part || part === ".") continue;
    if (part === "..") parts.pop();
    else parts.push(part);
  }
  return `/${parts.join("/")}`;
}

function joinPath(base, name) {
  return normalizePath(`${base}/${name}`);
}

function messageOf(error) {
  if (!error) return "未知错误";
  if (typeof error === "string") return error;
  return error.message || String(error);
}

function formatBytes(size) {
  if (!Number.isFinite(size)) return "";
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / 1024 / 1024).toFixed(2)} MB`;
}

function formatDate(ms) {
  if (!ms) return "";
  try {
    return new Date(ms).toLocaleString("zh-CN", {
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    });
  } catch (error) {
    return "";
  }
}

function extensionOf(name) {
  const index = name.lastIndexOf(".");
  return index > 0 ? name.slice(index + 1).toLowerCase() : "";
}

function kindLabel(entry) {
  if (entry.type === "dir") return "DIR";
  const extension = extensionOf(entry.name);
  return extension ? extension.slice(0, 4).toUpperCase() : "FILE";
}

function isTextFile(name) {
  return TEXT_EXTENSIONS.has(extensionOf(name));
}

export class FilesystemManager {
  constructor({ getRuntime, isReady, onBusy, toast, onPathChange }) {
    this.getRuntime = getRuntime;
    this.isReady = isReady;
    this.onBusy = onBusy || (() => {});
    this.toast = toast || (() => {});
    this.onPathChange = onPathChange || (() => {});
    this.cwd = "/work";
    this.mounts = new Map();
    this.busy = false;
    this.editorPath = "";
    this.editorReadOnly = false;

    this.dialog = document.getElementById("fs-dialog");
    this.breadcrumb = document.getElementById("fs-breadcrumb");
    this.places = document.getElementById("fs-places");
    this.list = document.getElementById("fs-list");
    this.empty = document.getElementById("fs-empty");
    this.status = document.getElementById("fs-status");
    this.mountBar = document.getElementById("fs-mount-bar");
    this.uploadInput = document.getElementById("fs-upload-input");
    this.mountButton = document.getElementById("fs-mount-button");
    this.mkdirButton = document.getElementById("fs-mkdir-button");
    this.uploadButton = document.getElementById("fs-upload-button");
    this.refreshButton = document.getElementById("fs-refresh-button");
    this.dirInput = document.getElementById("fs-dir-input");

    this.editor = document.getElementById("editor-dialog");
    this.editorTitle = document.getElementById("editor-title");
    this.editorPathLabel = document.getElementById("editor-path");
    this.editorArea = document.getElementById("editor-textarea");
    this.editorSave = document.getElementById("editor-save");
    this.editorNotice = document.getElementById("editor-notice");

    this.bind();
    this.updateMountButton();
  }

  supportsDirectoryPicker() {
    return typeof window.showDirectoryPicker === "function";
  }

  updateMountButton() {
    this.mountButton.textContent = this.supportsDirectoryPicker()
      ? "挂载本地目录"
      : "导入本地目录";
    this.mountButton.title = this.supportsDirectoryPicker()
      ? "把本地目录挂载到 /mnt"
      : "当前浏览器不支持目录挂载，改为导入副本";
  }

  bind() {
    this.uploadButton.addEventListener("click", () => this.uploadInput.click());
    this.mkdirButton.addEventListener("click", () => this.newFolder());
    this.refreshButton.addEventListener("click", () => this.refresh());
    this.mountButton.addEventListener("click", () => this.mountLocalDirectory());
    this.uploadInput.addEventListener("change", () => {
      this.upload(this.uploadInput.files);
      this.uploadInput.value = "";
    });
    this.dirInput.addEventListener("change", () => {
      this.importDirectory(this.dirInput.files);
      this.dirInput.value = "";
    });

    for (const button of this.dialog.querySelectorAll("[data-close-dialog]")) {
      button.addEventListener("click", () => this.dialog.close());
    }
    if (this.editor) {
      for (const button of this.editor.querySelectorAll("[data-close-editor]")) {
        button.addEventListener("click", () => this.editor.close());
      }
    }
    this.editorSave?.addEventListener("click", () => this.saveEditor());
    this.mountBar?.addEventListener("click", (event) => {
      const action = event.target.closest("[data-mount-action]")?.dataset.mountAction;
      if (!action) return;
      const mount = this.currentMount();
      if (!mount) return;
      if (action === "reload") this.reloadMount(mount.name);
      else if (action === "sync") this.syncMount(mount.name);
      else if (action === "unmount") this.unmount(mount.name);
    });
  }

  open(path = null) {
    if (path) this.cwd = normalizePath(path);
    if (!this.isReady()) {
      this.toast("Pyodide 载入完成后可以打开文件系统");
      return;
    }
    if (!this.dialog.open) this.dialog.showModal();
    this.navigate(this.cwd);
  }

  async navigate(path) {
    const target = normalizePath(path);
    this.cwd = target;
    this.onPathChange(target);
    await this.render();
  }

  async render() {
    if (!this.isReady()) return;
    this.renderBreadcrumb();
    this.renderPlaces();
    this.renderMountBar();
    await this.refresh();
  }

  renderBreadcrumb() {
    this.breadcrumb.replaceChildren();
    const root = document.createElement("button");
    root.type = "button";
    root.className = "fs-crumb";
    root.textContent = "root";
    root.addEventListener("click", () => this.navigate("/"));
    this.breadcrumb.appendChild(root);

    const parts = this.cwd.split("/").filter(Boolean);
    let current = "";
    for (const part of parts) {
      current += `/${part}`;
      const separator = document.createElement("span");
      separator.className = "fs-crumb-sep";
      separator.textContent = "/";
      this.breadcrumb.appendChild(separator);
      const button = document.createElement("button");
      button.type = "button";
      button.className = "fs-crumb";
      button.textContent = part;
      button.addEventListener("click", () => this.navigate(current));
      this.breadcrumb.appendChild(button);
    }
  }

  renderPlaces() {
    this.places.replaceChildren();
    const locations = [
      ["/", "根目录"],
      ["/scripts", "脚本"],
      ["/work", "工作目录"],
      ["/mnt", "挂载"],
    ];
    const quick = document.createElement("div");
    quick.className = "fs-place-group";
    const quickLabel = document.createElement("div");
    quickLabel.className = "fs-place-label";
    quickLabel.textContent = "位置";
    quick.appendChild(quickLabel);
    for (const [path, label] of locations) {
      quick.appendChild(this.placeButton(path, label, ""));
    }
    this.places.appendChild(quick);

    if (this.mounts.size > 0) {
      const mounts = document.createElement("div");
      mounts.className = "fs-place-group";
      const label = document.createElement("div");
      label.className = "fs-place-label";
      label.textContent = "本地挂载";
      mounts.appendChild(label);
      for (const mount of this.mounts.values()) {
        mounts.appendChild(
          this.placeButton(
            mount.path,
            mount.name,
            mount.handle ? "可写" : "导入",
          ),
        );
      }
      this.places.appendChild(mounts);
    }
  }

  placeButton(path, label, tag) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "fs-place";
    button.dataset.path = path;
    if (this.cwd === path || (path !== "/" && this.cwd.startsWith(`${path}/`))) {
      button.classList.add("active");
    }
    const name = document.createElement("span");
    name.textContent = label;
    button.appendChild(name);
    if (tag) {
      const badge = document.createElement("span");
      badge.className = "fs-place-tag";
      badge.textContent = tag;
      button.appendChild(badge);
    }
    button.addEventListener("click", () => this.navigate(path));
    return button;
  }

  currentMount() {
    let best = null;
    for (const mount of this.mounts.values()) {
      if (this.cwd === mount.path || this.cwd.startsWith(`${mount.path}/`)) {
        if (!best || mount.path.length > best.path.length) best = mount;
      }
    }
    return best;
  }

  renderMountBar() {
    const mount = this.currentMount();
    if (!mount) {
      this.mountBar.hidden = true;
      return;
    }
    this.mountBar.hidden = false;
    this.mountBar.replaceChildren();
    const label = document.createElement("div");
    label.className = "fs-mount-label";
    label.innerHTML = "";
    const name = document.createElement("strong");
    name.textContent = mount.name;
    label.append("挂载 ", name, mount.handle ? " · 可写" : " · 导入副本");
    this.mountBar.appendChild(label);

    const actions = document.createElement("div");
    actions.className = "fs-mount-actions";
    if (mount.handle) {
      const reload = document.createElement("button");
      reload.type = "button";
      reload.className = "button";
      reload.dataset.mountAction = "reload";
      reload.textContent = "重新载入";
      actions.appendChild(reload);

      const sync = document.createElement("button");
      sync.type = "button";
      sync.className = "button";
      sync.dataset.mountAction = "sync";
      sync.textContent = "同步到本地";
      actions.appendChild(sync);
    }
    const unmount = document.createElement("button");
    unmount.type = "button";
    unmount.className = "button danger";
    unmount.dataset.mountAction = "unmount";
    unmount.textContent = "卸载";
    actions.appendChild(unmount);
    this.mountBar.appendChild(actions);
  }

  async refresh() {
    if (!this.isReady()) return;
    const runtime = this.getRuntime();
    this.list.replaceChildren();
    this.status.textContent = "读取中";
    try {
      const result = await runtime.list(this.cwd);
      this.status.textContent = `${result.entries.length} 项`;
      this.empty.hidden = result.entries.length > 0;
      this.empty.textContent =
        result.entries.length === 0 ? "这个目录是空的" : "";
      for (const entry of result.entries) {
        this.list.appendChild(this.renderEntry(entry));
      }
    } catch (error) {
      this.status.textContent = "读取失败";
      this.empty.hidden = false;
      this.empty.textContent = `无法读取这个目录：${messageOf(error)}`;
    }
    this.updateToolbar();
  }

  updateToolbar() {
    const readOnly = this.cwd === "/scripts" || this.cwd.startsWith("/scripts/");
    this.uploadButton.disabled = readOnly;
    this.mkdirButton.disabled = readOnly;
    this.uploadButton.title = readOnly ? "/scripts 是只读的" : "";
    this.mkdirButton.title = readOnly ? "/scripts 是只读的" : "";
  }

  renderEntry(entry) {
    const row = document.createElement("li");
    row.className = `fs-row fs-row-${entry.type}`;

    const kind = document.createElement("span");
    kind.className = "fs-kind";
    kind.textContent = kindLabel(entry);

    const name = document.createElement("button");
    name.type = "button";
    name.className = "fs-name";
    name.textContent = entry.name;
    name.title = entry.path;
    name.addEventListener("click", () => this.openEntry(entry));

    const size = document.createElement("span");
    size.className = "fs-size";
    size.textContent = entry.type === "dir" ? "—" : formatBytes(entry.size);

    const date = document.createElement("span");
    date.className = "fs-date";
    date.textContent = formatDate(entry.mtime);

    const actions = document.createElement("div");
    actions.className = "fs-actions";
    const readOnly = entry.path === "/scripts" || entry.path.startsWith("/scripts/");

    if (entry.type === "dir") {
      actions.appendChild(this.action("打开", () => this.openEntry(entry)));
    } else if (isTextFile(entry.name)) {
      actions.appendChild(this.action("查看", () => this.openEditor(entry)));
    }
    if (entry.type === "file") {
      actions.appendChild(this.action("下载", () => this.download(entry)));
    }
    if (!readOnly) {
      actions.appendChild(this.action("改名", () => this.rename(entry)));
      actions.appendChild(this.action("删除", () => this.remove(entry), "danger"));
    }

    row.append(kind, name, size, date, actions);
    return row;
  }

  action(label, handler, extra = "") {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `fs-action ${extra}`.trim();
    button.textContent = label;
    button.addEventListener("click", handler);
    return button;
  }

  openEntry(entry) {
    if (entry.type === "dir") {
      this.navigate(entry.path);
    } else if (isTextFile(entry.name)) {
      this.openEditor(entry);
    } else {
      this.download(entry);
    }
  }

  async openEditor(entry) {
    if (entry.size > MAX_EDIT_BYTES) {
      this.toast("文件超过 1 MB，请下载后编辑");
      return;
    }
    try {
      const text = await this.getRuntime().readText(entry.path);
      if (text.includes("\u0000")) {
        this.toast("这是二进制文件，请下载");
        return;
      }
      this.editorPath = entry.path;
      this.editorReadOnly = entry.path === "/scripts" || entry.path.startsWith("/scripts/");
      this.editorTitle.textContent = entry.name;
      this.editorPathLabel.textContent = entry.path;
      this.editorArea.value = text;
      this.editorArea.readOnly = this.editorReadOnly;
      this.editorSave.disabled = this.editorReadOnly;
      this.editorNotice.textContent = this.editorReadOnly
        ? "只读"
        : this.currentMount()
          ? "保存到挂载副本，随后在挂载栏同步回本地"
          : "";
      this.editor.showModal();
    } catch (error) {
      this.toast(`无法打开文件：${messageOf(error)}`);
    }
  }

  async saveEditor() {
    if (!this.editorPath || this.editorReadOnly) return;
    try {
      this.editorSave.disabled = true;
      await this.getRuntime().writeText(this.editorPath, this.editorArea.value);
      this.toast("已保存");
      this.editor.close();
      this.refresh();
    } catch (error) {
      this.editorNotice.textContent = `保存失败：${messageOf(error)}`;
      this.toast(`保存失败：${messageOf(error)}`);
    } finally {
      this.editorSave.disabled = false;
    }
  }

  async upload(fileList) {
    const files = Array.from(fileList || []);
    if (files.length === 0) return;
    if (this.cwd === "/scripts" || this.cwd.startsWith("/scripts/")) {
      this.toast("/scripts 是只读的");
      return;
    }
    this.setBusy(true);
    for (const file of files) {
      if (file.size > 64 * 1024 * 1024) {
        this.toast(`${file.name} 超过 64 MB，已跳过`);
        continue;
      }
      try {
        const buffer = await file.arrayBuffer();
        await this.getRuntime().writeFile(joinPath(this.cwd, file.name), buffer);
      } catch (error) {
        this.toast(`上传失败：${messageOf(error)}`);
      }
    }
    this.setBusy(false);
    this.refresh();
  }

  async newFolder() {
    if (this.cwd === "/scripts" || this.cwd.startsWith("/scripts/")) {
      this.toast("/scripts 是只读的");
      return;
    }
    const name = window.prompt("文件夹名称");
    if (!name) return;
    try {
      await this.getRuntime().mkdir(joinPath(this.cwd, name));
      this.refresh();
    } catch (error) {
      this.toast(`新建失败：${messageOf(error)}`);
    }
  }

  async rename(entry) {
    const name = window.prompt("新名称", entry.name);
    if (!name || name === entry.name) return;
    if (name.includes("/")) {
      this.toast("名称不能包含 /");
      return;
    }
    try {
      await this.getRuntime().rename(entry.path, joinPath(this.cwd, name));
      this.refresh();
    } catch (error) {
      this.toast(`改名失败：${messageOf(error)}`);
    }
  }

  async remove(entry) {
    if (!window.confirm(`删除 ${entry.path}？`)) return;
    try {
      await this.getRuntime().remove(entry.path, true);
      this.refresh();
    } catch (error) {
      this.toast(`删除失败：${messageOf(error)}`);
    }
  }

  async download(entry) {
    try {
      const bytes = await this.getRuntime().readBinary(entry.path);
      const blob = new Blob([new Uint8Array(bytes)], { type: "application/octet-stream" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = entry.name;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1500);
    } catch (error) {
      this.toast(`下载失败：${messageOf(error)}`);
    }
  }

  setBusy(busy) {
    this.busy = busy;
    this.onBusy(busy);
    for (const button of this.dialog.querySelectorAll("button")) {
      if (button.dataset.keepEnabled === "true") continue;
      button.disabled = busy;
    }
    if (!busy) this.updateToolbar();
  }

  uniqueMountName(base) {
    let name = String(base || "local").replace(/[\\/:*?"<>|]/g, "_") || "local";
    let candidate = name;
    let index = 2;
    while (this.mounts.has(candidate)) {
      candidate = `${name}-${index}`;
      index += 1;
    }
    return candidate;
  }

  async mountLocalDirectory() {
    if (this.busy) return;
    if (!this.supportsDirectoryPicker()) {
      this.dirInput.click();
      return;
    }
    let handle;
    try {
      handle = await window.showDirectoryPicker({ mode: "readwrite" });
    } catch (error) {
      if (error.name !== "AbortError") this.toast(`挂载失败：${messageOf(error)}`);
      return;
    }
    const name = this.uniqueMountName(handle.name);
    const path = `/mnt/${name}`;
    this.setBusy(true);
    this.toast(`正在复制 ${handle.name} …`);
    try {
      await this.getRuntime().mkdir(path);
      await this.copyHandle(handle, path, { bytes: 0 });
      this.mounts.set(name, { name, path, handle });
      this.renderPlaces();
      this.navigate(path);
      this.toast(`已挂载到 ${path}`);
    } catch (error) {
      this.toast(`挂载失败：${messageOf(error)}`);
    } finally {
      this.setBusy(false);
    }
  }

  async copyHandle(handle, path, counter) {
    for await (const [name, child] of handle.entries()) {
      const childPath = joinPath(path, name);
      if (child.kind === "directory") {
        await this.getRuntime().mkdir(childPath);
        await this.copyHandle(child, childPath, counter);
      } else {
        const file = await child.getFile();
        counter.bytes += file.size;
        if (counter.bytes > MAX_MOUNT_BYTES) {
          throw new Error("目录超过 256 MB");
        }
        const buffer = await file.arrayBuffer();
        await this.getRuntime().writeFile(childPath, buffer);
        if (counter.bytes % (8 * 1024 * 1024) < file.size) {
          this.status.textContent = `复制中 ${formatBytes(counter.bytes)}`;
        }
      }
    }
  }

  async importDirectory(fileList) {
    const files = Array.from(fileList || []);
    if (files.length === 0) return;
    let base = "import";
    for (const file of files) {
      const relative = file.webkitRelativePath || file.name;
      const first = relative.split("/")[0];
      if (first) {
        base = first;
        break;
      }
    }
    const name = this.uniqueMountName(base);
    const rootPath = `/mnt/${name}`;
    this.setBusy(true);
    this.toast(`正在导入 ${base} …`);
    try {
      await this.getRuntime().mkdir(rootPath);
      let total = 0;
      for (const file of files) {
        total += file.size;
        if (total > MAX_MOUNT_BYTES) throw new Error("目录超过 256 MB");
        const relative = file.webkitRelativePath || file.name;
        const parts = relative.split("/").slice(1);
        if (parts.length === 0) parts.push(file.name);
        const target = joinPath(rootPath, parts.join("/"));
        const parent = target.slice(0, target.lastIndexOf("/"));
        if (parent) await this.getRuntime().mkdir(parent);
        const buffer = await file.arrayBuffer();
        await this.getRuntime().writeFile(target, buffer);
      }
      this.mounts.set(name, { name, path: rootPath, handle: null });
      this.renderPlaces();
      this.navigate(rootPath);
      this.toast(`已导入到 ${rootPath}`);
    } catch (error) {
      this.toast(`导入失败：${messageOf(error)}`);
    } finally {
      this.setBusy(false);
    }
  }

  async ensurePermission(handle) {
    const options = { mode: "readwrite" };
    if ((await handle.queryPermission(options)) === "granted") return true;
    return (await handle.requestPermission(options)) === "granted";
  }

  async syncMount(name) {
    const mount = this.mounts.get(name);
    if (!mount?.handle || this.busy) return;
    this.setBusy(true);
    try {
      if (!(await this.ensurePermission(mount.handle))) {
        this.toast("没有写入权限");
        return;
      }
      await this.writeMountToHandle(mount.path, mount.handle);
      this.toast(`已同步 ${mount.name} 到本地`);
    } catch (error) {
      this.toast(`同步失败：${messageOf(error)}`);
    } finally {
      this.setBusy(false);
    }
  }

  async writeMountToHandle(vfsPath, handle) {
    const result = await this.getRuntime().list(vfsPath);
    for (const entry of result.entries) {
      if (entry.type === "dir") {
        const child = await handle.getDirectoryHandle(entry.name, { create: true });
        await this.writeMountToHandle(entry.path, child);
      } else {
        const fileHandle = await handle.getFileHandle(entry.name, { create: true });
        const writable = await fileHandle.createWritable();
        const bytes = await this.getRuntime().readBinary(entry.path);
        await writable.write(bytes);
        await writable.close();
      }
    }
  }

  async reloadMount(name) {
    const mount = this.mounts.get(name);
    if (!mount?.handle || this.busy) return;
    if (!window.confirm(`用本地 ${mount.name} 覆盖 /mnt 中的副本？`)) return;
    this.setBusy(true);
    try {
      await this.getRuntime().remove(mount.path, true);
      await this.getRuntime().mkdir(mount.path);
      await this.copyHandle(mount.handle, mount.path, { bytes: 0 });
      this.navigate(this.cwd);
      this.toast("已从本地重新载入");
    } catch (error) {
      this.toast(`重新载入失败：${messageOf(error)}`);
    } finally {
      this.setBusy(false);
    }
  }

  async unmount(name) {
    const mount = this.mounts.get(name);
    if (!mount || this.busy) return;
    if (!window.confirm(`卸载 ${mount.name}？本地文件不会被删除。`)) return;
    try {
      await this.getRuntime().remove(mount.path, true);
      this.mounts.delete(name);
      if (this.cwd === mount.path || this.cwd.startsWith(`${mount.path}/`)) {
        this.cwd = "/mnt";
      }
      this.renderPlaces();
      this.navigate(this.cwd);
      this.toast(`已卸载 ${mount.name}`);
    } catch (error) {
      this.toast(`卸载失败：${messageOf(error)}`);
    }
  }
}
