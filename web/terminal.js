/**
 * Small terminal widget: output log, prompt and line editor.
 * Shell/REPL/stdin semantics live in app.js.
 */

export class Terminal {
  constructor({
    output,
    input,
    prompt,
    sendButton,
    hint,
    onSubmit,
    onInterrupt,
    onEof,
    onClear,
  }) {
    this.output = output;
    this.input = input;
    this.promptElement = prompt;
    this.sendButton = sendButton;
    this.hint = hint;
    this.onSubmit = onSubmit;
    this.onInterrupt = onInterrupt;
    this.onEof = onEof;
    this.onClear = onClear;

    this.mode = "shell";
    this.promptText = "$";
    this.busy = false;
    this.pending = [];
    this.scheduled = false;
    this.total = 0;
    this.maxChars = 500000;
    this.truncated = false;
    this.stick = true;
    this.lastChar = "\n";
    this.shellHistory = [];
    this.replHistory = [];
    this.historyIndex = 0;
    this.historyKind = "shell";
    this.disabled = false;

    output.addEventListener("scroll", () => {
      const distance = output.scrollHeight - output.scrollTop - output.clientHeight;
      this.stick = distance < 36;
    });
    input.addEventListener("input", () => this.resize());
    input.addEventListener("keydown", (event) => this.handleKeydown(event));
    this.sendButton.addEventListener("click", () => this.submit());
    output.addEventListener("click", () => {
      if (!window.getSelection()?.toString()) this.focus();
    });
    this.setMode("shell");
  }

  setMode(mode, prompt = null) {
    this.mode = mode;
    if (mode === "shell") this.promptText = "$";
    else if (mode === "repl") this.promptText = prompt || ">>>";
    else if (mode === "stdin") this.promptText = prompt || ">";
    else if (mode === "busy" || mode === "repl-busy") this.promptText = "…";
    this.promptElement.textContent = this.promptText;
    this.promptElement.dataset.mode = mode;
    this.promptElement.classList.toggle("stdin-prompt", mode === "stdin");
    this.promptElement.classList.toggle("repl-prompt", mode === "repl" || mode === "repl-busy");
    const editable = mode === "shell" || mode === "repl" || mode === "stdin";
    this.input.disabled = !editable;
    this.sendButton.disabled = !editable;
    this.input.placeholder =
      mode === "busy" || mode === "repl-busy"
        ? "运行中"
        : mode === "stdin"
          ? "输入后按 Enter；Ctrl+D 结束"
          : "";
    this.resize();
  }

  setBusy(busy) {
    this.busy = busy;
  }

  setHint(text) {
    this.hint.textContent = text;
  }

  focus() {
    if (!this.input.disabled) this.input.focus({ preventScroll: true });
  }

  clear() {
    this.pending = [];
    this.total = 0;
    this.truncated = false;
    this.lastChar = "\n";
    this.output.replaceChildren();
    this.onClear?.();
  }

  write(stream, text) {
    if (!text) return;
    if (this.total >= this.maxChars) {
      if (!this.truncated) {
        this.truncated = true;
        this.pending.push({ stream: "stdout", text: "\n输出过长，已截断。\n" });
        this.schedule();
      }
      return;
    }
    this.total += text.length;
    this.pending.push({ stream, text });
    this.schedule();
  }

  writeLine(text, className = "") {
    this.flush();
    this.append(text, className);
    if (!text.endsWith("\n")) this.append("\n", className);
  }

  commandLine(text, prompt = "$") {
    this.flush();
    this.append(`${prompt} `, "terminal-prompt-text");
    this.append(`${text}\n`, "terminal-command");
  }

  stdinLine(prompt, text) {
    this.flush();
    const label = prompt || ">";
    const gap = /\s$/.test(label) ? "" : " ";
    this.append(`${label}${gap}`, "terminal-prompt-text stdin-text");
    this.append(`${text}\n`, "terminal-command");
  }

  schedule() {
    if (this.scheduled) return;
    this.scheduled = true;
    requestAnimationFrame(() => {
      this.scheduled = false;
      this.flush();
    });
  }

  flush() {
    if (this.pending.length === 0) return;
    const shouldStick = this.stick;
    const fragment = document.createDocumentFragment();
    for (const item of this.pending) {
      const span = document.createElement("span");
      span.className = item.stream === "stderr" ? "terminal-stderr" : "terminal-stdout";
      span.textContent = item.text;
      fragment.appendChild(span);
      this.lastChar = item.text.slice(-1) || this.lastChar;
    }
    this.pending = [];
    this.output.appendChild(fragment);
    if (shouldStick) this.output.scrollTop = this.output.scrollHeight;
  }

  append(text, className) {
    const span = document.createElement("span");
    if (className) span.className = className;
    span.textContent = text;
    const shouldStick = this.stick;
    this.output.appendChild(span);
    this.lastChar = text.slice(-1) || this.lastChar;
    if (shouldStick) this.output.scrollTop = this.output.scrollHeight;
  }

  ensureNewline() {
    this.flush();
    if (this.lastChar !== "\n") this.append("\n", "");
  }

  resize() {
    this.input.style.height = "auto";
    this.input.style.height = `${Math.min(this.input.scrollHeight, 180)}px`;
  }

  history() {
    return this.mode === "repl" ? this.replHistory : this.shellHistory;
  }

  pushHistory(line) {
    if (!line.trim()) return;
    const list = this.history();
    if (list[list.length - 1] !== line) list.push(line);
    this.historyIndex = list.length;
  }

  browseHistory(direction) {
    if (this.mode === "stdin") return;
    const list = this.history();
    if (list.length === 0) return;
    if (direction < 0) {
      if (this.historyIndex > 0) this.historyIndex -= 1;
    } else if (this.historyIndex < list.length) {
      this.historyIndex += 1;
    }
    this.input.value =
      this.historyIndex >= list.length ? "" : list[this.historyIndex];
    requestAnimationFrame(() => {
      this.input.selectionStart = this.input.value.length;
      this.input.selectionEnd = this.input.value.length;
      this.resize();
    });
  }

  submit() {
    if (this.input.disabled) return;
    const line = this.input.value;
    if (this.mode === "shell" && line.trim() === "") {
      this.input.value = "";
      this.resize();
      return;
    }
    const payload = { line, mode: this.mode, prompt: this.promptText };
    this.input.value = "";
    this.resize();
    this.onSubmit?.(payload);
  }

  handleKeydown(event) {
    if (event.isComposing) return;
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      this.submit();
      return;
    }
    if (event.key === "ArrowUp" && !event.shiftKey && !this.input.value.includes("\n")) {
      event.preventDefault();
      this.browseHistory(-1);
      return;
    }
    if (event.key === "ArrowDown" && !event.shiftKey && !this.input.value.includes("\n")) {
      event.preventDefault();
      this.browseHistory(1);
      return;
    }
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "l") {
      event.preventDefault();
      this.clear();
      return;
    }
    if (event.ctrlKey && event.key.toLowerCase() === "c") {
      const selection = window.getSelection()?.toString();
      if (selection || this.input.selectionStart !== this.input.selectionEnd) return;
      event.preventDefault();
      this.onInterrupt?.();
      return;
    }
    if (event.ctrlKey && event.key.toLowerCase() === "d") {
      event.preventDefault();
      this.onEof?.();
    }
  }
}
