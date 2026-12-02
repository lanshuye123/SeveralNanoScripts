#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
saed_index.py —— 带轴电子衍射（SAED）二维基矢指标化

流程（对应《显微结构分析》第 9、10 讲）：
  1. 读晶格参数（默认 Si，COD 9008565.cif）；
  2. 列出 |h|,|k|,|l| <= n（默认 6）范围内允许的 dList；
  3. 输入衍射图上量得的 R1、R2、夹角（也可只给 d1、d2）；
  4. 先用 d 匹配候选 (hkl)，再用两矢量夹角核对，得到 (h1k1l1)、(h2k2l2)；
  5. 带轴 [u v w] = (h1 k1 l1) x (h2 k2 l2)，并用 g1+g2 对角点校核。

用法：
  python saed_index.py                       # 打印 dList 后交互粘贴测量值
  python saed_index.py -n 4
  python saed_index.py --cif other.cif
  python saed_index.py --abc 3.615 3.615 3.615 --centering F
  python saed_index.py -r1 5.2083 -r2 5.2083 -a 60
  python saed_index.py < pattern.txt

依赖：仅 Python 标准库。
"""

import argparse
import math
import re
import sys
from pathlib import Path

DEFAULT_CIF = r"C:\Users\lanshuye\NanoTechnology\COD\9008565.cif"

# 元素符号 -> 原子序数（结构因子用）
ELEMENTS = (
    "H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni "
    "Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe "
    "Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg "
    "Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr"
).split()
ZMAP = {s: i + 1 for i, s in enumerate(ELEMENTS)}

# ---------------------------------------------------------------- 向量工具
def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def vmul(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def vnorm(a):
    return math.sqrt(dot(a, a))


# ---------------------------------------------------------------- 晶胞
class Cell:
    """按 a 沿 x、b 在 xy 面内的约定建立直角坐标，再由 a*=bxc/V 得到倒易基矢。"""

    def __init__(self, a, b, c, alpha=90.0, beta=90.0, gamma=90.0):
        self.a, self.b, self.c = a, b, c
        self.alpha, self.beta, self.gamma = alpha, beta, gamma
        ar, br, gr = (math.radians(x) for x in (alpha, beta, gamma))
        ca, cb, cg = math.cos(ar), math.cos(br), math.cos(gr)
        sg = math.sin(gr)
        if abs(sg) < 1e-9:
            raise SystemExit("晶胞角 gamma 不能为 0 或 180 度")
        cz2 = 1.0 - ca * ca - cb * cb - cg * cg + 2.0 * ca * cb * cg
        if cz2 <= 1e-12:
            raise SystemExit("晶格参数不构成合法晶胞（体积为 0）")
        va = (a, 0.0, 0.0)
        vb = (b * cg, b * sg, 0.0)
        vc = (c * cb, c * (ca - cb * cg) / sg, c * math.sqrt(cz2) / sg)
        V = dot(va, cross(vb, vc))
        self.vol = abs(V)
        self.va, self.vb, self.vc = va, vb, vc
        self.astar = vmul(cross(vb, vc), 1.0 / V)
        self.bstar = vmul(cross(vc, va), 1.0 / V)
        self.cstar = vmul(cross(va, vb), 1.0 / V)

    def g(self, h, k, l):
        a1, a2, a3 = self.astar
        b1, b2, b3 = self.bstar
        c1, c2, c3 = self.cstar
        return (h * a1 + k * b1 + l * c1,
                h * a2 + k * b2 + l * c2,
                h * a3 + k * b3 + l * c3)

    def d(self, h, k, l):
        return 1.0 / vnorm(self.g(h, k, l))


# ---------------------------------------------------------------- 极简 CIF 解析
def cif_tokens(text):
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch in " \t\r\n":
            i += 1
        elif ch == "#":
            while i < n and text[i] != "\n":
                i += 1
        elif ch == ";" and (i == 0 or text[i - 1] == "\n"):
            j = text.find("\n;", i)
            if j < 0:
                yield text[i + 1:]
                return
            yield text[i + 1:j]
            i = j + 2
        elif ch in "'\"":
            q, j, buf = ch, i + 1, []
            while j < n:
                if text[j] == q and (j + 1 >= n or text[j + 1] in " \t\r\n"):
                    break
                buf.append(text[j])
                j += 1
            yield "".join(buf)
            i = j + 1
        else:
            j = i
            while j < n and text[j] not in " \t\r\n":
                j += 1
            yield text[i:j]
            i = j


def read_cif(path):
    text = Path(path).read_text(encoding="utf-8", errors="ignore")
    toks = list(cif_tokens(text))
    items, loops = {}, []
    i = 0
    while i < len(toks):
        t = toks[i]
        tl = t.lower()
        if tl == "loop_":
            i += 1
            tags = []
            while i < len(toks) and toks[i].startswith("_"):
                tags.append(toks[i].lower())
                i += 1
            if not tags:
                continue
            vals = []
            while i < len(toks):
                s = toks[i]
                sl = s.lower()
                if s.startswith("_") or sl == "loop_" or sl.startswith("data_"):
                    break
                vals.append(s)
                i += 1
            rows = [vals[j:j + len(tags)]
                    for j in range(0, len(vals), len(tags))
                    if len(vals) - j >= len(tags)]
            loops.append((tags, rows))
        elif t.startswith("_"):
            if i + 1 < len(toks) and not toks[i + 1].startswith("_"):
                items[tl] = toks[i + 1]
                i += 2
            else:
                i += 1
        else:
            i += 1
    return items, loops


def cif_num(s):
    if s is None:
        return None
    m = re.match(r"[-+]?(?:\d+\.?\d*|\.\d+)", s.strip())
    return float(m.group()) if m else None


def elem_of(label):
    m = re.match(r"([A-Za-z]{1,2})", label.strip())
    if not m:
        return ""
    s = m.group(1)
    return s[0].upper() + s[1:].lower()


def hm_centering(hm):
    """从 H-M 符号首字母判断点阵类型。"""
    hm = (hm or "P").strip()
    c = hm[0].upper()
    return {"F": "F", "I": "I", "A": "C", "B": "C", "C": "C", "R": "R"}.get(c, "P")


def build_positions(atoms, ops):
    """把不对称单元原子按对称操作展开，去重后得到晶胞内全部原子。"""
    seen = {}
    for lab, x, y, z in atoms:
        Z = ZMAP.get(elem_of(lab))
        if Z is None:
            print(f"  ! 未识别元素 {lab!r}，结构因子按 Z=1 处理")
            Z = 1
        for op in ops:
            try:
                p = tuple(
                    eval(comp.lower(), {"__builtins__": {}}, {"x": x, "y": y, "z": z}) % 1.0
                    for comp in op.split(",")
                )
            except Exception:
                continue
            key = tuple(round(v, 4) % 1.0 for v in p)
            if key not in seen:
                seen[key] = (key[0], key[1], key[2], Z)
    return list(seen.values())


def sf2(h, k, l, pos):
    """|F(hkl)|^2，忽略占有率和温度因子。"""
    re_, im_ = 0.0, 0.0
    for x, y, z, Z in pos:
        ph = 2.0 * math.pi * (h * x + k * y + l * z)
        re_ += Z * math.cos(ph)
        im_ += Z * math.sin(ph)
    return re_ * re_ + im_ * im_


def allowed_centering(kind):
    kind = (kind or "P").upper()
    if kind == "DIAMOND":
        def ok(h, k, l):
            return (h % 2 == k % 2 == l % 2) and ((h + k + l) % 4 != 2)
    elif kind == "F":
        def ok(h, k, l):
            return h % 2 == k % 2 == l % 2
    elif kind == "I":
        def ok(h, k, l):
            return (h + k + l) % 2 == 0
    elif kind == "C":
        def ok(h, k, l):
            return (h + k) % 2 == 0
    elif kind == "R":           # 六方轴（obverse）设置
        def ok(h, k, l):
            return (-h + k + l) % 3 == 0
    else:                       # P
        def ok(h, k, l):
            return True
    return ok


# ---------------------------------------------------------------- 物相
class Phase:
    def __init__(self, cell, name, note="", allowed=None, f2=None):
        self.cell = cell
        self.name = name
        self.note = note
        self.allowed = allowed
        self.f2 = f2
        self.f2max = None


def phase_from_cif(path):
    items, loops = read_cif(path)

    def need(tag):
        v = cif_num(items.get(tag))
        if v is None:
            raise SystemExit(f"CIF 缺少 {tag}")
        return v

    a, b, c = need("_cell_length_a"), need("_cell_length_b"), need("_cell_length_c")
    al = cif_num(items.get("_cell_angle_alpha")) or 90.0
    be = cif_num(items.get("_cell_angle_beta")) or 90.0
    ga = cif_num(items.get("_cell_angle_gamma")) or 90.0
    cell = Cell(a, b, c, al, be, ga)

    ops = []
    for tags, rows in loops:
        for tag in ("_space_group_symop_operation_xyz", "_symmetry_equiv_pos_as_xyz"):
            if tag in tags:
                j = tags.index(tag)
                ops = [r[j] for r in rows]
                break
        if ops:
            break

    atoms = []
    for tags, rows in loops:
        if "_atom_site_fract_x" in tags:
            ix, iy, iz = (tags.index(t) for t in
                          ("_atom_site_fract_x", "_atom_site_fract_y", "_atom_site_fract_z"))
            ilab = (tags.index("_atom_site_label") if "_atom_site_label" in tags
                    else tags.index("_atom_site_type_symbol"))
            for r in rows:
                x, y, z = cif_num(r[ix]), cif_num(r[iy]), cif_num(r[iz])
                if None not in (x, y, z):
                    atoms.append((r[ilab], x, y, z))

    name = (items.get("_chemical_formula_sum") or
            items.get("_chemical_name_common") or Path(path).stem)
    sg = items.get("_symmetry_space_group_name_h-m", "?")

    if atoms and ops:
        pos = build_positions(atoms, ops)
        f2 = lambda h, k, l: sf2(h, k, l, pos)
        note = f"{len(atoms)} 个独立原子 x {len(ops)} 个对称操作 -> {len(pos)} 个晶胞内原子；|F|^2 判消光"
        return Phase(cell, f"{name}  {sg}", note, f2=f2)

    kind = hm_centering(sg)
    note = f"无原子坐标/对称操作，按 {kind} 点阵消光规律"
    return Phase(cell, f"{name}  {sg}", note, allowed=allowed_centering(kind))


def phase_from_abc(abc, angles, kind):
    cell = Cell(abc[0], abc[1], abc[2], angles[0], angles[1], angles[2])
    note = f"手动晶格参数；按 {kind} 点阵消光规律"
    return Phase(cell, "手动输入晶格", note, allowed=allowed_centering(kind))


# ---------------------------------------------------------------- 枚举与 dList
def enumerate_reflections(phase, n):
    cell = phase.cell
    raw = []
    for h in range(-n, n + 1):
        for k in range(-n, n + 1):
            for l in range(-n, n + 1):
                if h == 0 and k == 0 and l == 0:
                    continue
                g = cell.g(h, k, l)
                d = 1.0 / vnorm(g)
                f2 = phase.f2(h, k, l) if phase.f2 else None
                raw.append((d, h, k, l, f2, g))
    if phase.f2:
        phase.f2max = max(r[4] for r in raw)
        thr = phase.f2max * 1e-6
        phase.allowed = lambda h, k, l: phase.f2(h, k, l) > thr
    recs = [r for r in raw if phase.allowed(r[1], r[2], r[3])]
    recs.sort(key=lambda r: -r[0])
    return recs


def fmt_hkl(hkl):
    return f"({hkl[0]} {hkl[1]} {hkl[2]})"


def pick_rep(items):
    """同 d 的一组 hkl 中挑一个写法好看的（正指数多、指数小）。"""
    return min(items, key=lambda r: (-sum(1 for x in r[1:4] if x > 0),
                                     abs(r[1]) + abs(r[2]) + abs(r[3]),
                                     tuple(-x for x in r[1:4])))


def group_by_d(recs):
    groups = []
    for r in recs:
        if groups and abs(r[0] - groups[-1][0]) / groups[-1][0] < 1e-4:
            groups[-1][1].append(r)
        else:
            groups.append([r[0], [r]])
    return groups


def print_dlist(phase, recs, n, maxd=60):
    groups = group_by_d(recs)
    shown = groups if maxd <= 0 else groups[:maxd]
    print(f"\n== dList：|h|,|k|,|l| <= {n}，共 {len(groups)} 组（d 从大到小）==")
    print("   I/I0 = |F|^2 / |F|^2max（仅运动学强度；无原子数据时为 -）")
    print(f"{'#':>3}  {'d/A':>9}  {'R/nm^-1':>9}  {'(hkl)':<13}{'N':>3}  {'I/I0':>6}")
    for i, (d, items) in enumerate(shown, 1):
        rep = pick_rep(items)
        if phase.f2max:
            istr = f"{rep[4] / phase.f2max:6.2f}"
        else:
            istr = "     -"
        print(f"{i:3d}  {d:9.5f}  {10.0 / d:9.4f}  {fmt_hkl(rep[1:4]):<13}{len(items):3d}  {istr}")
    if len(shown) < len(groups):
        print(f"  ...（仅显示 d 最大的 {len(shown)} 组；--maxd 0 可显示全部）")


# ---------------------------------------------------------------- 测量值输入
NUM = r"([0-9]+(?:\.[0-9]*)?|\.[0-9]+)"
PAT = {
    "R1": re.compile(r"\bR\s*_?1\s*[=:]\s*" + NUM + r"\s*(nm-1|1/nm|a-1|1/a|nm|a)?", re.I),
    "R2": re.compile(r"\bR\s*_?2\s*[=:]\s*" + NUM + r"\s*(nm-1|1/nm|a-1|1/a|nm|a)?", re.I),
    "d1": re.compile(r"\bd\s*_?1\s*[=:]\s*" + NUM + r"\s*(nm|a)?", re.I),
    "d2": re.compile(r"\bd\s*_?2\s*[=:]\s*" + NUM + r"\s*(nm|a)?", re.I),
    "th": re.compile(r"(?:angle|theta|夹角)\s*[=:]?\s*" + NUM + r"\s*(deg|度)?", re.I),
}


def normalize_text(t):
    return (t.replace("Å", "A").replace("å", "A")
             .replace("⁻¹", "-1").replace("°", "deg")
             .replace("，", ",").replace("：", ":").replace("＝", "=")
             .replace("^", ""))


def parse_measure(text):
    t = normalize_text(text)
    out = {}
    for key, pat in PAT.items():
        m = pat.search(t)
        if m:
            out[key] = (float(m.group(1)), (m.group(2) or "").lower())
    return out


def build_measurement(text):
    p = parse_measure(text)
    if not p:
        raise ValueError("没有读到任何测量值")

    def r_val(key):
        if key not in p:
            return None
        v, u = p[key]
        return v * (0.1 if u in ("nm-1", "1/nm", "nm") else 1.0)   # -> 1/A

    def d_val(key):
        if key not in p:
            return None
        v, u = p[key]
        return v * (10.0 if u == "nm" else 1.0)                    # -> A

    R1, R2 = r_val("R1"), r_val("R2")
    d1, d2 = d_val("d1"), d_val("d2")
    if R1 is None and d1 is None:
        raise ValueError("缺少 R1（或 d1）")
    if R2 is None and d2 is None:
        raise ValueError("缺少 R2（或 d2）")
    if "th" not in p:
        raise ValueError("缺少 Angle")
    th = p["th"][0]

    if R1 is None:
        R1 = 1.0 / d1
    if R2 is None:
        R2 = 1.0 / d2
    if d1 is None:
        d1 = 1.0 / R1
    if d2 is None:
        d2 = 1.0 / R2

    for tag, R, d in (("1", R1, d1), ("2", R2, d2)):
        if abs(1.0 / R - d) / d > 0.01:
            print(f"  ! 注意：R{tag} 与 d{tag} 不自洽（1/R={1.0 / R:.5f} A, 给的 d={d:.5f} A），以 R 为准")
    d1, d2 = 1.0 / R1, 1.0 / R2

    return dict(R1=R1, R2=R2, d1=d1, d2=d2, theta=th)


def read_measure_text():
    if not sys.stdin.isatty():
        buf = getattr(sys.stdin, "buffer", None)
        data = buf.read() if buf is not None else sys.stdin.read().encode("utf-8")
        if data and data.strip():
            for enc in ("utf-8-sig", "gbk", "latin-1"):
                try:
                    return data.decode(enc)
                except UnicodeDecodeError:
                    continue
    print("\n请粘贴测量结果（示例：R1= 9.1447 nm-1, d1= 1.0935 A ...），输入空行结束：")
    lines = []
    while True:
        try:
            line = input()
        except EOFError:
            break
        if not line.strip():
            break
        lines.append(line)
    return "\n".join(lines)


# ---------------------------------------------------------------- 匹配
def angle_deg(g1, g2):
    c = dot(g1, g2) / (vnorm(g1) * vnorm(g2))
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def candidates(d, recs, tol):
    return [r for r in recs if abs(r[0] - d) / d <= tol]


def show_candidates(tag, dmeas, recs, tol):
    hits = candidates(dmeas, recs, tol)
    print(f"\n {tag} 候选（d = {dmeas:.5f} A，容差 ±{tol * 100:.1f}%）：")
    if not hits:
        print("   （无）—— 可增大 -n 或 --tol，或检查晶格参数是否选错")
        return
    hits.sort(key=lambda r: (abs(r[0] - dmeas),
                             -(r[4] if r[4] is not None else 0.0)))
    groups = []
    for r in hits:
        if groups and abs(r[0] - groups[-1][0][0]) / r[0] < 1e-4:
            groups[-1].append(r)
        else:
            groups.append([r])
    for grp in groups[:12]:
        rep = pick_rep(grp)
        print(f"   {fmt_hkl(rep[1:4]):<13} d={rep[0]:.5f}  "
              f"Δ={100.0 * (rep[0] - dmeas) / dmeas:+6.2f}%  N={len(grp)}")


def find_matches(c1, c2, d1, d2, theta, tol, atol):
    rows = []
    for a in c1:
        for b in c2:
            if a[1:4] == b[1:4]:
                continue
            e1 = abs(a[0] - d1) / d1
            e2 = abs(b[0] - d2) / d2
            ang = angle_deg(a[5], b[5])
            dth = ang - theta
            u = a[2] * b[3] - a[3] * b[2]
            v = a[3] * b[1] - a[1] * b[3]
            w = a[1] * b[2] - a[2] * b[1]
            if u == 0 and v == 0 and w == 0:
                continue
            score = (e1 + e2 + abs(dth) / max(theta, 5.0)
                     + 1e-4 * (abs(u) + abs(v) + abs(w)))
            rows.append(dict(h1=a[1:4], h2=b[1:4], d1c=a[0], d2c=b[0],
                             e1=e1, e2=e2, ang=ang, dth=dth,
                             u=u, v=v, w=w, score=score,
                             ok=(e1 <= tol and e2 <= tol and abs(dth) <= atol)))
    rows.sort(key=lambda r: r["score"])
    return rows


def reduce_axis(u, v, w):
    g = math.gcd(math.gcd(abs(u), abs(v)), abs(w))
    if g > 1:
        return u // g, v // g, w // g
    return u, v, w


def is_cubic(cell):
    return (abs(cell.a - cell.b) < 1e-6 and abs(cell.b - cell.c) < 1e-6 and
            abs(cell.alpha - 90.0) < 1e-6 and abs(cell.beta - 90.0) < 1e-6 and
            abs(cell.gamma - 90.0) < 1e-6)


def print_matches(matches, top, tol, atol):
    print(f"\n 匹配结果（d 容差 ±{tol * 100:.1f}%，角度容差 ±{atol:.1f}°；按误差排序）：")
    if not matches:
        print("   （没有任何组合，检查输入或增大 -n）")
        return None
    for i, m in enumerate(matches[:top], 1):
        mark = "*" if m["ok"] else " "
        u, v, w = reduce_axis(m["u"], m["v"], m["w"])
        print(f" {i:2d}{mark} r1={fmt_hkl(m['h1'])} d1c={m['d1c']:.5f} "
              f"e1={m['e1'] * 100:+5.2f}%   "
              f"r2={fmt_hkl(m['h2'])} d2c={m['d2c']:.5f} e2={m['e2'] * 100:+5.2f}%")
        print(f"     θcalc={m['ang']:6.2f}°  Δθ={m['dth']:+5.2f}°  ->  "
              f"[u v w] = [{u} {v} {w}]")
    print("   （* = 同时满足两项容差）")
    return next((m for m in matches if m["ok"]), None)


def diagonal_check(phase, best, meas):
    cell = phase.cell
    h3 = tuple(best["h1"][i] + best["h2"][i] for i in range(3))
    if h3 == (0, 0, 0):
        return
    d3 = cell.d(*h3)
    r1, r2, th = meas["R1"], meas["R2"], math.radians(meas["theta"])
    r3 = math.sqrt(r1 * r1 + r2 * r2 + 2.0 * r1 * r2 * math.cos(th))
    d3m = 1.0 / r3
    ok = phase.allowed(*h3)
    print(f"\n 校核：g1+g2 = {fmt_hkl(h3)}，d_calc = {d3:.5f} A，"
          f"1/|r1+r2| = {d3m:.5f} A（Δ={100.0 * (d3 - d3m) / d3m:+.2f}%）")
    print(f"       {fmt_hkl(h3)} 在该结构中{'允许' if ok else '系统消光（可能由二次衍射出现）'}")


# ---------------------------------------------------------------- 主程序
def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    ap = argparse.ArgumentParser(
        description="SAED 二维基矢指标化：dList -> (hkl) -> 带轴 [uvw]")
    ap.add_argument("--cif", default=DEFAULT_CIF, help="CIF 文件（默认 COD 9008565，Si）")
    ap.add_argument("--abc", nargs=3, type=float, metavar=("a", "b", "c"),
                    help="直接给晶格常数（A），忽略 --cif")
    ap.add_argument("--angles", nargs=3, type=float, default=[90.0, 90.0, 90.0],
                    metavar=("alpha", "beta", "gamma"), help="晶胞角（度），默认 90 90 90")
    ap.add_argument("--centering", default="diamond",
                    choices=["P", "I", "F", "C", "R", "diamond", "DIAMOND"],
                    help="配合 --abc 使用的点阵类型（默认 diamond）")
    ap.add_argument("-n", type=int, default=6, help="hkl 枚举上限（默认 6）")
    ap.add_argument("--tol", type=float, default=0.05, help="d 的相对容差（默认 0.05）")
    ap.add_argument("--atol", type=float, default=2.0, help="夹角容差，度（默认 2.0）")
    ap.add_argument("-r1", "--r1", type=float, help="R1")
    ap.add_argument("-r2", "--r2", type=float, help="R2")
    ap.add_argument("-a", "--angle", type=float, help="R1 与 R2 的夹角（度）")
    ap.add_argument("--runit", default="nm-1", choices=["nm-1", "A-1"],
                    help="--r1/--r2 的单位（默认 nm-1）")
    ap.add_argument("--top", type=int, default=8, help="最多列出几条匹配（默认 8）")
    ap.add_argument("--maxd", type=int, default=60,
                    help="dList 最多打印几组（默认 60，0 表示全部）")
    args = ap.parse_args()

    if args.n < 1:
        raise SystemExit("-n 必须 >= 1")

    # 1) 物相
    if args.abc:
        phase = phase_from_abc(args.abc, args.angles, args.centering)
    else:
        p = Path(args.cif)
        if p.exists():
            phase = phase_from_cif(p)
        else:
            print(f"! 找不到 {p}，改用内置 Si 参数（a=5.4307 A，金刚石结构）")
            phase = Phase(Cell(5.4307, 5.4307, 5.4307), "Si（内置）",
                          "内置金刚石消光", allowed=allowed_centering("diamond"))

    c = phase.cell
    print("=" * 74)
    print(f" 物相: {phase.name}")
    print(f" 晶胞: a={c.a:.5f} b={c.b:.5f} c={c.c:.5f} A   "
          f"α={c.alpha:.3f} β={c.beta:.3f} γ={c.gamma:.3f}°   V={c.vol:.4f} A^3")
    print(f" 消光: {phase.note}")
    print("=" * 74)

    # 2) dList
    recs = enumerate_reflections(phase, args.n)
    print_dlist(phase, recs, args.n, args.maxd)

    # 3) 测量值
    if args.r1 is not None or args.r2 is not None or args.angle is not None:
        if args.r1 is None or args.r2 is None or args.angle is None:
            raise SystemExit("--r1、--r2、--angle 必须同时给出")
        f = 0.1 if args.runit == "nm-1" else 1.0
        meas = dict(R1=args.r1 * f, R2=args.r2 * f,
                    d1=1.0 / (args.r1 * f), d2=1.0 / (args.r2 * f),
                    theta=args.angle)
    else:
        text = read_measure_text()
        if not text.strip():
            print("\n没有输入测量值。示例：")
            print("  python saed_index.py -r1 5.2083 -r2 5.2083 -a 60")
            return
        try:
            meas = build_measurement(text)
        except ValueError as e:
            print(f"\n输入解析失败：{e}")
            return

    th = meas["theta"]
    print("\n" + "-" * 74)
    print(f" 测量: R1={meas['R1']:.5f} 1/A ({meas['R1'] * 10:.4f} nm^-1) -> d1={meas['d1']:.5f} A")
    print(f"       R2={meas['R2']:.5f} 1/A ({meas['R2'] * 10:.4f} nm^-1) -> d2={meas['d2']:.5f} A")
    print(f"       夹角 θ={th:.2f}°")
    print("-" * 74)

    # 4) 候选与匹配
    show_candidates("r1", meas["d1"], recs, args.tol)
    show_candidates("r2", meas["d2"], recs, args.tol)
    c1 = candidates(meas["d1"], recs, args.tol)
    c2 = candidates(meas["d2"], recs, args.tol)
    if not c1 or not c2:
        print("\n候选为空：请增大 -n / --tol，或确认晶格参数与样品是否对应。")
        return
    print("\n 注：上面的候选按晶面族列出，具体 hkl 的正负号由夹角匹配确定。")
    matches = find_matches(c1, c2, meas["d1"], meas["d2"], th,
                           args.tol, args.atol)
    best = print_matches(matches, args.top, args.tol, args.atol)

    if best is None:
        print("\n 以上组合均超出容差 —— 该物相可能不对，或测量/相机常数有误。")
        print(" 可先增大 --tol / --atol 看趋势，再回头检查晶格参数和标定。")
        return

    u, v, w = reduce_axis(best["u"], best["v"], best["w"])
    print("\n" + "=" * 74)
    print(f" 采用: r1 = {fmt_hkl(best['h1'])}，r2 = {fmt_hkl(best['h2'])}")
    print(f" 带轴: [u v w] = [{u} {v} {w}]        （等价于 [{-u} {-v} {-w}]）")
    if is_cubic(c):
        fam = sorted((abs(u), abs(v), abs(w)), reverse=True)
        print(f" 晶向族: <{fam[0]} {fam[1]} {fam[2]}>")
    print(" 注: [uvw] 按 r1×r2 的右手关系给出；电镜图像有旋转/镜像时可能与电子束")
    print("     方向差一个符号，[u v w] 与 [-u -v -w] 是同一带轴。")
    print("=" * 74)
    diagonal_check(phase, best, meas)


if __name__ == "__main__":
    main()
