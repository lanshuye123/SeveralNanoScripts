# -*- coding: utf-8 -*-
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("build_site_tool", ROOT / "tools" / "build_site.py")
assert SPEC and SPEC.loader
builder = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = builder
SPEC.loader.exec_module(builder)


class ExtractionTests(unittest.TestCase):
    def test_title_and_summary(self) -> None:
        title, summary = builder.split_title_summary(
            "晶面间距.py —— 由 R 求 d：用衍射斑距离计算面间距。",
            "晶面间距.py",
            {},
        )
        self.assertEqual(title, "由 R 求 d")
        self.assertEqual(summary, "用衍射斑距离计算面间距。")

    def test_docstring_title_without_summary(self) -> None:
        title, summary = builder.split_title_summary(
            "晶面间距.py —— 由 R 求 d\n\n流程：读取测量值。",
            "晶面间距.py",
            {},
        )
        self.assertEqual(title, "由 R 求 d")
        self.assertEqual(summary, "")

    def test_markers_override(self) -> None:
        title, summary = builder.split_title_summary(
            "旧标题：旧摘要。",
            "old.py",
            {"title": "新标题", "summary": "新摘要"},
        )
        self.assertEqual(title, "新标题")
        self.assertEqual(summary, "新摘要")

    def test_examples_filter_comments_and_placeholders(self) -> None:
        script = builder.ScriptInfo(
            id="a",
            file="a.py",
            name="a.py",
            title="A",
            summary="",
            doc="",
            version="",
            tags=[],
            order=None,
            source="scripts/a.py",
            sha256="",
            size=0,
            has_demo=True,
        )
        source = """用法：
    python a.py --demo
    python a.py --x 1  # 注释
    python a.py < input.txt
    python a.py --x 1
"""
        builder.build_examples(script, source, "")
        self.assertEqual([item["args"] for item in script.examples], ["--demo", "--x 1"])

    def test_redact_usernames(self) -> None:
        text = builder.redact(r"C:\Users\alice\9008565.cif /home/bob/data")
        self.assertNotIn("alice", text)
        self.assertNotIn("bob", text)


class MarkdownTests(unittest.TestCase):
    def test_blocks_and_inline(self) -> None:
        markdown = """# 标题

段落 **粗体** 和 `a < b`。

| 参数 | 含义 |
| --- | --- |
| `--demo` | 演示 |

```python
print("ok")
```

[接入](integration.md)
"""
        html = builder.markdown_to_html(markdown, {"integration": "integration.html"})
        self.assertIn('<h1 id="标题">标题</h1>', html)
        self.assertIn("<strong>粗体</strong>", html)
        self.assertIn("<code>a &lt; b</code>", html)
        self.assertIn("<table>", html)
        self.assertIn('<pre><code class="language-python">', html)
        self.assertIn('href="integration.html"', html)


class BuildTests(unittest.TestCase):
    def test_end_to_end_build(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "web").mkdir()
            (root / "web" / "index.html").write_text("<html>app</html>", encoding="utf-8")
            (root / "web" / "app.js").write_text("console.log('app');", encoding="utf-8")
            (root / "tools" / "templates").mkdir(parents=True)
            (root / "tools" / "templates" / "docs.html").write_text(
                "<html><title>{{TITLE}}</title><nav>{{NAV}}</nav>"
                "<main>{{CONTENT}}</main><footer>{{SITE_TITLE}}</footer></html>",
                encoding="utf-8",
            )
            (root / "docs").mkdir()
            (root / "docs" / "usage.md").write_text(
                "# 使用\n\n[接入](integration.md)\n", encoding="utf-8"
            )
            (root / "docs" / "integration.md").write_text(
                "# 接入\n\n内容。\n", encoding="utf-8"
            )
            (root / "alpha.py").write_text(
                '"""Alpha 工具：演示脚本。"""\n\n'
                "import argparse\n\n"
                "def main(argv=None):\n"
                "    argparse.ArgumentParser().parse_args(argv)\n"
                "    print('alpha')\n"
                "    return 0\n\n"
                "if __name__ == '__main__':\n"
                "    raise SystemExit(main())\n",
                encoding="utf-8",
            )
            (root / "beta.py").write_text(
                "# webui: ignore\nthis is not valid python\n", encoding="utf-8"
            )
            (root / "tools" / "infra.py").write_text(
                "print('not a user script')\n", encoding="utf-8"
            )
            (root / "tests").mkdir()
            (root / "tests" / "test_infra.py").write_text(
                "def test_ok():\n    assert True\n", encoding="utf-8"
            )

            site_dir = root / "_site"
            builder.build_site(
                root,
                site_dir,
                skip_runtime_checks=True,
                report_path=root / "report.json",
                summary_path=root / "summary.md",
            )

            manifest = json.loads((site_dir / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual([item["id"] for item in manifest["scripts"]], ["alpha"])
            self.assertEqual(manifest["scripts"][0]["title"], "Alpha 工具")
            self.assertEqual(manifest["scripts"][0]["summary"], "演示脚本。")
            self.assertTrue((site_dir / "scripts" / "alpha.py").is_file())
            self.assertTrue((site_dir / "usage.html").is_file())
            usage = (site_dir / "usage.html").read_text(encoding="utf-8")
            self.assertIn('href="integration.html"', usage)
            self.assertTrue((site_dir / ".nojekyll").is_file())
            report = json.loads((root / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["failures"], [])

    def test_discover_excludes_infrastructure(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "tools").mkdir()
            (root / "tools" / "tool.py").write_text("print(1)\n", encoding="utf-8")
            (root / "keep.py").write_text('"""Keep：工具。"""\n', encoding="utf-8")
            scripts, errors = builder.discover_scripts(root)
            self.assertEqual([script.id for script in scripts], ["keep"])
            self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
