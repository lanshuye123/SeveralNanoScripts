# SeveralNanoScripts

浏览器里的电子衍射计算台：[lanshuye123.github.io/SeveralNanoScripts](https://lanshuye123.github.io/SeveralNanoScripts/)

左侧选脚本，右侧是模拟终端。脚本由 GitHub Actions 自动扫描，Pyodide 在浏览器里的 Worker 中执行 Python，GitHub Pages 发布页面。终端支持交互输入、Python REPL，以及文件系统和本地目录挂载。

[![构建并发布计算台](https://github.com/lanshuye123/SeveralNanoScripts/actions/workflows/pages.yml/badge.svg?branch=master)](https://github.com/lanshuye123/SeveralNanoScripts/actions/workflows/pages.yml)

## 脚本

| 脚本 | 用途 |
| --- | --- |
| `cbed.py` | CBED K-M 条纹分析，求薄晶体厚度与消光距离 |
| `saed_index.py` | SAED 二维基矢指标化，求 `(hkl)` 与带轴 `[uvw]` |
| `saed_cell_reconstruct.py` | 由两张带轴 SAED 花样重构三维晶胞 |

三个脚本只依赖 Python 标准库，可以直接在计算台的终端里运行，也可以在本机命令行运行。

## 工作方式

```text
push / PR
   │
   ▼
GitHub Actions
   ├─ 单元测试
   ├─ 扫描 .py，读取文档、参数、示例
   ├─ 执行 --help / --demo / --selftest
   ├─ 生成 manifest.json、脚本副本与文档页
   └─ 上传 GitHub Pages
          │
          ▼
浏览器：Pyodide Worker + 模拟终端
   ├─ /scripts  仓库脚本
   ├─ /work     当前工作目录
   └─ /mnt      用户文件与本地挂载
```

新增 `.py` 文件并推送到 `master`，侧栏、清单、帮助和示例会一起更新。构建会在发布前检查语法、演示与自检。

## 本地运行

需要 Python 3.10 或更新版本。

```bash
python3 -m unittest discover -s tests -v
python3 tools/build_site.py --site-dir _site
python3 -m http.server 8000 --directory _site
```

打开 `http://localhost:8000/`。只改界面时可以给构建加 `--no-runtime-checks`，跳过脚本演示与自检。

## 文档

- [使用指南](docs/usage.md)：终端、交互输入、Python REPL、文件系统与本地目录挂载。
- [接入指南](docs/integration.md)：新增脚本的约定、自动扫描规则、运行时结构、构建链路与发布配置。

## 目录

```text
.github/workflows/pages.yml   测试、扫描、构建、发布
tools/build_site.py           扫描脚本并生成站点
web/                          终端、文件系统、Pyodide Worker 与样式
docs/                         使用指南与接入指南
tests/                        构建脚本测试
*.py                          被扫描的计算脚本
```

完整终端需要支持 `SharedArrayBuffer` 的浏览器。页面会注册一个 Service Worker 启用跨源隔离；Chrome、Edge 可用全部功能，其他浏览器退化为非交互运行与目录导入副本。
