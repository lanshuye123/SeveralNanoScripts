#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""扫描仓库中的 Python 脚本，校验并生成 Pyodide 计算台静态站点。

这个文件本身不进入计算台：tools/、tests/、web/、docs/ 与 .github/ 都在扫描
范围之外。新增的 .py 脚本只要放在其他目录，就会在下次构建时自动出现在侧栏。
"""

from __future__ import annotations

import argparse
import ast
import datetime as _dt
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
SITE_TITLE = "SeveralNanoScripts"
SITE_SUBTITLE = "纳米材料脚本计算台"
PYODIDE_VERSION = "0.29.5"
PYODIDE_INDEX_URL = f"https://cdn.jsdelivr.net/pyodide/v{PYODIDE_VERSION}/full/"
DEFAULT_REPO_URL = "https://github.com/lanshuye123/SeveralNanoScripts"

EXCLUDED_DIRS = {
    ".git",
    ".github",
    ".tmp",
    "_site",
    "docs",
    "node_modules",
    "tests",
    "tools",
    "web",
    "__pycache__",
    ".venv",
    "venv",
    ".mypy_cache",
    ".pytest_cache",
}
EXCLUDED_FILES = {
    "__init__.py",
    "__main__.py",
    "conftest.py",
    "setup.py",
    "noxfile.py",
    "sitecustomize.py",
}
DOC_ORDER = ["usage", "integration"]

MARKER_RE = re.compile(r"#\s*webui:\s*([a-zA-Z_-]+)(?:\s*=\s*(.+))?")
EXAMPLE_RE = re.compile(
    r"^\s*python(?:3)?\s+([^\s]+\.py)\s*(.*)$"
)
VERSION_RE = re.compile(r"^\s*__version__\s*=\s*[\"']([^\"']+)[\"']", re.M)


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def redact(text: str) -> str:
    """去掉帮助文本里可能出现的本机绝对路径。"""
    if not text:
        return ""
    text = text.replace(str(ROOT), "<repo>")
    text = re.sub(r"[A-Za-z]:\\Users\\[^\\\s\"']+", r"C:\\Users\\<user>", text)
    text = re.sub(r"C:\\Users\\<user>\\[^\n]*", "<本机路径>", text)
    text = re.sub(r"/home/[^/\s\"']+", "/home/<user>", text)
    text = re.sub(r"/home/<user>/[^\n]*", "<本机路径>", text)
    text = re.sub(r"/Users/[^/\s\"']+", "/Users/<user>", text)
    text = re.sub(r"/Users/<user>/[^\n]*", "<本机路径>", text)
    text = re.sub(r"/tmp/[^\s\"']+", "/tmp/<tmp>", text)
    return text


def truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "\n…（已截断）\n"


def git_value(args: Iterable[str], default: str = "") -> str:
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode == 0:
            return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return default


def repo_url() -> str:
    env = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if env:
        return f"https://github.com/{env}"
    remote = git_value(["config", "--get", "remote.origin.url"])
    remote = remote.strip()
    if remote.startswith("git@github.com:"):
        return "https://github.com/" + remote[len("git@github.com:") :].removesuffix(".git")
    if remote.startswith("https://github.com/"):
        return remote.removesuffix(".git")
    return DEFAULT_REPO_URL


def commit_id() -> str:
    env = os.environ.get("GITHUB_SHA", "").strip()
    if env:
        return env[:12]
    return git_value(["rev-parse", "--short=12", "HEAD"], "unknown")


# ---------------------------------------------------------------------------
# 脚本扫描
# ---------------------------------------------------------------------------
@dataclass
class ScriptInfo:
    id: str
    file: str
    name: str
    title: str
    summary: str
    doc: str
    version: str
    tags: list[str]
    order: int | None
    source: str
    sha256: str
    size: int
    imports: list[str] = field(default_factory=list)
    third_party: list[str] = field(default_factory=list)
    interactive: bool = False
    has_demo: bool = False
    has_selftest: bool = False
    entry_point: bool = False
    examples: list[dict[str, str]] = field(default_factory=list)
    help: str = ""
    checks: dict[str, dict[str, str]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def as_manifest(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "file": self.file,
            "name": self.name,
            "title": self.title,
            "summary": self.summary,
            "doc": self.doc,
            "version": self.version,
            "tags": self.tags,
            "source": self.source,
            "sha256": self.sha256,
            "size": self.size,
            "imports": self.imports,
            "thirdParty": self.third_party,
            "interactive": self.interactive,
            "hasDemo": self.has_demo,
            "hasSelftest": self.has_selftest,
            "entryPoint": self.entry_point,
            "examples": self.examples,
            "help": self.help,
            "checks": self.checks,
            "warnings": self.warnings,
        }


def parse_markers(source: str) -> dict[str, str]:
    markers: dict[str, str] = {}
    for line in source.splitlines()[:80]:
        match = MARKER_RE.search(line)
        if not match:
            continue
        key = match.group(1).strip().lower()
        value = (match.group(2) or "true").strip()
        markers[key] = value
    return markers


def marker_truthy(value: str) -> bool:
    return value.strip().lower() not in {"0", "false", "no", "off", "skip"}


def first_doc_line(doc: str) -> str:
    for line in doc.splitlines():
        cleaned = line.strip()
        if cleaned:
            return cleaned
    return ""


def split_title_summary(doc: str, file_name: str, markers: dict[str, str]) -> tuple[str, str]:
    line = first_doc_line(doc)
    line = re.sub(
        rf"^{re.escape(file_name)}\s*(?:——|—|–|-|::|：|:)\s*",
        "",
        line,
    ).strip()
    title = line
    summary = ""
    for separator in ("：", ": "):
        if separator in line:
            left, right = line.split(separator, 1)
            title, summary = left.strip(), right.strip()
            break
    if not summary:
        # 取第二段第一句作为摘要；“流程/用法/输入/输出”这类段首跳过。
        paragraphs = [p.strip().replace("\n", " ") for p in re.split(r"\n\s*\n", doc) if p.strip()]
        for paragraph in paragraphs[1:]:
            if re.match(
                r"^(流程|用法|输入|输出|方法|物理依据|依赖|参数|例子|示例)"
                r"(?:（[^）]*）)?[:：]",
                paragraph,
            ):
                continue
            summary = re.split(r"(?<=[。！？])", paragraph, maxsplit=1)[0].strip()
            break
    title = markers.get("title", title).strip()
    summary = markers.get("summary", summary).strip()
    if summary == title:
        summary = ""
    return title or file_name, summary


def parse_script(path: Path, root: Path) -> tuple[ScriptInfo | None, dict[str, str] | None]:
    rel = path.relative_to(root).as_posix()
    source = read_text(path)
    markers = parse_markers(source)

    if "ignore" in markers and marker_truthy(markers["ignore"]):
        return None, None

    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError as exc:
        return None, {
            "file": rel,
            "error": f"语法错误：{exc.msg}（第 {exc.lineno} 行）",
        }

    doc = ast.get_docstring(tree) or ""
    title, summary = split_title_summary(doc, path.name, markers)

    version_match = VERSION_RE.search(source)
    version = version_match.group(1) if version_match else ""

    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                imports.add(node.module.split(".")[0])

    tags = [
        tag.strip()
        for tag in re.split(r"[,，、]", markers.get("tags", ""))
        if tag.strip()
    ]
    try:
        order = int(markers["order"]) if "order" in markers else None
    except ValueError:
        order = None

    info = ScriptInfo(
        id=rel[:-3],
        file=rel,
        name=path.name,
        title=title,
        summary=summary,
        doc=truncate(redact(doc.strip()), 5000),
        version=version,
        tags=tags,
        order=order,
        source=f"scripts/{rel}",
        sha256=sha256_text(source),
        size=len(source.encode("utf-8")),
        imports=sorted(imports),
        interactive=bool(re.search(r"(?<![\w.])input\s*\(", source)),
        entry_point="__main__" in source,
    )
    return info, None


def discover_scripts(root: Path) -> tuple[list[ScriptInfo], list[dict[str, str]]]:
    scripts: list[ScriptInfo] = []
    errors: list[dict[str, str]] = []
    for path in sorted(root.rglob("*.py")):
        rel_parts = path.relative_to(root).parts
        if any(part in EXCLUDED_DIRS or part.startswith(".") for part in rel_parts[:-1]):
            continue
        if path.name.startswith(".") or path.name in EXCLUDED_FILES:
            continue
        info, error = parse_script(path, root)
        if error:
            errors.append(error)
        elif info:
            scripts.append(info)

    local_modules = {script.name[:-3] for script in scripts}
    local_modules |= {
        path.name
        for path in root.rglob("*")
        if path.is_dir()
        and not any(part in EXCLUDED_DIRS or part.startswith(".") for part in path.relative_to(root).parts)
    }

    stdlib = set(sys.stdlib_module_names)
    for script in scripts:
        script.third_party = sorted(
            name
            for name in script.imports
            if name not in stdlib and name not in local_modules and name != "__future__"
        )
    return scripts, errors


# ---------------------------------------------------------------------------
# 外部命令检查
# ---------------------------------------------------------------------------
def run_script_command(path: Path, args: list[str], timeout: int) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["PYTHONPATH"] = str(path.parent) + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [sys.executable, str(path), *args],
        cwd=path.parent,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
    )


def combined_output(result: subprocess.CompletedProcess[str]) -> str:
    parts = []
    if result.stdout:
        parts.append(result.stdout)
    if result.stderr:
        parts.append(result.stderr)
    return "".join(parts).strip()


def check_script(script: ScriptInfo, path: Path, root: Path, skip_runtime: bool) -> None:
    if skip_runtime:
        script.checks = {"runtime": {"status": "skipped", "detail": "本地构建关闭了脚本执行检查"}}
        return

    help_output = ""
    if "argparse" in script.imports:
        try:
            result = run_script_command(path, ["--help"], timeout=30)
            output = combined_output(result)
            if result.returncode == 0 and output:
                help_output = redact(output)
                script.help = truncate(help_output, 20000)
                script.checks["help"] = {"status": "ok", "detail": "退出码 0"}
            else:
                script.checks["help"] = {
                    "status": "warning",
                    "detail": f"退出码 {result.returncode}",
                }
                script.warnings.append("--help 没有正常退出，界面将只显示模块文档。")
        except subprocess.TimeoutExpired:
            script.checks["help"] = {"status": "warning", "detail": "30 秒超时"}
            script.warnings.append("--help 超过 30 秒未返回。")
        except OSError as exc:
            script.checks["help"] = {"status": "warning", "detail": str(exc)}
            script.warnings.append(f"--help 无法执行：{exc}")
    else:
        script.checks["help"] = {"status": "skipped", "detail": "没有使用 argparse"}

    if not marker_truthy(parse_markers(read_text(path)).get("skip-checks", "false")):
        if re.search(r"(?<![\w-])--selftest(?![\w-])", help_output):
            script.has_selftest = True
            try:
                result = run_script_command(path, ["--selftest"], timeout=60)
                output = combined_output(result)
                if result.returncode == 0:
                    script.checks["selftest"] = {"status": "ok", "detail": "退出码 0"}
                else:
                    script.checks["selftest"] = {
                        "status": "failed",
                        "detail": f"退出码 {result.returncode}",
                    }
                    script.warnings.append("内置自检失败。")
                if output:
                    script.checks["selftest"]["output"] = truncate(redact(output), 2000)
            except subprocess.TimeoutExpired:
                script.checks["selftest"] = {"status": "failed", "detail": "60 秒超时"}
                script.warnings.append("内置自检超时。")
            except OSError as exc:
                script.checks["selftest"] = {"status": "failed", "detail": str(exc)}
                script.warnings.append(f"内置自检无法执行：{exc}")
        else:
            script.checks["selftest"] = {"status": "skipped", "detail": "脚本没有提供 --selftest"}

        if re.search(r"(?<![\w-])--demo(?![\w-])", help_output):
            script.has_demo = True
            try:
                result = run_script_command(path, ["--demo"], timeout=60)
                output = combined_output(result)
                if result.returncode == 0:
                    script.checks["demo"] = {"status": "ok", "detail": "退出码 0"}
                else:
                    script.checks["demo"] = {
                        "status": "failed",
                        "detail": f"退出码 {result.returncode}",
                    }
                    script.warnings.append("内置演示失败。")
                if output:
                    script.checks["demo"]["output"] = truncate(redact(output), 2000)
            except subprocess.TimeoutExpired:
                script.checks["demo"] = {"status": "failed", "detail": "60 秒超时"}
                script.warnings.append("内置演示超时。")
            except OSError as exc:
                script.checks["demo"] = {"status": "failed", "detail": str(exc)}
                script.warnings.append(f"内置演示无法执行：{exc}")
        else:
            script.checks["demo"] = {"status": "skipped", "detail": "脚本没有提供 --demo"}


def build_examples(script: ScriptInfo, source: str, help_text: str) -> None:
    seen: set[str] = set()
    examples: list[dict[str, str]] = []

    def add(args: str, label: str) -> None:
        args = args.strip()
        if not args or args.endswith("\\") or len(args) > 260:
            return
        if args in seen:
            return
        seen.add(args)
        examples.append({"args": args, "label": label or args})

    if script.has_demo:
        add("--demo", "演示")

    for text in (source, help_text):
        for raw_line in text.splitlines():
            line = raw_line.strip()
            match = EXAMPLE_RE.match(line)
            if not match:
                continue
            if Path(match.group(1)).name != script.name:
                continue
            args = re.split(r"\s+#", match.group(2).strip(), maxsplit=1)[0].strip()
            if not args or args.startswith(("#", "<", ">", "|")):
                continue
            add(args, args)

    script.examples = examples[:8]


def validate_scripts(
    scripts: list[ScriptInfo], root: Path, errors: list[dict[str, str]], skip_runtime: bool
) -> list[str]:
    failures: list[str] = []
    for script in scripts:
        path = root / script.file
        check_script(script, path, root, skip_runtime)
        build_examples(script, read_text(path), script.help)
        for key in ("selftest", "demo"):
            if script.checks.get(key, {}).get("status") == "failed":
                failures.append(f"{script.file} 的 {key} 失败")
    for error in errors:
        failures.append(f"{error['file']} 无法解析：{error['error']}")
    if not scripts and not errors:
        failures.append("没有找到可发布的 Python 脚本")
    return failures


# ---------------------------------------------------------------------------
# 最小 Markdown 渲染（文档站用）
# ---------------------------------------------------------------------------
def slugify(text: str) -> str:
    text = html.unescape(text)
    text = re.sub(r"[^\w\u4e00-\u9fff \-]", "", text, flags=re.UNICODE).strip().lower()
    text = re.sub(r"\s+", "-", text)
    return text or "section"


def inline_markdown(text: str, doc_map: dict[str, str] | None = None) -> str:
    tokens: list[str] = []

    def stash(value: str) -> str:
        tokens.append(value)
        return f"\x00{len(tokens) - 1}\x00"

    text = html.escape(text, quote=False)
    text = re.sub(
        r"`([^`]+)`",
        lambda m: stash(f"<code>{m.group(1)}</code>"),
        text,
    )
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", text)

    def link(match: re.Match[str]) -> str:
        label, href = match.group(1), match.group(2)
        if doc_map:
            stem = Path(href).stem
            if href.endswith(".md") and stem in doc_map:
                href = doc_map[stem]
        href = html.escape(href, quote=True)
        return f'<a href="{href}">{label}</a>'

    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", link, text)

    def restore(match: re.Match[str]) -> str:
        return tokens[int(match.group(1))]

    return re.sub(r"\x00(\d+)\x00", restore, text)


def is_table_separator(line: str) -> bool:
    cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
    return bool(cells) and all(re.fullmatch(r":?-{2,}:?", cell) for cell in cells)


def split_table_row(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def markdown_to_html(markdown: str, doc_map: dict[str, str] | None = None) -> str:
    markdown = markdown.replace("\r\n", "\n").replace("\r", "\n")
    lines = markdown.split("\n")
    out: list[str] = []
    used_ids: dict[str, int] = {}
    paragraph: list[str] = []
    list_items: list[str] = []
    list_ordered = False
    index = 0

    def heading_id(text: str) -> str:
        base = slugify(re.sub(r"[*`]", "", text))
        count = used_ids.get(base, 0)
        used_ids[base] = count + 1
        return base if count == 0 else f"{base}-{count + 1}"

    def flush_paragraph() -> None:
        nonlocal paragraph
        if paragraph:
            joined = " ".join(item.strip() for item in paragraph)
            out.append(f"<p>{inline_markdown(joined, doc_map)}</p>")
            paragraph = []

    def flush_list() -> None:
        nonlocal list_items, list_ordered
        if not list_items:
            return
        tag = "ol" if list_ordered else "ul"
        items = "\n".join(f"<li>{inline_markdown(item, doc_map)}</li>" for item in list_items)
        out.append(f"<{tag}>\n{items}\n</{tag}>")
        list_items = []
        list_ordered = False

    while index < len(lines):
        line = lines[index]
        stripped = line.strip()

        if stripped.startswith("```"):
            flush_paragraph()
            flush_list()
            language = stripped[3:].strip()
            code_lines: list[str] = []
            index += 1
            while index < len(lines) and not lines[index].strip().startswith("```"):
                code_lines.append(lines[index])
                index += 1
            index += 1
            code = html.escape("\n".join(code_lines), quote=False)
            class_attr = f' class="language-{html.escape(language, quote=True)}"' if language else ""
            out.append(f"<pre><code{class_attr}>{code}</code></pre>")
            continue

        if stripped == "":
            flush_paragraph()
            flush_list()
            index += 1
            continue

        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            flush_paragraph()
            flush_list()
            level = len(heading.group(1))
            text = heading.group(2).strip()
            out.append(
                f'<h{level} id="{heading_id(text)}">{inline_markdown(text, doc_map)}</h{level}>'
            )
            index += 1
            continue

        if re.fullmatch(r"(?:---+|\*\*\*+|___+)", stripped):
            flush_paragraph()
            flush_list()
            out.append("<hr>")
            index += 1
            continue

        if stripped.startswith("|") and index + 1 < len(lines) and is_table_separator(lines[index + 1]):
            flush_paragraph()
            flush_list()
            headers = split_table_row(stripped)
            alignments = []
            for cell in split_table_row(lines[index + 1]):
                if cell.startswith(":") and cell.endswith(":"):
                    alignments.append("center")
                elif cell.endswith(":"):
                    alignments.append("right")
                else:
                    alignments.append("left")
            index += 2
            rows: list[list[str]] = []
            while index < len(lines) and lines[index].strip().startswith("|"):
                rows.append(split_table_row(lines[index]))
                index += 1
            head_html = "".join(
                f'<th style="text-align:{alignments[i] if i < len(alignments) else "left"}">'
                f"{inline_markdown(cell, doc_map)}</th>"
                for i, cell in enumerate(headers)
            )
            body_html = []
            for row in rows:
                cells = "".join(
                    f'<td style="text-align:{alignments[i] if i < len(alignments) else "left"}">'
                    f"{inline_markdown(cell, doc_map)}</td>"
                    for i, cell in enumerate(row)
                )
                body_html.append(f"<tr>{cells}</tr>")
            out.append(
                "<div class=\"table-wrap\"><table>"
                f"<thead><tr>{head_html}</tr></thead>"
                f"<tbody>{''.join(body_html)}</tbody></table></div>"
            )
            continue

        if stripped.startswith(">"):
            flush_paragraph()
            flush_list()
            quote_lines: list[str] = []
            while index < len(lines) and lines[index].strip().startswith(">"):
                quote_lines.append(lines[index].strip()[1:].strip())
                index += 1
            out.append(
                f"<blockquote><p>{inline_markdown(' '.join(quote_lines), doc_map)}</p></blockquote>"
            )
            continue

        unordered = re.match(r"^[-*+]\s+(.*)$", stripped)
        ordered = re.match(r"^\d+[.)]\s+(.*)$", stripped)
        if unordered or ordered:
            flush_paragraph()
            item = (unordered or ordered).group(1)
            ordered_now = bool(ordered)
            if list_items and list_ordered != ordered_now:
                flush_list()
            list_ordered = ordered_now
            list_items.append(item)
            index += 1
            continue

        paragraph.append(stripped)
        index += 1

    flush_paragraph()
    flush_list()
    return "\n".join(out)


# ---------------------------------------------------------------------------
# 文档
# ---------------------------------------------------------------------------
@dataclass
class DocInfo:
    stem: str
    title: str
    href: str
    content: str


def scan_docs(root: Path) -> list[DocInfo]:
    docs_dir = root / "docs"
    if not docs_dir.is_dir():
        return []
    docs: list[DocInfo] = []
    for path in sorted(docs_dir.glob("*.md")):
        text = read_text(path)
        title = path.stem
        match = re.search(r"^#\s+(.+)$", text, re.M)
        if match:
            title = match.group(1).strip()
        docs.append(
            DocInfo(
                stem=path.stem,
                title=title,
                href=f"{path.stem}.html",
                content=text,
            )
        )

    def sort_key(doc: DocInfo) -> tuple[int, str]:
        if doc.stem in DOC_ORDER:
            return (DOC_ORDER.index(doc.stem), doc.stem)
        return (len(DOC_ORDER), doc.stem)

    docs.sort(key=sort_key)
    return docs


def render_docs(
    docs: list[DocInfo],
    template: Path,
    site_dir: Path,
    doc_map: dict[str, str],
    site: dict[str, Any],
) -> None:
    template_text = read_text(template)
    for doc in docs:
        nav = []
        for item in docs:
            active = ' class="active"' if item.stem == doc.stem else ""
            nav.append(f'<a href="./{item.href}"{active}>{html.escape(item.title)}</a>')
        content = markdown_to_html(doc.content, doc_map)
        page = (
            template_text.replace("{{TITLE}}", html.escape(doc.title))
            .replace("{{NAV}}", "\n".join(nav))
            .replace("{{CONTENT}}", content)
            .replace("{{SITE_TITLE}}", html.escape(site["title"]))
            .replace("{{REPO_URL}}", html.escape(site["repo"], quote=True))
            .replace("{{PYODIDE_VERSION}}", html.escape(site["pyodide"]["version"]))
            .replace("{{COMMIT}}", html.escape(site["commit"]))
        )
        (site_dir / doc.href).write_text(page, encoding="utf-8")


# ---------------------------------------------------------------------------
# 汇总与主流程
# ---------------------------------------------------------------------------
def format_bytes(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / 1024 / 1024:.1f} MB"


def markdown_summary(
    scripts: list[ScriptInfo], docs: list[DocInfo], failures: list[str], site: dict[str, Any]
) -> str:
    lines = [
        "## 计算台构建",
        "",
        f"- 构建提交：`{site['commit']}`",
        f"- 脚本：{len(scripts)} 个",
        f"- 文档：{len(docs)} 篇",
        f"- Pyodide：{site['pyodide']['version']}",
        "",
    ]
    if scripts:
        lines += [
            "| 脚本 | 大小 | 帮助 | 演示 | 自检 | 依赖 |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for script in scripts:
            checks = script.checks
            def state(name: str) -> str:
                value = checks.get(name, {}).get("status", "skipped")
                return {"ok": "通过", "failed": "失败", "warning": "警告", "skipped": "—"}.get(
                    value, value
                )
            deps = "、".join(script.third_party) if script.third_party else "标准库"
            lines.append(
                f"| `{script.file}` | {format_bytes(script.size)} | "
                f"{state('help')} | {state('demo')} | {state('selftest')} | {deps} |"
            )
    if failures:
        lines += ["", "### 阻断项", ""]
        lines += [f"- {failure}" for failure in failures]
    warnings = [
        f"`{script.file}`：{warning}"
        for script in scripts
        for warning in script.warnings
    ]
    if warnings:
        lines += ["", "### 警告", ""]
        lines += [f"- {warning}" for warning in warnings]
    lines.append("")
    return "\n".join(lines)


def build_site(
    root: Path,
    site_dir: Path,
    *,
    skip_runtime_checks: bool = False,
    report_path: Path | None = None,
    summary_path: Path | None = None,
) -> dict[str, Any]:
    root = root.resolve()
    site_dir = site_dir.resolve()
    if site_dir == root or site_dir in root.parents:
        raise SystemExit("拒绝写入仓库根目录或其上级目录，请用 --site-dir _site。")
    if site_dir.exists():
        shutil.rmtree(site_dir)
    site_dir.mkdir(parents=True)

    scripts, errors = discover_scripts(root)
    failures = validate_scripts(scripts, root, errors, skip_runtime_checks)
    scripts.sort(key=lambda item: (item.order is None, item.order if item.order is not None else 0, item.file.lower()))

    docs = scan_docs(root)
    doc_map = {doc.stem: doc.href for doc in docs}
    site = {
        "title": SITE_TITLE,
        "subtitle": SITE_SUBTITLE,
        "repo": repo_url(),
        "commit": commit_id(),
        "generatedAt": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "pyodide": {
            "version": PYODIDE_VERSION,
            "indexURL": PYODIDE_INDEX_URL,
        },
    }

    web_dir = root / "web"
    if not web_dir.is_dir():
        raise SystemExit(f"缺少 web/ 目录：{web_dir}")
    for item in web_dir.iterdir():
        if item.name.startswith(".") or item.name == "__pycache__":
            continue
        target = site_dir / item.name
        if item.is_dir():
            shutil.copytree(item, target)
        else:
            shutil.copy2(item, target)

    scripts_dir = site_dir / "scripts"
    for script in scripts:
        target = site_dir / script.source
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / script.file, target)

    manifest = {
        "site": site,
        "scripts": [script.as_manifest() for script in scripts],
        "docs": [{"title": doc.title, "href": doc.href} for doc in docs],
    }
    (site_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (site_dir / ".nojekyll").write_text("", encoding="utf-8")

    template = root / "tools" / "templates" / "docs.html"
    if docs and template.is_file():
        render_docs(docs, template, site_dir, doc_map, site)

    report = {
        "site": site,
        "scripts": [script.as_manifest() for script in scripts],
        "docs": [{"title": doc.title, "href": doc.href} for doc in docs],
        "errors": errors,
        "failures": failures,
    }
    if report_path is not None:
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    summary = markdown_summary(scripts, docs, failures, site)
    if summary_path is not None:
        summary_path.write_text(summary, encoding="utf-8")

    print(summary)
    if failures:
        raise SystemExit(1)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="构建 SeveralNanoScripts 计算台")
    parser.add_argument("--site-dir", default="_site", help="输出目录（默认 _site）")
    parser.add_argument(
        "--no-runtime-checks",
        action="store_true",
        help="不执行脚本的 --help/--demo/--selftest 检查",
    )
    parser.add_argument("--report", default="build-report.json", help="JSON 报告路径")
    parser.add_argument("--summary", default="build-summary.md", help="Markdown 摘要路径")
    parser.add_argument(
        "--root", default=str(ROOT), help="仓库根目录（测试用，默认自动识别）"
    )
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    build_site(
        root,
        Path(args.site_dir),
        skip_runtime_checks=args.no_runtime_checks,
        report_path=Path(args.report),
        summary_path=Path(args.summary),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
