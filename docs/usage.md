# 使用指南

计算台地址：[lanshuye123.github.io/SeveralNanoScripts](https://lanshuye123.github.io/SeveralNanoScripts/)

左侧列出仓库里所有可运行的 Python 脚本。右侧是一个模拟终端：输入命令、运行脚本、回答脚本的提问，和使用本机的 Python 命令行程序一致。

第一次打开需要从 CDN 载入 Pyodide。载入完成后终端会显示 Python 版本和 `$` 提示符。

## 终端

终端接受 shell 形式的命令。最常见的用法是：

```text
$ python cbed.py --demo
```

点左侧脚本或「示例」会把这行命令填进输入框，按 Enter 执行。命令执行期间输入框暂时禁用；脚本结束时返回 `$` 提示符，状态栏给出退出码和用时。

| 操作 | 按键 |
| --- | --- |
| 执行当前行 | Enter |
| 输入框内换行 | Shift+Enter |
| 中断正在运行的脚本 | Ctrl+C |
| 结束标准输入 | Ctrl+D |
| 清空终端 | Ctrl+L，或终端右上角的垃圾桶 |
| 浏览历史命令 | 上下方向键 |

### 回答脚本的提问

脚本调用 `input()` 时，终端直接进入输入状态。脚本的提示显示在输入行左侧，输入答案后按 Enter，提示和答案会一起写回终端。

以 `cbed.py` 的交互模式为例：

```text
$ python cbed.py --interactive --no-plot
加速电压 (kV) [200]: 200
R_B（透射盘到衍射盘距离，单位 nm^-1）: 3.0
暗条纹 ΔR（空格或逗号分隔）: 0.858603 1.49847 2.08732 2.65927 3.22332 3.78301 4.34003
```

`saed_index.py` 不带测量参数时会先打印 dList，再逐行读取测量结果。`saed_cell_reconstruct.py` 不带参数时依次读取两组花样和 TX、TY 四个数。

脚本读取整段标准输入时，终端同样逐行接收；按 Ctrl+D 发送文件结束符。需要结束交互时按 Ctrl+C，脚本收到 `KeyboardInterrupt`。

### 终端命令

| 命令 | 作用 |
| --- | --- |
| `python <脚本> [参数]` | 运行脚本；脚本名会优先在 `/scripts` 中查找 |
| `python` | 进入 Python REPL |
| `ls [目录]` | 列出目录 |
| `cd [目录]` | 切换工作目录，默认从 `/work` 开始 |
| `pwd` | 显示当前目录 |
| `cat <文件>` | 查看文本文件 |
| `mkdir <目录>` | 新建目录 |
| `rm [-r] <路径>` | 删除文件或目录 |
| `mv <源> <目标>` | 移动或改名 |
| `cp <源> <目标>` | 复制 |
| `touch <文件>` | 新建空文件 |
| `echo <文本> [> 文件]` | 打印文本，或写入文件；`>>` 追加 |
| `scripts` | 列出仓库脚本 |
| `mount` | 打开文件系统并挂载本地目录 |
| `mounts` | 列出当前挂载 |
| `unmount <名称>` | 卸载挂载 |
| `sync <名称>` | 把虚拟文件同步到本地目录 |
| `help` | 列出命令 |
| `clear` | 清空终端 |

脚本的工作目录是当前 shell 目录，默认 `/work`。输出文件也写在这里，可以在文件系统里下载。

## Python REPL

在终端输入 `python`，或点终端右上角的「Python REPL」，进入 `>>>` 模式。变量和导入在会话内保留，支持顶层 `await`。按 Ctrl+D 退出。

```python
>>> import cbed
>>> cbed.electron_wavelength_nm(200)
0.002507933...
>>> import saed_index
>>> saed_index.angle_deg((1, 0, 0), (0, 1, 0))
90.0
```

脚本目录已经在 `sys.path` 中，`import cbed` 会导入 `/scripts/cbed.py`。

## 文件系统

点右上角「文件系统」打开。它管理的是一套浏览器内的虚拟文件系统：

| 路径 | 内容 |
| --- | --- |
| `/scripts` | 仓库脚本，只读 |
| `/work` | 当前工作目录，脚本输出默认写在这里 |
| `/mnt` | 用户文件与本地挂载 |
| `/` | 虚拟根目录 |

左侧「位置」快速跳转。右侧是当前目录的条目，可以：

- 打开目录、查看文本文件、下载文件；
- 上传文件到当前目录；
- 新建文件夹、改名、删除；
- 在文本编辑器里修改文件并保存。

`/scripts` 是只读的，脚本改动请回到仓库进行。虚拟文件只在当前页面会话中存在，刷新会清空；需要保留时下载，或放在挂载的本地目录里。

## 挂载本地目录

在文件系统里点「挂载本地目录」，选择一个本机目录。计算台用浏览器的 File System Access API 读取它，把它复制到 `/mnt/名称`，之后脚本可以像普通目录一样访问：

```text
$ python saed_index.py --cif /mnt/我的数据/9008565.cif
```

挂载目录默认读写。修改虚拟副本后，点挂载栏里的「同步到本地」写回磁盘；「重新载入」用本地内容覆盖虚拟副本；「卸载」只移除挂载，不删除本地文件。

同步会写入新增和修改的文件，不会删除本地已存在、但在虚拟副本里被删掉的文件。需要完全对齐时，先在本地整理目录，再重新挂载。

目录挂载依赖 File System Access API，Chrome、Edge 和部分 Chromium 浏览器支持。其他浏览器会显示「导入本地目录」，通过文件选择器复制一份副本到 `/mnt`，不能同步回本地。

单个挂载目录上限 256 MB。上传单个文件上限 64 MB。

## 脚本

### CBED K-M 条纹分析

由透射盘到衍射盘的距离 `R_B` 和一组暗条纹位置 `ΔR` 拟合薄晶体厚度 `t` 与消光距离 `ξ_g`。

| 参数 | 含义 |
| --- | --- |
| `--rb` | 透射盘到衍射盘的距离 |
| `--fringes` | 暗条纹到 `s=0` 的距离，至少两个 |
| `-V` / `--voltage` | 加速电压，单位 kV，默认 200 |
| `--wavelength` | 电子波长，单位 nm，优先于电压 |
| `--unit` | `R_B` 与 `ΔR` 的单位：`1/nm`、`1/A`、`mm`、`px` |
| `--camera-length` | 相机长度，`--unit mm` 时使用 |
| `--scale` | 像素标定，`--unit px` 时使用 |
| `--direction` | 条纹编号方向：`in` 或 `out` |
| `--n1` | 手动指定起始级数 |
| `--json` / `--csv` | 导出结果文件 |
| `--no-plot` | 不打印拟合图 |
| `--interactive` | 强制逐项询问 |

内置演示：

```text
$ python cbed.py --demo
```

200 kV、`R_B=3 nm^-1`、七条暗条纹的演示应给出 `t=242.00 nm`、`ξ_g=194.00 nm`。

### SAED 二维基矢指标化

用两个衍射斑的 `R1`、`R2` 与夹角 `θ`，结合晶格参数，解出 `(h1 k1 l1)`、`(h2 k2 l2)` 和带轴 `[u v w]`。

| 参数 | 含义 |
| --- | --- |
| `-r1` / `-r2` | 两个衍射斑的 `R` 值 |
| `-a` / `--angle` | 两个 `R` 的夹角，单位度 |
| `--runit` | `R` 的单位：`nm-1` 或 `A-1` |
| `--cif` | CIF 文件路径 |
| `--abc` | 直接用三个晶格常数，单位 Å |
| `--angles` | 晶胞角，默认 `90 90 90` |
| `--centering` | 点阵类型：`P`、`I`、`F`、`C`、`R`、`diamond` |
| `-n` | `hkl` 枚举上限，默认 6 |
| `--tol` / `--atol` | `d` 的相对容差与角度容差 |
| `--top` | 最多列出多少条匹配 |

默认 CIF 不存在时，脚本使用内置的 Si 参数。硅的演示命令：

```text
$ python saed_index.py -r1 5.2083 -r2 5.2083 -a 60
```

应给出带轴 `[1 -1 -1]`。

其他物相可以挂载数据目录后用 `--cif /mnt/名称/文件.cif`，或直接给晶格常数：

```text
$ python saed_index.py --abc 3.615 3.615 3.615 --centering F
```

### 三维晶胞重构

由两张带轴 SAED 花样的倒易面几何重建三维晶胞，输出正空间初基胞的 `a`、`b`、`c`、`α`、`β`、`γ`。

| 参数 | 含义 |
| --- | --- |
| `--p1` / `--p2` | 两张花样的测量值文本 |
| `-f` / `--file` | 测量值文件 |
| `--tilt` | 倾转角，单位度 |
| `--tx1` `--ty1` `--tx2` `--ty2` | 由倾转台角度计算倾转角 |
| `--swap2` | 交换第二张花样的 OA/OC 对应 |
| `--no-correct` | 关闭 OA 偏差校正 |
| `--direct` | 输出直接反演的初基胞 |

演示与自检：

```text
$ python saed_cell_reconstruct.py --demo
```

```text
$ python saed_cell_reconstruct.py --selftest
```

## 浏览器要求

完整终端需要 `SharedArrayBuffer`，页面必须处于跨源隔离状态。计算台用一个很小的 Service Worker 给同源响应加上 COOP/COEP 头，第一次打开会自动刷新一次。Chrome、Edge 以及支持 File System Access API 的 Chromium 浏览器能使用全部功能。

Firefox、Safari 或禁用了 Service Worker 的环境仍能载入 Pyodide 和运行不需要交互输入的命令，但脚本 `input()` 不可用；本地目录只能导入副本。页面会给出提示。

## 排查

**第一次打开刷新了一次。** Service Worker 正在启用跨源隔离，用于终端的 `SharedArrayBuffer`。刷新后正常。

**终端无法进入输入状态。** 检查浏览器是否支持 Service Worker 和 `SharedArrayBuffer`；使用 Chrome 或 Edge，并通过 HTTPS 或 localhost 打开。

**Pyodide 一直停在载入。** 页面需要从 `cdn.jsdelivr.net` 载入 Pyodide。检查网络或代理，然后点侧栏底部的「重试」。

**脚本提示缺少参数。** 非交互运行时参数必须给全。用「示例」里的完整命令，或直接运行 `python 脚本.py --interactive`。

**找不到 CIF。** 挂载本地目录后用 `/mnt/...` 路径，或上传到 `/work`，也可以用 `--abc` 直接给晶格常数。

**脚本导入第三方包失败。** 计算台会按 import 自动加载 Pyodide 自带的包。不在自带列表里的包无法直接导入，接入方式见[接入指南](integration.md)。

**输出文件没有出现。** 检查当前目录。`cbed.py` 需要显式给 `--json` 或 `--csv`；输出写在脚本运行的目录，默认 `/work`。

**刷新后文件不见了。** `/scripts` 以外的虚拟文件只存在于当前页面会话。需要保留时下载，或挂载本地目录并同步。
