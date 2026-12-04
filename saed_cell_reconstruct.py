#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
saed_cell_reconstruct.py —— 由两张带轴 SAED 花样重构三维晶胞

两张带轴电子衍射的倒易面交于一列重位衍射点 OA。P1 面内取 OA、OB，夹角 gamma；
P2 面内取 OA、OC，夹角 beta；两个倒易面的二面角为倾转角 theta。

过 B、C 向 OA 作垂线，垂足为 F、D：

    OF = OB cos(gamma)          BF = OB sin(gamma)
    OD = OC cos(beta)           CD = OC sin(beta)
    DF = |OF - OD|
    CE^2 = BF^2 + CD^2 - 2 BF CD cos(theta)
    BC^2 = DF^2 + CE^2
    cos(alpha*) = (OB^2 + OC^2 - BC^2) / (2 OB OC)

得到倒易初基胞 (a*, b*, c*, alpha*, beta*, gamma*)；对倒易度规求逆，
得到正空间初基胞 (a, b, c, alpha, beta, gamma)。

用法
----
    python saed_cell_reconstruct.py                  # 逐项交互输入
    python saed_cell_reconstruct.py -f measure.txt   # 从文件读
    python saed_cell_reconstruct.py --p1 "..." --p2 "..." --tx1 -7.32 --ty1 4.85 --tx2 -0.25 --ty2 1.21
    python saed_cell_reconstruct.py --demo
    python saed_cell_reconstruct.py --selftest

输入
----
交互输入依次询问：

    第一组   粘贴 R1、R2、Angle 三行
    第二组   粘贴 R1、R2、Angle 三行
    TX, TY   一行四个数：TX1 TY1 TX2 TY2

theta 是面内角。倾转角由 TX/TY 得到：

    cos(theta) = cos(TY2 - TY1) cos(TX1) cos(TX2) + sin(TX1) sin(TX2)

也可以直接用 Tilt= 给出倾转角。R 缺省单位 nm^-1，角度单位 deg。

批量输入时两张花样各一段，段与段之间空一行：

    R1= 6.1137 nm-1,  d1= 1.6357 A
    R2= 8.1338 nm-1,  d2= 1.2294 A
    theta= 78.54 deg

    R1= 6.2027 nm-1,  d1= 1.6122 A
    R2= 5.3464 nm-1,  d2= 1.8704 A
    theta= 89.51 deg

    TX1= -7.32 deg, TY1= 4.85 deg, TX2= -0.25 deg, TY2= 1.21 deg

第二张花样中与第一张共用的 OA 可以写成 R1，也可以写成 R2，程序按 d 值自动对应。
也接受 OA= / OB= / OC= 标注（单位同 R）。

输出
----
    a=..., b=..., c=..., alpha=..., beta=..., gamma=...
    a b c alpha beta gamma

默认给出棱长最短的等价约化胞；加 --direct 给出倒易胞直接反演的初基胞。

依赖：仅 Python 标准库。
"""

import argparse
import itertools
import math
import re
import sys

DEG = math.pi / 180.0
W = 68

DEMO = """\
R1= 5.1240 nm-1, d1= 1.9517 A
R2= 5.2140 nm-1, d2= 1.9179 A
Angle= 59.83 deg

R1= 7.6887 nm-1, d1= 1.3006 A
R2= 5.0772 nm-1, d2= 1.9696 A
Angle= 71.90 deg

Tilt= 7.94731 deg
"""

NUM = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"
_KEY = re.compile(
    r"(?<![A-Za-z])"
    r"(R\s*_?\s*[12]|d\s*_?\s*[12]|TX\s*_?\s*[12]|TY\s*_?\s*[12]|"
    r"OA|OB|OC|angle|gamma|beta|tilt\s*angle|tilt|theta|θ|二面角|倾转角|夹角)"
    r"\s*[=:]\s*(" + NUM + r")\s*([A-Za-z°/\-0-9^]*)",
    re.I,
)
_MARKER = re.compile(r"\s*(?:P|图|pattern|花样|衍射图)\s*[12]\s*[:：]?\s*", re.I)


# ---------------------------------------------------------------- 输入解析
def normalize(text):
    return (text.replace("Å", "A").replace("å", "A")
            .replace("⁻¹", "-1")
            .replace("°", " deg ")
            .replace("，", ",").replace("：", ":").replace("＝", "=")
            .replace("　", " "))


def canon_key(key):
    key = key.lower().replace(" ", "").replace("_", "")
    if key in ("r1", "r2", "d1", "d2", "tx1", "ty1", "tx2", "ty2"):
        return key.upper()
    if key in ("oa", "ob", "oc"):
        return key.upper()
    if key in ("angle", "gamma", "beta", "theta", "θ", "夹角"):
        return "angle"
    return "tilt"


def iter_tokens(text):
    for line in text.splitlines():
        if _MARKER.fullmatch(line):
            yield None
            continue
        for m in _KEY.finditer(line):
            yield canon_key(m.group(1)), float(m.group(2)), (m.group(3) or "").strip()


def parse_records(text):
    records, current = [], {}
    for item in iter_tokens(normalize(text)):
        if item is None:
            if current:
                records.append(current)
                current = {}
            continue
        key, value, unit = item
        if key in ("R1", "R2", "OA", "OB", "OC"):
            u = unit.lower().replace("^", "").replace(" ", "")
            if u in ("", "nm-1", "1/nm", "nm"):
                value *= 0.1
        elif key in ("d1", "d2"):
            if unit.lower() == "nm":
                value *= 10.0
        if key in ("R1", "OA", "d1") and key in current:
            records.append(current)
            current = {}
        if key in current:
            continue
        current[key] = value
    if current:
        records.append(current)
    return records


def has_vector(rec):
    return any(k in rec for k in ("R1", "R2", "d1", "d2", "OA", "OB", "OC"))


def expand_lengths(rec):
    out = dict(rec)
    for i in ("1", "2"):
        r, d = out.get("R" + i), out.get("d" + i)
        if r is None and d is not None:
            out["R" + i] = 1.0 / d
        if d is None and r is not None:
            out["d" + i] = 1.0 / r
        elif r is not None and d is not None and d > 0:
            if abs(1.0 / r - d) / d > 0.01:
                print(f"警告：R{i} 与 d{i} 不一致，以 R 为准。", file=sys.stderr)
    return out


# ---------------------------------------------------------------- 数学工具
def clamp(x, lo=-1.0, hi=1.0):
    return lo if x < lo else hi if x > hi else x


def tilt_from_tx_ty(tx1, ty1, tx2, ty2):
    """双倾样品台：由 TX、TY 求两张花样的带轴夹角。"""
    a, b = tx1 * DEG, tx2 * DEG
    c = (math.cos((ty2 - ty1) * DEG) * math.cos(a) * math.cos(b)
         + math.sin(a) * math.sin(b))
    return math.degrees(math.acos(clamp(c)))


def inv3(m):
    a, b, c = m[0]
    d, e, f = m[1]
    g, h, i = m[2]
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    if abs(det) < 1e-18:
        raise ValueError("倒易胞退化")
    return [[(e * i - f * h) / det, (c * h - b * i) / det, (b * f - c * e) / det],
            [(f * g - d * i) / det, (a * i - c * g) / det, (c * d - a * f) / det],
            [(d * h - e * g) / det, (b * g - a * h) / det, (a * e - b * d) / det]], det


def metric(a, b, c, alpha, beta, gamma):
    ca = math.cos(alpha * DEG)
    cb = math.cos(beta * DEG)
    cg = math.cos(gamma * DEG)
    return [[a * a, a * b * cg, a * c * cb],
            [a * b * cg, b * b, b * c * ca],
            [a * c * cb, b * c * ca, c * c]]


def params_from_metric(g):
    a = math.sqrt(max(g[0][0], 0.0))
    b = math.sqrt(max(g[1][1], 0.0))
    c = math.sqrt(max(g[2][2], 0.0))
    alpha = math.degrees(math.acos(clamp(g[1][2] / (b * c))))
    beta = math.degrees(math.acos(clamp(g[0][2] / (a * c))))
    gamma = math.degrees(math.acos(clamp(g[0][1] / (a * b))))
    return a, b, c, alpha, beta, gamma


def cell_matrix(a, b, c, alpha, beta, gamma):
    ca = math.cos(alpha * DEG)
    cb = math.cos(beta * DEG)
    cg = math.cos(gamma * DEG)
    sg = math.sin(gamma * DEG)
    va = (a, 0.0, 0.0)
    vb = (b * cg, b * sg, 0.0)
    cx = c * cb
    cy = c * (ca - cb * cg) / sg
    cz = math.sqrt(max(c * c - cx * cx - cy * cy, 0.0))
    return [va, vb, (cx, cy, cz)]


def det3(m):
    return (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
            - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
            + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))


def vlen(v):
    return math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])


def params_from_vectors(vs):
    lens = [vlen(v) for v in vs]
    dot = lambda u, v: u[0] * v[0] + u[1] * v[1] + u[2] * v[2]
    alpha = math.degrees(math.acos(clamp(dot(vs[1], vs[2]) / (lens[1] * lens[2]))))
    beta = math.degrees(math.acos(clamp(dot(vs[0], vs[2]) / (lens[0] * lens[2]))))
    gamma = math.degrees(math.acos(clamp(dot(vs[0], vs[1]) / (lens[0] * lens[1]))))
    return lens[0], lens[1], lens[2], alpha, beta, gamma


def volume_from_params(a, b, c, alpha, beta, gamma):
    ca = math.cos(alpha * DEG)
    cb = math.cos(beta * DEG)
    cg = math.cos(gamma * DEG)
    return a * b * c * math.sqrt(max(
        1.0 - ca * ca - cb * cb - cg * cg + 2.0 * ca * cb * cg, 0.0))


def reduced_cell(params):
    """枚举短格矢，取棱长最短的等价初基胞。"""
    a, b, c, alpha, beta, gamma = params
    basis = cell_matrix(a, b, c, alpha, beta, gamma)
    volume = abs(det3(basis))
    tol = 1e-6 * volume

    for limit in (2, 3):
        vectors = []
        for n in itertools.product(range(-limit, limit + 1), repeat=3):
            if n == (0, 0, 0):
                continue
            v = tuple(sum(n[k] * basis[k][j] for k in range(3)) for j in range(3))
            vectors.append((vlen(v), n, v))
        vectors.sort(key=lambda t: t[0])

        best_key, best_params = None, None
        for i in range(len(vectors) - 2):
            for j in range(i + 1, len(vectors) - 1):
                for k in range(j + 1, len(vectors)):
                    t = [vectors[i], vectors[j], vectors[k]]
                    if abs(abs(det3([x[2] for x in t])) - volume) > tol:
                        continue
                    t.sort(key=lambda x: (round(x[0], 6), x[1]))
                    if det3([x[2] for x in t]) < 0:
                        t[2] = (t[2][0], t[2][1], tuple(-x for x in t[2][2]))
                    p = params_from_vectors([x[2] for x in t])
                    key = tuple(round(x, 4) for x in p)
                    if best_key is None or key < best_key:
                        best_key, best_params = key, p
        if best_params is not None:
            return best_params
    raise ValueError("未找到约化胞")


def reconstruct(a1, a2, b, c2, beta, gamma, theta, correct=True):
    """返回倒易胞与正空间胞参数；长度单位与输入一致（A^-1 / A）。"""
    if not (0.0 < theta < 180.0):
        raise ValueError("倾转角应在 0 到 180 度之间")
    if not (0.0 < beta < 180.0 and 0.0 < gamma < 180.0):
        raise ValueError("面内角应在 0 到 180 度之间")

    a_star = 0.5 * (a1 + a2) if correct else a1
    c_star = c2 + abs(a2 - a_star) if correct else c2
    b_star = b

    th = theta * DEG
    bt = beta * DEG
    gm = gamma * DEG

    of = b_star * math.cos(gm)
    bf = b_star * math.sin(gm)
    od = c_star * math.cos(bt)
    cd = c_star * math.sin(bt)
    df = abs(of - od)
    ce = math.sqrt(max(bf * bf + cd * cd - 2.0 * bf * cd * math.cos(th), 0.0))
    bc = math.hypot(df, ce)

    cos_alpha = (b_star * b_star + c_star * c_star - bc * bc) / (2.0 * b_star * c_star)
    alpha_star = math.degrees(math.acos(clamp(cos_alpha)))

    g_star = metric(a_star, b_star, c_star, alpha_star, beta, gamma)
    g_real, det = inv3(g_star)
    if det <= 0.0:
        raise ValueError("倒易胞退化，两个面内角与倾转角不自洽")
    real = params_from_metric(g_real)

    return {
        "a_star": a_star, "b_star": b_star, "c_star": c_star,
        "alpha_star": alpha_star, "beta_star": beta, "gamma_star": gamma,
        "v_star": math.sqrt(det),
        "real": real,
        "volume": 1.0 / math.sqrt(det),
        "of": of, "bf": bf, "od": od, "cd": cd, "df": df, "ce": ce, "bc": bc,
    }


# ---------------------------------------------------------------- 输出
def resolve_tilt(records, args):
    if args.tilt is not None:
        return args.tilt
    for rec in records:
        if "tilt" in rec:
            return rec["tilt"]

    def pick(key, cli):
        if cli is not None:
            return cli
        for rec in records:
            if key in rec:
                return rec[key]
        return None

    tx1 = pick("TX1", args.tx1)
    ty1 = pick("TY1", args.ty1)
    tx2 = pick("TX2", args.tx2)
    ty2 = pick("TY2", args.ty2)
    if None not in (tx1, ty1, tx2, ty2):
        return tilt_from_tx_ty(tx1, ty1, tx2, ty2)
    return None


def run(text, args):
    records = parse_records(text)
    tilt = resolve_tilt(records, args)

    data = [expand_lengths(r) for r in records if has_vector(r)]
    if not data:
        print("没有读到测量值。", file=sys.stderr)
        print("示例：python saed_cell_reconstruct.py --demo", file=sys.stderr)
        return 2

    if len(data) == 1:
        p = data[0]
        a = p.get("OA") or p.get("R1")
        b = p.get("OB") or p.get("R2")
        angle = p.get("angle")
        if not (a and b and angle is not None):
            print("这一段数据不完整：需要两个倒易矢量和它们的夹角。", file=sys.stderr)
            return 2
        print("=" * W)
        print(" 三维晶胞重构")
        print("=" * W)
        print(" 只读到 1 张花样，当前给出二维倒易胞：")
        print(f"   a* = {a * 10:.4f} nm^-1   (d = {1.0 / a:.4f} A)")
        print(f"   b* = {b * 10:.4f} nm^-1   (d = {1.0 / b:.4f} A)")
        print(f"   gamma* = {angle:.2f} deg")
        print("-" * W)
        print(" 三维重构还需要第二张花样（与第一张共用 OA）和倾转角 Tilt。")
        return 1

    if len(data) > 2:
        print("读到多于 2 段数据，只取前两段。", file=sys.stderr)

    p1, p2 = data[0], data[1]
    a1 = p1.get("OA") or p1.get("R1")
    b = p1.get("OB") or p1.get("R2")
    gamma = p1.get("angle")
    missing = [name for name, val in (("第一张的 OA", a1), ("第一张的 OB", b),
                                      ("第一张的面内角", gamma)) if val is None]
    if missing:
        print("第一张花样缺少：" + "、".join(missing), file=sys.stderr)
        return 2

    if "OA" in p2 and "OC" in p2:
        a2, c2 = p2["OA"], p2["OC"]
        mapping = "OA/OC 标注"
    elif "OA" in p2 and "OB" in p2:
        print("第二张花样的标注应为 OA 与 OC。", file=sys.stderr)
        return 2
    elif "R1" in p2 and "R2" in p2:
        options = sorted([(abs(p2["R1"] - a1) / a1, "R1", "R2"),
                          (abs(p2["R2"] - a1) / a1, "R2", "R1")])
        if args.swap2:
            options = [options[1], options[0]]
        err, key_oa, key_oc = options[0]
        a2, c2 = p2[key_oa], p2[key_oc]
        if err > 0.10:
            print(f"第二张花样的 OA 与第一张相差 {err * 100:.1f}%，请确认是同一个衍射点。",
                  file=sys.stderr)
        mapping = f"OA ← {key_oa}，OC ← {key_oc}"
    else:
        print("第二张花样缺少 OA/OC（或 R1/R2）。", file=sys.stderr)
        return 2

    beta = p2.get("angle")
    if beta is None:
        print("第二张花样缺少面内角。", file=sys.stderr)
        return 2
    if tilt is None:
        print("缺少倾转角。请给 TX/TY，或加一行 Tilt=... deg。", file=sys.stderr)
        return 2

    try:
        result = reconstruct(a1, a2, b, c2, beta, gamma, tilt,
                             correct=not args.no_correct)
    except ValueError as exc:
        print(f"重构失败：{exc}", file=sys.stderr)
        return 2

    cell = result["real"]
    volume = result["volume"]
    label = " 正空间约化胞"
    if not args.direct:
        try:
            cell = reduced_cell(cell)
            volume = volume_from_params(*cell)
        except ValueError as exc:
            print(f"约化失败：{exc}", file=sys.stderr)
    if args.direct:
        label = " 正空间初基胞"

    print()
    print("=" * W)
    print(" 三维晶胞重构")
    print("=" * W)
    print(" 输入")
    print(f"   P1  OA = {a1 * 10:.4f} nm^-1   (d = {1.0 / a1:.4f} A)")
    print(f"       OB = {b * 10:.4f} nm^-1   (d = {1.0 / b:.4f} A)")
    print(f"       theta1 = {gamma:.2f} deg")
    print(f"   P2  OA = {a2 * 10:.4f} nm^-1   (d = {1.0 / a2:.4f} A)")
    print(f"       OC = {c2 * 10:.4f} nm^-1   (d = {1.0 / c2:.4f} A)")
    print(f"       theta2 = {beta:.2f} deg")
    print(f"   倾转角 = {tilt:.5f} deg")
    print(f"   {mapping}")
    print("-" * W)
    print(" 倒易胞")
    print(f"   a* = {result['a_star'] * 10:.4f}   "
          f"b* = {result['b_star'] * 10:.4f}   "
          f"c* = {result['c_star'] * 10:.4f}   nm^-1")
    print(f"   alpha* = {result['alpha_star']:.2f}   "
          f"beta* = {result['beta_star']:.2f}   "
          f"gamma* = {result['gamma_star']:.2f}   deg")
    print(f"   {result['a_star'] * 10:.4f} {result['b_star'] * 10:.4f} "
          f"{result['c_star'] * 10:.4f} {result['alpha_star']:.2f} "
          f"{result['beta_star']:.2f} {result['gamma_star']:.2f}")
    print("-" * W)
    print(label)
    print(f"   a = {cell[0]:.4f} A   b = {cell[1]:.4f} A   c = {cell[2]:.4f} A")
    print(f"   alpha = {cell[3]:.2f}   beta = {cell[4]:.2f}   gamma = {cell[5]:.2f}   deg")
    print(f"   V = {volume:.4f} A^3")
    print("-" * W)
    print(f"a={cell[0]:.4f}, b={cell[1]:.4f}, c={cell[2]:.4f}, "
          f"alpha={cell[3]:.2f}, beta={cell[4]:.2f}, gamma={cell[5]:.2f}")
    print(f"{cell[0]:.4f} {cell[1]:.4f} {cell[2]:.4f} "
          f"{cell[3]:.2f} {cell[4]:.2f} {cell[5]:.2f}")
    return 0


# ---------------------------------------------------------------- 自检
def selftest():
    ok = True

    def check(name, got, want, tol):
        nonlocal ok
        good = all(abs(g - w) <= t for g, w, t in zip(got, want, tol))
        print(f"  {'PASS' if good else 'FAIL'}  {name}")
        if not good:
            ok = False
            print(f"        得到 {['%.4f' % x for x in got]}")
            print(f"        期望 {['%.4f' % x for x in want]}")

    a0 = 5.4307
    r = 1.0 / a0
    res = reconstruct(r, r, r, r, 90.0, 90.0, 90.0)
    check("立方 a=5.4307", list(res["real"]),
          [a0, a0, a0, 90.0, 90.0, 90.0], [1e-3] * 3 + [1e-6] * 3)

    a0, c0 = 3.0, 5.0
    astar = 1.0 / (a0 * math.sin(120.0 * DEG))
    cstar = 1.0 / c0
    res = reconstruct(astar, astar, astar, cstar, 90.0, 60.0, 90.0)
    check("六方 a=3 c=5", list(res["real"]),
          [3.0, 3.0, 5.0, 90.0, 90.0, 120.0], [1e-3] * 3 + [1e-6] * 3)

    res = reconstruct(5.1240, 5.0772, 5.2140, 7.6887, 71.90, 59.83, 7.94731)
    check("倒易胞 a*=5.1006", [res["a_star"]], [5.1006], [1e-3])
    check("倒易胞 alpha*=14.07", [res["alpha_star"]], [14.07], [0.1])
    check("TX/TY 倾转角", [tilt_from_tx_ty(-7.32, 4.85, -0.25, 1.21)],
          [7.94731], [1e-4])

    print(" 全部通过" if ok else " 存在失败项")
    return 0 if ok else 1


# ---------------------------------------------------------------- 主程序
def read_input(args):
    if args.p1 is not None or args.p2 is not None:
        if args.p1 is None or args.p2 is None:
            raise SystemExit("--p1 与 --p2 必须同时给出")
        return args.p1 + "\n\n" + args.p2

    if args.file:
        data = open(args.file, "rb").read()
        for enc in ("utf-8-sig", "gbk", "latin-1"):
            try:
                return data.decode(enc)
            except UnicodeDecodeError:
                continue
        return data.decode("utf-8", errors="replace")

    if not args.interactive and not sys.stdin.isatty():
        buf = getattr(sys.stdin, "buffer", None)
        data = buf.read() if buf is not None else sys.stdin.read().encode("utf-8")
        if data and data.strip():
            for enc in ("utf-8-sig", "gbk", "latin-1"):
                try:
                    return data.decode(enc)
                except UnicodeDecodeError:
                    continue

    return interactive_input(args)


def block_complete(text):
    records = parse_records(text)
    if not records:
        return False
    rec = records[0]
    return (("R1" in rec or "d1" in rec)
            and ("R2" in rec or "d2" in rec)
            and "angle" in rec)


def read_block(title):
    print(title)
    lines = []
    while True:
        try:
            line = input()
        except EOFError:
            break
        if not line.strip():
            if lines:
                break
            continue
        lines.append(line)
        if block_complete("\n".join(lines)):
            break
    return "\n".join(lines)


def ask_tx_ty():
    while True:
        try:
            raw = input().strip()
        except EOFError:
            raise SystemExit(0)
        parts = [p for p in re.split(r"[\s,]+", raw) if p]
        if len(parts) == 4:
            try:
                return [float(p) for p in parts]
            except ValueError:
                pass
        print("请输入四个数：TX1 TY1 TX2 TY2")


def interactive_input(args):
    blocks = []
    blocks.append(args.p1 if args.p1 is not None
                  else read_block("第一组（R1、R2、Angle）："))
    blocks.append(args.p2 if args.p2 is not None
                  else read_block("第二组（R1、R2、Angle）："))

    if args.tilt is not None:
        blocks.append(f"Tilt= {args.tilt}")
    elif None not in (args.tx1, args.ty1, args.tx2, args.ty2):
        blocks.append(f"TX1= {args.tx1}\nTY1= {args.ty1}\n"
                      f"TX2= {args.tx2}\nTY2= {args.ty2}")
    else:
        print("TX, TY（TX1 TY1 TX2 TY2）：")
        tx1, ty1, tx2, ty2 = ask_tx_ty()
        blocks.append(f"TX1= {tx1}\nTY1= {ty1}\nTX2= {tx2}\nTY2= {ty2}")
    return "\n\n".join(blocks)


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    ap = argparse.ArgumentParser(
        description="由两张带轴 SAED 花样重构三维晶胞")
    ap.add_argument("-f", "--file", help="测量值文件")
    ap.add_argument("--p1", help="第一张花样的测量值")
    ap.add_argument("--p2", help="第二张花样的测量值")
    ap.add_argument("--tilt", type=float, help="倾转角（度）")
    ap.add_argument("--tx1", type=float, help="第一张花样的 TX（度）")
    ap.add_argument("--ty1", type=float, help="第一张花样的 TY（度）")
    ap.add_argument("--tx2", type=float, help="第二张花样的 TX（度）")
    ap.add_argument("--ty2", type=float, help="第二张花样的 TY（度）")
    ap.add_argument("--swap2", action="store_true",
                    help="交换第二张花样的 OA/OC 对应")
    ap.add_argument("--no-correct", action="store_true",
                    help="关闭 OA 偏差校正")
    ap.add_argument("--direct", action="store_true",
                    help="输出直接反演的初基胞（不约化）")
    ap.add_argument("--interactive", action="store_true",
                    help="强制逐项交互输入")
    ap.add_argument("--demo", action="store_true", help="运行示例")
    ap.add_argument("--selftest", action="store_true", help="运行自检")
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    text = DEMO if args.demo else read_input(args)
    return run(text, args)


if __name__ == "__main__":
    sys.exit(main())
