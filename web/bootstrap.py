# -*- coding: utf-8 -*-
"""Python side of the mocked terminal. Runs inside web/worker.js."""

from __future__ import annotations

import builtins
import io
import os
import runpy
import sys
import traceback
from typing import Any

from js import workbenchEmit, workbenchPrompt
from pyodide.console import PyodideConsole

_STDOUT = "stdout"
_STDERR = "stderr"
_repl: PyodideConsole | None = None


class EmitStream:
    def __init__(self, name: str) -> None:
        self._name = name
        self.encoding = "utf-8"
        self.errors = "replace"

    @property
    def name(self) -> str:
        return self._name

    def write(self, text: Any) -> int:
        if not isinstance(text, str):
            text = str(text)
        if text:
            workbenchEmit(self._name, text)
        return len(text)

    def flush(self) -> None:
        return None

    def isatty(self) -> bool:
        return False

    def writable(self) -> bool:
        return True

    def readable(self) -> bool:
        return False

    def reconfigure(self, **_: Any) -> None:
        return None

    def fileno(self) -> int:
        raise io.UnsupportedOperation("fileno")


def ask_line(prompt: str = "") -> str:
    try:
        value = workbenchPrompt(str(prompt or ""))
    except BaseException as exc:
        message = str(exc)
        if "KeyboardInterrupt" in message:
            raise KeyboardInterrupt from None
        if "EOF" in message:
            raise EOFError("end of input") from None
        raise
    return str(value)


class _StdinBuffer:
    def __init__(self, stream: "TerminalStdin") -> None:
        self._stream = stream

    def read(self, size: int = -1) -> bytes:
        return self._stream.read(size).encode("utf-8")

    def readline(self, size: int = -1) -> bytes:
        line = self._stream.readline(size)
        return line.encode("utf-8")

    def readlines(self, hint: int = -1) -> list[bytes]:
        return [line.encode("utf-8") for line in self._stream.readlines(hint)]


class TerminalStdin:
    """A TTY-like stdin: every read waits for the terminal line input."""

    encoding = "utf-8"
    errors = "replace"
    name = "<stdin>"

    def __init__(self) -> None:
        self.buffer = _StdinBuffer(self)

    def isatty(self) -> bool:
        return True

    def readable(self) -> bool:
        return True

    def writable(self) -> bool:
        return False

    def fileno(self) -> int:
        raise io.UnsupportedOperation("fileno")

    def readline(self, size: int = -1) -> str:
        line = ask_line("") + "\n"
        if size is not None and size >= 0:
            return line[:size]
        return line

    def read(self, size: int = -1) -> str:
        chunks: list[str] = []
        total = 0
        while True:
            try:
                line = ask_line("")
            except EOFError:
                break
            chunk = line + "\n"
            chunks.append(chunk)
            total += len(chunk)
            if size is not None and size >= 0 and total >= size:
                break
        text = "".join(chunks)
        if size is not None and size >= 0:
            return text[:size]
        return text

    def readlines(self, hint: int = -1) -> list[str]:
        lines: list[str] = []
        total = 0
        while True:
            try:
                line = ask_line("")
            except EOFError:
                break
            lines.append(line + "\n")
            total += len(line) + 1
            if hint is not None and hint > 0 and total >= hint:
                break
        return lines


_stdin = TerminalStdin()


def read_input(prompt: str = "") -> str:
    return ask_line(str(prompt or ""))


def run_script(
    script_path: str,
    argv: Any,
    cwd: str,
    display_name: str | None = None,
) -> int:
    script_path = os.path.abspath(str(script_path))
    if not os.path.isfile(script_path):
        print(f"找不到脚本：{script_path}", file=sys.stderr)
        return 2
    args = [str(item) for item in (argv or [])]
    cwd = os.path.abspath(str(cwd or "/work"))
    if not os.path.isdir(cwd):
        print(f"目录不存在：{cwd}", file=sys.stderr)
        return 2

    old_argv = sys.argv[:]
    old_stdin = sys.stdin
    old_input = builtins.input
    old_stdout = sys.stdout
    old_stderr = sys.stderr
    old_cwd = os.getcwd()
    old_path = sys.path[:]
    out = EmitStream(_STDOUT)
    err = EmitStream(_STDERR)
    code: Any = 0

    try:
        os.chdir(cwd)
        script_dir = os.path.dirname(script_path)
        sys.path.insert(0, script_dir)
        sys.path.insert(0, "/scripts")
        sys.argv = [display_name or os.path.basename(script_path), *args]
        sys.stdin = _stdin
        builtins.input = read_input
        sys.stdout = out
        sys.stderr = err
        try:
            runpy.run_path(script_path, run_name="__main__")
        except SystemExit as exc:
            code = exc.code
            if code is None:
                code = 0
            elif not isinstance(code, int):
                print(code, file=err)
                code = 1
        except BaseException:
            traceback.print_exc(file=err)
            code = 1
    finally:
        try:
            out.flush()
            err.flush()
        finally:
            sys.stdout = old_stdout
            sys.stderr = old_stderr
            sys.argv = old_argv
            sys.stdin = old_stdin
            builtins.input = old_input
            sys.path[:] = old_path
            os.chdir(old_cwd)

    if isinstance(code, bool):
        return int(code)
    if isinstance(code, int):
        return code
    return 1 if code is not None else 0


def _repl_stdin(size: int) -> str:
    try:
        return ask_line("") + "\n"
    except EOFError:
        return ""


def _get_repl() -> PyodideConsole:
    global _repl
    if _repl is None:
        _repl = PyodideConsole(
            globals={"__name__": "__main__", "__doc__": None, "__builtins__": builtins},
            stdout_callback=lambda text: workbenchEmit(_STDOUT, text),
            stderr_callback=lambda text: workbenchEmit(_STDERR, text),
            stdin_callback=_repl_stdin,
        )
    return _repl


def repl_reset() -> bool:
    global _repl
    _repl = None
    return True


async def repl_push(line: str) -> str:
    console = _get_repl()
    future = console.push(str(line))
    status = future.syntax_check
    if status == "incomplete":
        return "incomplete"
    if status == "syntax-error":
        return "error:" + (future.formatted_error or "语法错误")
    try:
        result = await future
    except SystemExit:
        return "exit"
    except BaseException:
        message = future.formatted_error
        if not message:
            message = traceback.format_exc()
        return "error:" + message
    if result is not None:
        workbenchEmit(_STDOUT, repr(result) + "\n")
    return "ok"


def python_version() -> str:
    return sys.version.split()[0]


sys.dont_write_bytecode = True
sys.path.insert(0, "/scripts")
builtins.input = read_input
