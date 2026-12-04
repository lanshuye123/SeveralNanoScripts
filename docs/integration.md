# 接入计算台

计算台的脚本列表来自仓库扫描，不来自手工维护的清单。把一个 `.py` 文件放进仓库，推送到 `master`，下一次构建就会把它加入侧栏。构建同时执行语法检查和脚本自带的演示、自检，页面、清单和文档一起更新。

## 扫描规则

构建脚本从仓库根目录递归查找 `.py` 文件，跳过以下位置：

```text
.git  .github  .tmp  _site  docs  node_modules  tests  tools  web
__pycache__  .venv  venv  .mypy_cache  .pytest_cache
```

同时跳过 `__init__.py`、`__main__.py`、`conftest.py`、`setup.py`、`noxfile.py`、`sitecustomize.py` 和以点开头的文件。

被扫描到的脚本会复制到站点的 `scripts/` 目录，源码路径保持不变。运行环境把它们安装到虚拟文件系统的 `/scripts`，子目录结构也保留。

## 脚本约定

### 模块文档

模块第一条 docstring 决定侧栏标题和摘要。推荐两种写法：

```python
"""晶面间距计算：由带轴花样求面间距。"""
```

```python
"""lattice_spacing.py —— 由带轴花样求晶面间距

这里的后续段落会进入帮助对话框，并在脚本没有 argparse 帮助时顶替帮助文本。
"""
```

第一行用 `文件名.py —— 标题` 时会自动去掉文件名前缀。标题里带冒号时，冒号前作为标题，冒号后作为摘要。

### 命令行

用 `argparse` 定义参数。构建会执行 `--help`，把输出存进清单，界面上的「帮助」直接展示这份文本。

```python
import argparse


def build_parser():
    parser = argparse.ArgumentParser(description="计算晶面间距")
    parser.add_argument("--d", type=float, nargs="+", help="面间距，单位 Å")
    return parser
```

### 主入口

保留主入口守卫，模块被 REPL 导入时不要执行分析：

```python
def main(argv=None):
    args = build_parser().parse_args(argv)
    ...
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

`main` 返回整数退出码。`raise SystemExit(main())` 会被终端捕获，退出码显示在状态栏。调用 `sys.exit()` 也可以。

### 演示与自检

给出 `--demo` 的脚本必须能在没有输入、没有外部文件的情况下跑通。构建会执行它，非零退出会阻断发布。

```python
parser.add_argument("--demo", action="store_true", help="运行内置演示")
```

```python
parser.add_argument("--selftest", action="store_true", help="运行内部自检")
```

`--selftest` 同样会被执行，适合放数值校验。两项检查都在 CPython 3.12 下运行，超时 60 秒。

### 终端与标准输入

浏览器里的脚本运行在一个模拟终端中。`sys.stdin.isatty()` 为真，`input()` 会阻塞，终端把提示符显示在输入行左侧，用户回答后继续。

```python
raw = input("R1（1/A）: ")
```

也可以读取整段标准输入。终端逐行接收，Ctrl+D 结束：

```python
import sys

text = sys.stdin.read()
```

不要在导入时调用 `input()`，也不要把交互流程放在模块顶层。终端输入依赖主线程和 Pyodide 工作线程之间的同步通道，脚本在等待输入时不能做其他事情。

### 工作目录与文件

脚本的工作目录是终端当前目录，默认 `/work`。用相对路径写输出文件，用户可以在文件系统里下载。读取用户文件时接受参数里的绝对路径，例如 `/mnt/data/9008565.cif`。

虚拟文件系统的位置：

| 路径 | 用途 |
| --- | --- |
| `/scripts` | 仓库脚本，只读 |
| `/work` | 默认工作目录 |
| `/mnt` | 用户文件与本地挂载 |

不要写死本机路径。需要默认文件时，在文件不存在时回退到内置参数或给出明确错误。

### 依赖

只使用 Python 标准库最稳妥。Pyodide 自带的第三方包会在运行前按脚本的 import 自动加载，例如 `numpy`、`scipy`、`matplotlib`、`pandas`。

本地同级模块会随脚本一起复制，并加入 `sys.path`，不会登记为第三方依赖。

纯 Python 但不在 Pyodide 自带列表里的包不会自动安装。需要时可以在 `web/bootstrap.py` 里用 `micropip` 安装，或把 wheel 放进站点；不要把联网安装写进被扫描的脚本。

## 可选元数据

在脚本前 80 行写注释可以覆盖自动结果。

| 标记 | 作用 |
| --- | --- |
| `# webui: title=标题` | 覆盖侧栏标题 |
| `# webui: summary=一句话` | 覆盖摘要 |
| `# webui: tags=衍射, 晶体` | 增加搜索标签 |
| `# webui: order=1` | 调整排序，数字小的在前 |
| `# webui: ignore` | 不进入计算台 |
| `# webui: skip-checks` | 不执行演示与自检，只做语法检查 |

示例：

```python
# webui: title=CBED 条纹拟合
# webui: summary=由暗条纹位置求厚度与消光距离
# webui: tags=CBED, 厚度, 消光距离
# webui: order=1
```

## 最小脚本

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Lattice spacing：由衍射斑距离求晶面间距。

用法：
    python lattice_spacing.py --r 2.5
    python lattice_spacing.py --demo
"""

from __future__ import annotations

import argparse


def spacing(r_inv_nm: float) -> float:
    return 1.0 / r_inv_nm


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="由 R 求 d")
    parser.add_argument("--r", type=float, nargs="+", help="R，单位 nm^-1")
    parser.add_argument("--demo", action="store_true", help="运行内置演示")
    args = parser.parse_args(argv)

    values = [2.5, 5.0] if args.demo or not args.r else args.r
    for value in values:
        print(f"R={value:.4f} nm^-1  d={spacing(value):.4f} nm")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

推送到 `master` 后，脚本会出现在侧栏，终端里可以运行：

```text
$ python lattice_spacing.py --demo
```

## 运行时结构

页面只负责界面，Python 在 Web Worker 里执行：

```text
index.html
  └─ app.js
       ├─ terminal.js        终端输出、提示符、行编辑
       ├─ fs-manager.js      虚拟文件系统与本地挂载
       └─ runtime.js         主线程到 Worker 的 RPC
            └─ worker.js      Pyodide、文件系统、脚本执行
                 └─ bootstrap.py
```

终端输入使用 `SharedArrayBuffer`：Worker 在 `input()` 处阻塞，页面把用户输入写入共享内存，再唤醒 Worker。`SharedArrayBuffer` 要求页面跨源隔离，`coi-serviceworker.js` 给同源响应补上 `Cross-Origin-Opener-Policy: same-origin` 和 `Cross-Origin-Embedder-Policy: require-corp`。页面首次打开会在 Service Worker 控制后刷新一次。

不支持 `SharedArrayBuffer` 的环境仍可载入 Pyodide 并运行非交互命令，`input()` 会立即收到 EOF。终端会显示提示。

Pyodide 版本固定在 `tools/build_site.py` 的 `PYODIDE_VERSION`。升级时同时更新版本号，跑一遍本地预览，再推送。

## 模拟终端

终端实现的是一个小型 shell，不是完整的 POSIX shell。命令在 `app.js` 中分发：

- `python <脚本> [参数]` 运行脚本。脚本名优先在 `/scripts` 查找，也接受 `/work`、`/mnt` 下的路径。
- `python` 进入 Python REPL，`>>>` 提示符，支持顶层 `await`，`Ctrl+D` 退出。
- `ls`、`cd`、`pwd`、`cat`、`mkdir`、`rm`、`mv`、`cp`、`touch`、`echo` 操作虚拟文件系统。
- `mount`、`mounts`、`unmount`、`sync` 管理本地挂载。
- `scripts` 列出仓库脚本，`help` 列出命令，`clear` 清空终端。

脚本运行时，终端把标准输出与标准错误写入同一块日志，标准错误用红色显示。脚本退出后显示退出码与用时。

## 文件系统与本地挂载

虚拟文件系统存在于 Pyodide 的 MEMFS，位于 Worker 内。页面通过 RPC 做列表、读取、写入、改名、删除和目录复制。`/scripts` 在 Worker 侧强制只读。

本地目录通过 File System Access API 挂载：

1. 文件系统工具栏点「挂载本地目录」，选择目录。
2. 页面递归读取目录，复制到 `/mnt/名称`。
3. 写操作先落在虚拟副本。挂载栏的「同步到本地」把虚拟副本写回目录。
4. 「重新载入」用本地内容覆盖虚拟副本；「卸载」移除挂载，不删除本地文件。

同步只创建和覆盖文件，不删除本地已有但虚拟副本中已删除的文件。目录上限 256 MB。浏览器不支持目录选择时，退化为导入副本，不提供同步。

挂载只在当前页面会话中存在，刷新后需要重新选择目录。本地文件本身不受影响。

## 构建链路

`.github/workflows/pages.yml` 在推送、拉取请求和手动触发时运行：

1. 检出仓库，安装 `requirements.txt`（存在时）。
2. 运行 `tests/` 下的单元测试。
3. 运行 `tools/build_site.py`：扫描、校验、生成清单、复制脚本、渲染文档。
4. 把构建摘要写入 Actions 的运行摘要。
5. 上传 `build-report.json` 作为构建产物。
6. 推送 `master` 时上传 Pages 制品并部署。

质量门槛：

| 检查 | 结果 |
| --- | --- |
| 语法错误 | 阻断发布 |
| `--demo` 非零退出或超时 | 阻断发布 |
| `--selftest` 非零退出或超时 | 阻断发布 |
| `--help` 非零退出 | 警告，脚本仍会发布 |
| 没有任何脚本 | 阻断发布 |
| 运行时检查关闭 | 只做语法检查 |

构建产物 `_site/` 不进入版本库。清单 `manifest.json` 包含站点信息、脚本标题、摘要、参数示例、帮助文本、检查结果和源码哈希。页面和 Worker 都用这份清单和复制后的脚本源码。

## 本地预览

需要 Python 3.10 或更新版本。

```bash
python3 tools/build_site.py --site-dir _site
python3 -m http.server 8000 --directory _site
```

打开 `http://localhost:8000/`。localhost 属于安全上下文，Service Worker 和 `SharedArrayBuffer` 可以工作。

只改界面、不想执行脚本检查时：

```bash
python3 tools/build_site.py --site-dir _site --no-runtime-checks
```

运行单元测试：

```bash
python3 -m unittest discover -s tests -v
```

## 发布

仓库的 Pages 来源设为 GitHub Actions：

```text
Settings → Pages → Build and deployment → Source: GitHub Actions
```

工作流请求 `contents: read`、`pages: write`、`id-token: write`。`configure-pages` 带 `enablement: true`，仓库尚未启用 Pages 时会尝试启用。组织策略禁止自动启用时，先手工设置来源，再重新运行工作流。

站点使用相对路径，因此可以直接部署在 `https://账户.github.io/仓库名/` 或自定义域名的项目路径下，不需要配置 base path。本项目当前地址是 `https://blog.jamaccao.cn/SeveralNanoScripts/`。

GitHub Pages 不能自定义响应头，跨源隔离靠 `coi-serviceworker.js` 注入。HTTPS 是 Service Worker 的前提，GitHub Pages 默认满足。升级站点后 Service Worker 会更新；如果页面看起来仍是旧版本，强制刷新一次。

## 目录

```text
.
├── .github/workflows/pages.yml   构建与发布
├── tools/build_site.py           扫描、校验、生成站点
├── tools/templates/docs.html     文档页模板
├── web/
│   ├── index.html                计算台页面
│   ├── app.js                    界面、shell 与脚本调度
│   ├── terminal.js               终端组件
│   ├── fs-manager.js             文件系统与本地挂载
│   ├── runtime.js                Worker RPC 与共享内存
│   ├── worker.js                 Pyodide 运行时
│   ├── bootstrap.py              浏览器端 Python 侧
│   ├── coi-serviceworker.js      COOP/COEP Service Worker
│   ├── styles.css                计算台样式
│   ├── tokens.css                主题变量
│   ├── docs.css                  文档样式
│   ├── docs.js                   文档页主题
│   └── favicon.svg
├── docs/
│   ├── usage.md                  使用指南
│   └── integration.md            本文
├── tests/test_build_site.py      构建脚本测试
└── *.py                          被扫描的计算脚本
```

## 修改界面

界面文案和布局在 `web/index.html`、`web/app.js`、`web/terminal.js`、`web/styles.css`。主题色与明暗变量在 `web/tokens.css`。文件系统界面在 `web/fs-manager.js`。文档页由 `docs/*.md` 经 `tools/build_site.py` 渲染，模板在 `tools/templates/docs.html`。

修改脚本扫描规则时，同时检查 `tests/test_build_site.py` 里的排除规则测试。

## 排错

**新脚本没有出现。** 检查路径是否落在排除目录，文件是否以点开头，是否写了 `# webui: ignore`。再确认工作流扫描到了这次推送。

**构建被演示检查阻断。** 在本地执行 `python3 脚本.py --demo`，看退出码和标准错误。需要跳过检查时加 `# webui: skip-checks`，并确认这是有意的。

**页面没有跨源隔离。** 确认使用的是 HTTPS 或 localhost，Service Worker 已注册，且浏览器没有禁用第三方存储。第一次打开允许自动刷新一次。

**终端里的 `input()` 立刻结束。** 说明 `SharedArrayBuffer` 不可用。换 Chrome 或 Edge，或检查 Service Worker 是否被拦截。

**浏览器里提示依赖加载失败。** 确认包属于 Pyodide 自带列表，或按上面的依赖一节补充安装步骤。构建检查跑在 CPython 上，浏览器运行在 Pyodide 上，两边的可用包不完全相同。

**挂载目录不能同步。** 挂载时选择读写权限；浏览器在同步时会再次请求权限。也可以卸载后重新挂载。

**页面显示旧内容。** GitHub Pages 和工作流有缓存。确认部署任务成功，Service Worker 更新后强制刷新一次。
