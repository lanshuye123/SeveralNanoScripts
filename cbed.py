#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CBED K-M 条纹分析：测定薄晶体厚度与消光距离。

物理依据：C:\\Users\\lanshuye\\CourseDigitalNotes\\显微结构分析\\
12 电子衍射 20261204.md

方法：
    1. 由 R_B 得到 d = 1/R_B。
    2. 由暗条纹到 s=0 的距离 ΔR 得到 s = λ ΔR R_B。
    3. 对暗条纹编号 n_i，使 (1/n_i^2, (s_i/n_i)^2) 成直线。
    4. 拟合 y = a x + b，由 t = 1/sqrt(|b|)、ξ_g = 1/sqrt(|a|) 得到结果。

暗条纹条件取自笔记第 47 行：

    π t sqrt(1/ξ_g^2 + s_i^2) = n_i π

即

    (s_i^2 + 1/ξ_g^2) t^2 = n_i^2

两边除以 n_i^2，得到拟合式：

    (s_i/n_i)^2 = 1/t^2 - (1/ξ_g^2) (1/n_i^2)

默认编号方向 in：最靠近盘心的暗条纹为 i=1，向外 n_i = n1 + i - 1。
n1 偏小会使拟合斜率为正；n1 正确时斜率为负且线性最好；n1 偏大时
斜率仍为负，但线性变差。程序取满足 a<0、b>0 且 R^2 达标的最小 n1。

--direction out 提供由盘外向内的编号，对应笔记第 65 行的符号方向。

纯 Python 标准库实现。
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

__version__ = "2.0.0"

# ---------------------------------------------------------------------------
# 物理常数（SI）
# ---------------------------------------------------------------------------
H_PLANCK = 6.62607015e-34          # J s
M_ELECTRON = 9.1093837015e-31      # kg
E_CHARGE = 1.602176634e-19         # C
C_LIGHT = 299792458.0              # m / s

DEFAULT_VOLTAGE_KV = 200.0
DEFAULT_MAX_N1 = 20
DEFAULT_MIN_R2 = 0.99
UNIT_CHOICES = ("1/nm", "1/A", "mm", "px")
UNIT_LABEL = {"1/nm": "nm^-1", "1/A": "A^-1", "mm": "mm", "px": "px"}
DIRECTION_CHOICES = ("in", "out")
DIRECTION_LABEL = {
    "in": "in（由盘心向外）",
    "out": "out（由盘外向内）",
}


class CbedError(Exception):
    """输入或分析错误。"""


# ---------------------------------------------------------------------------
# 基础计算
# ---------------------------------------------------------------------------
def electron_wavelength_nm(voltage_kv: float) -> float:
    """由加速电压（kV）计算相对论电子波长（nm）。"""
    if not math.isfinite(voltage_kv) or voltage_kv <= 0:
        raise CbedError("加速电压必须为正数（单位 kV）。")
    kinetic_energy = E_CHARGE * voltage_kv * 1.0e3
    wavelength_m = H_PLANCK / math.sqrt(
        2.0 * M_ELECTRON * kinetic_energy
        * (1.0 + kinetic_energy / (2.0 * M_ELECTRON * C_LIGHT ** 2))
    )
    return wavelength_m * 1.0e9


def bragg_angle_rad(wavelength_nm: float, g_nm_inv: float) -> float:
    """由倒易矢量长度 g 计算 Bragg 角 theta_B（rad）。"""
    sin_theta = 0.5 * wavelength_nm * g_nm_inv
    if sin_theta > 1.0:
        raise CbedError(
            "lambda*R_B/2 > 1，输入不像倒易空间距离；请检查 --unit。"
        )
    return math.asin(sin_theta)


def to_reciprocal_nm_inv(
    value: float,
    unit: str,
    wavelength_nm: float,
    camera_length_mm: float | None,
    scale_nm_inv_per_px: float | None,
) -> float:
    """把用户输入的距离换算成 nm^-1。"""
    if not math.isfinite(value) or value <= 0:
        raise CbedError("R_B 和 ΔR 必须是正数。")
    if unit == "1/nm":
        return value
    if unit == "1/A":
        return value * 10.0
    if unit == "mm":
        if camera_length_mm is None or camera_length_mm <= 0:
            raise CbedError("--unit mm 需要同时给出正的 --camera-length（mm）。")
        # 衍射斑半径 R = lambda * L * g，R、L 同为 mm，lambda 为 nm。
        return value / (wavelength_nm * camera_length_mm)
    if unit == "px":
        if scale_nm_inv_per_px is None or scale_nm_inv_per_px <= 0:
            raise CbedError("--unit px 需要同时给出正的 --scale（nm^-1/px）。")
        return value * scale_nm_inv_per_px
    raise CbedError(f"未知单位: {unit}")


def parse_float_list(items: Iterable[str]) -> list[float]:
    """解析 '0.8, 1.5 2.1' 之类的距离列表。"""
    values: list[float] = []
    for item in items:
        text = str(item).replace("，", ",").replace(";", ",").replace("；", ",")
        for chunk in text.replace(",", " ").split():
            try:
                values.append(float(chunk))
            except ValueError as exc:
                raise CbedError(f"无法解析数值: {chunk!r}") from exc
    return values


# ---------------------------------------------------------------------------
# 线性拟合
# ---------------------------------------------------------------------------
@dataclass
class LinearFit:
    slope: float
    intercept: float
    r2: float
    ss_res: float
    ss_tot: float
    se_slope: float
    se_intercept: float
    n: int
    xbar: float
    sxx: float


def linear_fit(xs: Sequence[float], ys: Sequence[float]) -> LinearFit:
    """普通最小二乘 y = slope*x + intercept，并给出斜率/截距标准误差。"""
    n = len(xs)
    if n != len(ys) or n < 2:
        raise CbedError("线性拟合至少需要 2 个数据点。")
    xbar = sum(xs) / n
    ybar = sum(ys) / n
    sxx = sum((x - xbar) ** 2 for x in xs)
    if sxx <= 0.0:
        raise CbedError("所有 x 值相同，无法拟合直线。")
    sxy = sum((x - xbar) * (y - ybar) for x, y in zip(xs, ys))
    slope = sxy / sxx
    intercept = ybar - slope * xbar
    residuals = [y - (slope * x + intercept) for x, y in zip(xs, ys)]
    ss_res = sum(r * r for r in residuals)
    ss_tot = sum((y - ybar) ** 2 for y in ys)
    if ss_tot <= 0.0:
        r2 = 1.0
    else:
        r2 = 1.0 - ss_res / ss_tot

    if n > 2:
        variance = max(ss_res, 0.0) / (n - 2)
        se_slope = math.sqrt(variance / sxx)
        se_intercept = math.sqrt(variance * (1.0 / n + xbar * xbar / sxx))
    else:
        se_slope = float("nan")
        se_intercept = float("nan")

    return LinearFit(
        slope=slope,
        intercept=intercept,
        r2=r2,
        ss_res=ss_res,
        ss_tot=ss_tot,
        se_slope=se_slope,
        se_intercept=se_intercept,
        n=n,
        xbar=xbar,
        sxx=sxx,
    )


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------
@dataclass
class Fringe:
    index: int
    dr_input: float
    dr_nm_inv: float
    s_nm_inv: float
    order: int | None = None
    x: float | None = None
    y: float | None = None
    y_fit: float | None = None
    residual: float | None = None


@dataclass
class Trial:
    n1: int
    orders: list[int]
    slope: float
    intercept: float
    r2: float
    ss_res: float
    t_nm: float | None
    xi_nm: float | None
    se_slope: float
    se_intercept: float
    valid: bool
    status: str = ""


@dataclass
class Analysis:
    voltage_kv: float
    wavelength_nm: float
    wavelength_specified: bool
    unit: str
    direction: str
    camera_length_mm: float | None
    scale_nm_inv_per_px: float | None
    rb_input: float
    rb_nm_inv: float
    d_nm: float
    two_theta_b_rad: float
    theta_b_rad: float
    fringes: list[Fringe]
    trials: list[Trial]
    selected: Trial | None
    t_nm: float | None
    xi_nm: float | None
    se_t_nm: float | None
    se_xi_nm: float | None
    min_r2: float
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# 分析主流程
# ---------------------------------------------------------------------------
def _prepare_fringes(
    fringe_inputs: Sequence[float],
    unit: str,
    wavelength_nm: float,
    camera_length_mm: float | None,
    scale: float | None,
) -> tuple[list[Fringe], list[str]]:
    warnings: list[str] = []
    if len(fringe_inputs) < 2:
        raise CbedError("至少需要 2 个暗条纹位置 ΔR。")

    raw: list[float] = []
    for value in fringe_inputs:
        if not math.isfinite(value) or value == 0.0:
            raise CbedError("ΔR 不能为 0（s=0 处不是暗条纹）。")
        raw.append(abs(value))

    raw.sort()
    unique: list[float] = []
    for value in raw:
        if unique and abs(value - unique[-1]) <= 1.0e-9 * max(1.0, abs(value)):
            warnings.append(f"忽略重复的 ΔR 值 {value:g}。")
            continue
        unique.append(value)

    fringes: list[Fringe] = []
    for i, value in enumerate(unique, start=1):
        dr_nm_inv = to_reciprocal_nm_inv(
            value, unit, wavelength_nm, camera_length_mm, scale
        )
        fringes.append(
            Fringe(
                index=i,
                dr_input=value,
                dr_nm_inv=dr_nm_inv,
                s_nm_inv=0.0,
            )
        )
    return fringes, warnings


def _orders_for(direction: str, n1: int, k: int) -> list[int]:
    """返回按 |ΔR| 升序排列的各条纹级数。"""
    if direction == "in":
        return [n1 + i for i in range(k)]
    return [n1 + (k - 1 - i) for i in range(k)]


def _scan_direction(
    fringes: Sequence[Fringe],
    direction: str,
    max_n1: int,
) -> list[Trial]:
    k = len(fringes)
    trials: list[Trial] = []
    for n1 in range(1, max_n1 + 1):
        orders = _orders_for(direction, n1, k)
        xs = [1.0 / (n * n) for n in orders]
        ys = [(fringe.s_nm_inv / n) ** 2 for fringe, n in zip(fringes, orders)]
        fit = linear_fit(xs, ys)
        if direction == "in":
            valid = fit.slope < 0.0 and fit.intercept > 0.0
        else:
            valid = fit.slope > 0.0 and fit.intercept < 0.0
        if valid:
            t_nm = 1.0 / math.sqrt(abs(fit.intercept))
            xi_nm = 1.0 / math.sqrt(abs(fit.slope))
        else:
            t_nm = None
            xi_nm = None
        trials.append(
            Trial(
                n1=n1,
                orders=orders,
                slope=fit.slope,
                intercept=fit.intercept,
                r2=fit.r2,
                ss_res=fit.ss_res,
                t_nm=t_nm,
                xi_nm=xi_nm,
                se_slope=fit.se_slope,
                se_intercept=fit.se_intercept,
                valid=valid,
            )
        )
    return trials


def analyse(
    rb_input: float,
    fringe_inputs: Sequence[float],
    *,
    voltage_kv: float = DEFAULT_VOLTAGE_KV,
    wavelength_nm: float | None = None,
    unit: str = "1/nm",
    direction: str = "in",
    camera_length_mm: float | None = None,
    scale_nm_inv_per_px: float | None = None,
    max_n1: int = DEFAULT_MAX_N1,
    forced_n1: int | None = None,
    min_r2: float = DEFAULT_MIN_R2,
) -> Analysis:
    """完成单位换算、s 计算、n1 搜索与直线拟合。"""
    if unit not in UNIT_CHOICES:
        raise CbedError(f"未知单位: {unit}")
    if direction not in DIRECTION_CHOICES:
        raise CbedError(f"未知编号方向: {direction}")
    if not 0.0 <= min_r2 <= 1.0:
        raise CbedError("--min-r2 必须在 0 到 1 之间。")
    if forced_n1 is not None and forced_n1 < 1:
        raise CbedError("--n1 必须 >= 1。")
    wavelength_specified = wavelength_nm is not None
    if wavelength_nm is None:
        wavelength_nm = electron_wavelength_nm(voltage_kv)
    elif not math.isfinite(wavelength_nm) or wavelength_nm <= 0:
        raise CbedError("电子波长必须为正数（nm）。")

    rb_nm_inv = to_reciprocal_nm_inv(
        rb_input, unit, wavelength_nm, camera_length_mm, scale_nm_inv_per_px
    )
    d_nm = 1.0 / rb_nm_inv
    theta_b = bragg_angle_rad(wavelength_nm, rb_nm_inv)

    fringes, warnings = _prepare_fringes(
        fringe_inputs, unit, wavelength_nm, camera_length_mm, scale_nm_inv_per_px
    )
    for fringe in fringes:
        fringe.s_nm_inv = wavelength_nm * fringe.dr_nm_inv * rb_nm_inv

    k = len(fringes)
    if max_n1 < 1:
        raise CbedError("--max-n1 必须 >= 1。")
    upper = max(max_n1, forced_n1 or 0, k + 1)

    trials = _scan_direction(fringes, direction, upper)

    selected: Trial | None
    if forced_n1 is not None:
        selected = next((tr for tr in trials if tr.n1 == forced_n1), None)
        if selected is None:
            raise CbedError(f"找不到 n1={forced_n1} 的拟合。")
        if not selected.valid:
            raise CbedError(
                f"指定的 n1={forced_n1} 不满足方向 {direction} 所需的斜率、截距符号。"
            )
    else:
        valid_trials = [tr for tr in trials if tr.valid]
        if not valid_trials:
            other = "in" if direction == "out" else "out"
            raise CbedError(
                "所有 n1 尝试都不满足所需的斜率、截距符号。请检查 R_B、ΔR 的单位，"
                f"增大 --max-n1，或改用 --direction {other}，也可用 --n1 手动指定。"
            )
        qualified = [tr for tr in valid_trials if tr.r2 >= min_r2]
        if direction == "out":
            best_r2 = max(tr.r2 for tr in valid_trials)
            tied = [
                tr for tr in valid_trials if abs(tr.r2 - best_r2) <= 1.0e-9
            ]
            selected = min(tied, key=lambda tr: tr.n1)
            if selected.r2 < min_r2:
                warnings.append(
                    f"没有 n1 的 R^2 达到 {min_r2:g}；"
                    f"选取 R^2 最大的 n1={selected.n1}（R^2={selected.r2:.6f}）。"
                )
        elif qualified:
            selected = min(qualified, key=lambda tr: tr.n1)
        else:
            selected = max(valid_trials, key=lambda tr: tr.r2)
            warnings.append(
                f"没有 n1 的 R^2 达到 {min_r2:g}；"
                f"选取 R^2 最大的 n1={selected.n1}（R^2={selected.r2:.6f}）。"
            )

    for tr in trials:
        if tr is selected:
            tr.status = "USE"
        elif not tr.valid:
            tr.status = "sign"
        elif tr.r2 >= min_r2:
            tr.status = "ok"
        else:
            tr.status = "lowR2"

    if k < 3:
        warnings.append("只有 2 个暗条纹，R^2 恒为 1，n1 无法由线性度区分。")

    if selected is not None:
        for fringe, order in zip(fringes, selected.orders):
            fringe.order = order
            fringe.x = 1.0 / (order * order)
            fringe.y = (fringe.s_nm_inv / order) ** 2
            fringe.y_fit = selected.slope * fringe.x + selected.intercept
            fringe.residual = fringe.y - fringe.y_fit

    t_nm = xi_nm = se_t = se_xi = None
    if selected is not None:
        b = abs(selected.intercept)
        a = abs(selected.slope)
        t_nm = 1.0 / math.sqrt(b)
        xi_nm = 1.0 / math.sqrt(a)
        if math.isfinite(selected.se_intercept):
            se_t = selected.se_intercept / (2.0 * b ** 1.5)
        if math.isfinite(selected.se_slope):
            se_xi = selected.se_slope / (2.0 * a ** 1.5)

    return Analysis(
        voltage_kv=voltage_kv,
        wavelength_nm=wavelength_nm,
        wavelength_specified=wavelength_specified,
        unit=unit,
        direction=direction,
        camera_length_mm=camera_length_mm,
        scale_nm_inv_per_px=scale_nm_inv_per_px,
        rb_input=rb_input,
        rb_nm_inv=rb_nm_inv,
        d_nm=d_nm,
        two_theta_b_rad=2.0 * theta_b,
        theta_b_rad=theta_b,
        fringes=fringes,
        trials=trials,
        selected=selected,
        t_nm=t_nm,
        xi_nm=xi_nm,
        se_t_nm=se_t,
        se_xi_nm=se_xi,
        min_r2=min_r2,
        warnings=warnings,
    )


# ---------------------------------------------------------------------------
# 报告
# ---------------------------------------------------------------------------
def _fmt(value: float | None, spec: str, empty: str = "--") -> str:
    if value is None:
        return empty
    if isinstance(value, float) and not math.isfinite(value):
        return empty
    return format(value, spec)


def _text_width(text: str) -> int:
    return sum(
        2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
        for char in text
    )


def _ljust(text: str, width: int) -> str:
    return text + " " * max(0, width - _text_width(text))


def _row(label: str, value: str, width: int = 24) -> str:
    return "  " + _ljust(label, width) + ": " + value


def _display_trials(analysis: Analysis) -> list[Trial | None]:
    """挑出报告里要显示的 n1 行；None 表示省略号。"""
    trials = analysis.trials
    selected = analysis.selected
    if selected is None or len(trials) <= 8:
        return list(trials)
    wanted = set(range(0, min(3, len(trials))))
    wanted.update(
        range(max(0, selected.n1 - 3), min(len(trials), selected.n1 + 3))
    )
    shown: list[Trial | None] = []
    previous: int | None = None
    for index in sorted(wanted):
        trial = trials[index]
        if previous is not None and trial.n1 != previous + 1:
            shown.append(None)
        shown.append(trial)
        previous = trial.n1
    if previous is not None and previous < trials[-1].n1:
        shown.append(None)
    return shown


def _format_trial_table(analysis: Analysis) -> list[str]:
    lines = [
        "   n1  orders        a (nm^-2)       b (nm^-2)        R2      "
        "t (nm)   xi (nm)  status",
        "  ---  -------  ----------------  ----------------  --------  "
        "--------  --------  --------",
    ]
    for tr in _display_trials(analysis):
        if tr is None:
            lines.append("  ...")
            continue
        orders = f"{tr.orders[0]}-{tr.orders[-1]}"
        lines.append(
            f"  {tr.n1:>3d}  {orders:>7s}  {tr.slope:>+16.6e}  "
            f"{tr.intercept:>+16.6e}  {tr.r2:>8.6f}  "
            f"{_fmt(tr.t_nm, '.2f'):>8s}  {_fmt(tr.xi_nm, '.2f'):>8s}  "
            f"{tr.status}"
        )
    lines.append("  status: USE=采用, ok=候选, sign=符号不符, lowR2=线性差")
    return lines


def format_report(analysis: Analysis, *, plot: bool = True) -> str:
    a = analysis
    sel = a.selected
    assert sel is not None

    lines: list[str] = []
    lines.append("=" * 80)
    lines.append(" CBED K-M 条纹分析")
    lines.append("=" * 80)
    lines.append("")

    lines.append("[输入]")
    if a.wavelength_specified:
        lines.append(
            _row(
                "电子波长 λ",
                f"{a.wavelength_nm:.8f} nm（直接指定）",
            )
        )
    else:
        lines.append(_row("加速电压", f"{a.voltage_kv:.1f} kV"))
        lines.append(
            _row(
                "电子波长 λ",
                f"{a.wavelength_nm:.8f} nm  "
                f"({a.wavelength_nm * 1000.0:.5f} pm)",
            )
        )
    if a.unit == "1/nm":
        lines.append(_row("R_B", f"{a.rb_input:.6f} nm^-1"))
    else:
        lines.append(
            _row("R_B (输入)", f"{a.rb_input:.6f} {UNIT_LABEL[a.unit]}")
        )
        lines.append(_row("R_B (倒易)", f"{a.rb_nm_inv:.6f} nm^-1"))
    if a.unit == "mm":
        lines.append(_row("相机长度 L", f"{a.camera_length_mm:.4g} mm"))
    if a.unit == "px":
        lines.append(
            _row("像素标定", f"{a.scale_nm_inv_per_px:.6g} nm^-1/px")
        )
    lines.append(_row("晶面间距 d = 1/R_B", f"{a.d_nm:.6f} nm"))
    lines.append(_row("2θ_B", f"{a.two_theta_b_rad * 1e3:.5f} mrad"))
    lines.append(_row("暗条纹数 k", str(len(a.fringes))))
    lines.append(
        _row(
            f"ΔR ({UNIT_LABEL[a.unit]})",
            ", ".join(f"{f.dr_input:g}" for f in a.fringes),
        )
    )
    lines.append("")

    lines.append("[编号与拟合]")
    lines.append(f"  编号方向: {DIRECTION_LABEL[a.direction]}")
    lines.extend(_format_trial_table(a))
    lines.append("")
    lines.append(f"  选取 n1 = {sel.n1}")
    lines.append("")

    lines.append("[结果]")
    if a.se_t_nm is not None and a.se_t_nm >= 0.005:
        lines.append(f"  t   = {a.t_nm:.2f} ± {a.se_t_nm:.2f} nm")
    else:
        lines.append(f"  t   = {a.t_nm:.2f} nm")
    if a.se_xi_nm is not None and a.se_xi_nm >= 0.005:
        lines.append(f"  ξ_g = {a.xi_nm:.2f} ± {a.se_xi_nm:.2f} nm")
    else:
        lines.append(f"  ξ_g = {a.xi_nm:.2f} nm")
    if a.se_t_nm is None or not math.isfinite(a.se_t_nm):
        lines.append("  数据点太少，无法估计标准误差。")
    lines.append("")
    sign = "+" if sel.intercept >= 0.0 else "-"
    lines.append(
        f"  拟合: y = {sel.slope:+.8e} x {sign} {abs(sel.intercept):.8e}"
    )
    lines.append(
        f"        x = 1/n^2,  y = (s/n)^2,  R^2 = {sel.r2:.8f}"
    )
    lines.append(f"  1/t^2   = {abs(sel.intercept):.8e} nm^-2")
    lines.append(f"  1/ξ_g^2 = {abs(sel.slope):.8e} nm^-2")
    lines.append("")

    lines.append("[数据点与残差]")
    lines.append(
        "   i    |dR| (nm^-1)   s (nm^-1)    n    x=1/n^2     "
        "y=(s/n)^2     y_fit        resid"
    )
    lines.append(
        "  ---  -------------  -----------  ---  ----------  "
        "-----------  -----------  -----------"
    )
    for f in a.fringes:
        assert f.order is not None
        lines.append(
            f"  {f.index:>3d}  {f.dr_nm_inv:>13.6f}  {f.s_nm_inv:>11.6e}  "
            f"{f.order:>3d}  {f.x:>10.6f}  {f.y:>11.5e}  "
            f"{f.y_fit:>11.5e}  {f.residual:>+11.3e}"
        )
    lines.append("")

    if plot:
        lines.append("[拟合图]  * 数据点   . 拟合直线")
        lines.extend(ascii_plot(a, width=66, height=16))
        lines.append("")

    if a.warnings:
        lines.append("[提示]")
        for warning in a.warnings:
            lines.append(f"  {warning}")
        lines.append("")

    return "\n".join(lines)


def ascii_plot(analysis: Analysis, *, width: int = 66, height: int = 16) -> list[str]:
    """在终端画 y=(s/n)^2 对 x=1/n^2 的散点与拟合线。"""
    sel = analysis.selected
    if sel is None or width < 20 or height < 6:
        return []

    xs = [f.x for f in analysis.fringes if f.x is not None]
    ys = [f.y for f in analysis.fringes if f.y is not None]
    if not xs or not ys:
        return []

    xmin, xmax = min(xs), max(xs)
    x_span = xmax - xmin
    if x_span <= 0:
        x_span = max(abs(xmax), 1.0)
    xpad = x_span * 0.005
    xmin -= xpad
    xmax += xpad

    y_line_min = sel.slope * xmin + sel.intercept
    y_line_max = sel.slope * xmax + sel.intercept
    ymin = min(min(ys), y_line_min, y_line_max)
    ymax = max(max(ys), y_line_min, y_line_max)
    y_span = ymax - ymin
    if y_span <= 0:
        y_span = max(abs(ymax), 1.0)
    ypad = y_span * 0.10
    ymin -= ypad
    ymax += ypad

    grid = [[" "] * width for _ in range(height)]

    for col in range(width):
        x = xmin + (xmax - xmin) * col / (width - 1)
        y = sel.slope * x + sel.intercept
        row = int(round((ymax - y) / (ymax - ymin) * (height - 1)))
        if 0 <= row < height:
            grid[row][col] = "."

    for x, y in zip(xs, ys):
        col = int(round((x - xmin) / (xmax - xmin) * (width - 1)))
        row = int(round((ymax - y) / (ymax - ymin) * (height - 1)))
        col = max(0, min(width - 1, col))
        row = max(0, min(height - 1, row))
        if grid[row][col] in (" ", "."):
            grid[row][col] = "*"
        else:
            grid[row][col] = "#"

    out: list[str] = []
    out.append("    y=(s/n)^2 (nm^-2)")
    for row in range(height):
        if row == 0:
            label = f"{ymax:.3e}"
        elif row == height - 1:
            label = f"{ymin:.3e}"
        elif row == height // 2:
            label = f"{(ymax + ymin) / 2:.3e}"
        else:
            label = ""
        out.append(f"{label:>11s} |" + "".join(grid[row]))
    out.append(" " * 11 + " +" + "-" * width)

    x_left = f"{xmin:.3e}"
    x_mid = f"{(xmin + xmax) / 2:.3e}"
    x_right = f"{xmax:.3e}"
    label_line = [" "] * width
    for text, pos in (
        (x_left, 0),
        (x_mid, (width - len(x_mid)) // 2),
        (x_right, width - len(x_right)),
    ):
        pos = max(0, min(width - len(text), pos))
        label_line[pos:pos + len(text)] = list(text)
    out.append(" " * 11 + "  " + "".join(label_line))
    out.append(" " * 13 + "x=1/n^2")
    out.append(
        f"  y = {sel.slope:+.4e} x {sel.intercept:+.4e}    "
        f"R^2 = {sel.r2:.6f}"
    )
    return out


# ---------------------------------------------------------------------------
# 导出
# ---------------------------------------------------------------------------
def analysis_to_dict(analysis: Analysis) -> dict:
    data = asdict(analysis)
    data["schema"] = "cbed-km-analysis"
    data["version"] = __version__
    data["selected_n1"] = analysis.selected.n1 if analysis.selected else None
    data["equation"] = {
        "x": "1/n^2",
        "y": "(s/n)^2",
        "slope": analysis.selected.slope if analysis.selected else None,
        "intercept": analysis.selected.intercept if analysis.selected else None,
        "t_nm": analysis.t_nm,
        "xi_nm": analysis.xi_nm,
    }
    return data


def write_json(path: str | Path, analysis: Analysis) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(analysis_to_dict(analysis), handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def write_csv(path: str | Path, analysis: Analysis) -> None:
    sel = analysis.selected
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write("# CBED K-M analysis\n")
        handle.write(f"# voltage_kV={analysis.voltage_kv:g}\n")
        handle.write(f"# wavelength_nm={analysis.wavelength_nm:.10g}\n")
        handle.write(f"# unit={analysis.unit}\n")
        handle.write(f"# direction={analysis.direction}\n")
        handle.write(f"# R_B_nm_inv={analysis.rb_nm_inv:.10g}\n")
        handle.write(f"# d_nm={analysis.d_nm:.10g}\n")
        if sel is not None:
            handle.write(f"# n1={sel.n1}\n")
            handle.write(f"# slope_nm-2={sel.slope:.10g}\n")
            handle.write(f"# intercept_nm-2={sel.intercept:.10g}\n")
            handle.write(f"# R2={sel.r2:.12g}\n")
        if analysis.t_nm is not None:
            handle.write(f"# t_nm={analysis.t_nm:.10g}\n")
        if analysis.xi_nm is not None:
            handle.write(f"# xi_nm={analysis.xi_nm:.10g}\n")
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(
            [
                "i",
                "dr_input",
                "dr_nm_inv",
                "s_nm_inv",
                "n",
                "x_inv_n2",
                "y",
                "y_fit",
                "residual",
            ]
        )
        for fringe in analysis.fringes:
            writer.writerow(
                [
                    fringe.index,
                    f"{fringe.dr_input:.10g}",
                    f"{fringe.dr_nm_inv:.10g}",
                    f"{fringe.s_nm_inv:.10g}",
                    fringe.order if fringe.order is not None else "",
                    f"{fringe.x:.10g}" if fringe.x is not None else "",
                    f"{fringe.y:.10g}" if fringe.y is not None else "",
                    f"{fringe.y_fit:.10g}" if fringe.y_fit is not None else "",
                    f"{fringe.residual:.10g}" if fringe.residual is not None else "",
                ]
            )


# ---------------------------------------------------------------------------
# 内置演示
# ---------------------------------------------------------------------------
def demo_inputs() -> dict:
    """返回一组已知 t、xi 的精确合成数据。"""
    voltage_kv = 200.0
    wavelength = electron_wavelength_nm(voltage_kv)
    rb = 3.0  # nm^-1
    t_nm = 242.0
    xi_nm = 194.0
    n1 = 2
    count = 7
    dr_values = []
    for n in range(n1, n1 + count):
        s = math.sqrt(n * n / (t_nm * t_nm) - 1.0 / (xi_nm * xi_nm))
        dr_values.append(s / (wavelength * rb))
    return {
        "rb_input": rb,
        "fringes": dr_values,
        "voltage_kv": voltage_kv,
        "unit": "1/nm",
        "true": {"t_nm": t_nm, "xi_nm": xi_nm, "n1": n1},
    }


# ---------------------------------------------------------------------------
# 命令行
# ---------------------------------------------------------------------------
def prompt_float(label: str, default: float | None = None) -> float:
    suffix = f" [{default:g}]" if default is not None else ""
    while True:
        raw = input(f"{label}{suffix}: ").strip()
        if not raw and default is not None:
            return default
        try:
            value = float(raw)
        except ValueError:
            print("  请输入一个数值。")
            continue
        return value


def prompt_fringes() -> list[float]:
    while True:
        raw = input("暗条纹 ΔR（空格或逗号分隔）: ").strip()
        try:
            values = parse_float_list([raw])
        except CbedError as exc:
            print(f"  {exc}")
            continue
        if len(values) < 2:
            print("  至少输入 2 个值。")
            continue
        return values


def build_parser() -> argparse.ArgumentParser:
    epilog = """\
示例：
  python cbed.py --rb 3.0 --fringes 0.858 1.498 2.087 2.659 3.223 3.783 4.339
  python cbed.py --unit 1/A --rb 0.30 --fringes 0.0858 0.1498 0.2087
  python cbed.py --unit mm --camera-length 1000 --rb 7.5237 \\
      --fringes 2.151 3.756 5.233 6.668 8.081 9.486 10.881
  python cbed.py --unit px --scale 0.01 --rb 300 \\
      --fringes 85.8 149.8 208.7 265.9 322.3 378.3 433.9
  python cbed.py --interactive
"""
    parser = argparse.ArgumentParser(
        prog="cbed.py",
        description="CBED K-M 条纹法测定薄晶体厚度 t 与消光距离 xi_g。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=epilog,
        add_help=False,
    )
    parser._optionals.title = "选项"
    parser.add_argument(
        "-h", "--help", action="help", help="显示帮助并退出"
    )
    parser.add_argument(
        "--rb",
        type=float,
        metavar="R_B",
        help="透射盘到衍射盘的距离（单位见 --unit）",
    )
    parser.add_argument(
        "--fringes",
        nargs="+",
        metavar="DR",
        help="暗条纹到 s=0 的距离 ΔR，空格或逗号分隔，至少 2 个",
    )
    parser.add_argument(
        "-V",
        "--voltage",
        type=float,
        default=None,
        metavar="KV",
        help=f"加速电压 kV（默认 {DEFAULT_VOLTAGE_KV:g}）",
    )
    parser.add_argument(
        "--wavelength",
        type=float,
        default=None,
        metavar="NM",
        help="电子波长 nm（优先于 --voltage）",
    )
    parser.add_argument(
        "--unit",
        choices=UNIT_CHOICES,
        default="1/nm",
        help="R_B 与 ΔR 的单位（默认 1/nm）",
    )
    parser.add_argument(
        "--direction",
        choices=DIRECTION_CHOICES,
        default="in",
        help="编号方向：in 由盘心向外（默认），out 由盘外向内",
    )
    parser.add_argument(
        "--camera-length",
        type=float,
        default=None,
        metavar="MM",
        help="相机长度 mm，--unit mm 时必填",
    )
    parser.add_argument(
        "--scale",
        type=float,
        default=None,
        metavar="NM_INV_PER_PX",
        help="像素标定 nm^-1/px，--unit px 时必填",
    )
    parser.add_argument(
        "--max-n1",
        type=int,
        default=DEFAULT_MAX_N1,
        metavar="N",
        help=f"最大起始级数 n1（默认 {DEFAULT_MAX_N1}）",
    )
    parser.add_argument(
        "--n1",
        type=int,
        default=None,
        metavar="N",
        help="手动指定起始级数，跳过自动搜索",
    )
    parser.add_argument(
        "--min-r2",
        type=float,
        default=DEFAULT_MIN_R2,
        metavar="R2",
        help=f"判定线性的最小 R^2（默认 {DEFAULT_MIN_R2:g}）",
    )
    parser.add_argument(
        "--interactive",
        "-i",
        action="store_true",
        help="强制交互输入缺失的参数",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="运行内置演示（t=242 nm, xi=194 nm）",
    )
    parser.add_argument("--json", metavar="PATH", help="导出 JSON")
    parser.add_argument("--csv", metavar="PATH", help="导出 CSV")
    parser.add_argument("--no-plot", action="store_true", help="不显示拟合图")
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
        help="显示版本并退出",
    )
    return parser


def _resolve_inputs(args: argparse.Namespace) -> tuple[float, list[float], float]:
    interactive = args.interactive or sys.stdin.isatty()

    if args.demo:
        demo = demo_inputs()
        args.unit = "1/nm"
        args.direction = "in"
        args.wavelength = None
        print("内置演示：t=242 nm, xi=194 nm, n1=2, R_B=3 nm^-1, 200 kV。")
        return demo["rb_input"], demo["fringes"], demo["voltage_kv"]

    rb = args.rb
    fringes = parse_float_list(args.fringes) if args.fringes else None
    voltage = args.voltage

    if voltage is None:
        if args.interactive and args.wavelength is None:
            voltage = prompt_float("加速电压 (kV)", DEFAULT_VOLTAGE_KV)
        else:
            voltage = DEFAULT_VOLTAGE_KV

    if rb is None:
        if not interactive:
            raise CbedError(
                "缺少 --rb。非交互环境请用命令行参数；"
                "交互输入请加 --interactive。"
            )
        unit_label = UNIT_LABEL[args.unit]
        while True:
            rb = prompt_float(f"R_B（透射盘到衍射盘距离，单位 {unit_label}）")
            if rb > 0:
                break
            print("  必须为正数。")

    if fringes is None:
        if not interactive:
            raise CbedError(
                "缺少 --fringes。非交互环境请用命令行参数；"
                "交互输入请加 --interactive。"
            )
        fringes = prompt_fringes()

    if len(fringes) < 2:
        raise CbedError("至少需要 2 个暗条纹位置 ΔR。")
    return rb, fringes, voltage


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except Exception:
                pass

    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        rb, fringes, voltage = _resolve_inputs(args)
        if args.unit == "mm" and args.camera_length is None:
            if args.interactive or sys.stdin.isatty():
                args.camera_length = prompt_float("相机长度 (mm)")
            else:
                raise CbedError("--unit mm 需要 --camera-length。")
        if args.unit == "px" and args.scale is None:
            if args.interactive or sys.stdin.isatty():
                args.scale = prompt_float("像素标定 (nm^-1/px)")
            else:
                raise CbedError("--unit px 需要 --scale。")

        analysis = analyse(
            rb,
            fringes,
            voltage_kv=voltage,
            wavelength_nm=args.wavelength,
            unit=args.unit,
            direction=args.direction,
            camera_length_mm=args.camera_length,
            scale_nm_inv_per_px=args.scale,
            max_n1=args.max_n1,
            forced_n1=args.n1,
            min_r2=args.min_r2,
        )
    except CbedError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2
    except EOFError:
        print(
            "错误: 交互输入不可用；请用 --rb、--fringes 和 --voltage 提供参数。",
            file=sys.stderr,
        )
        return 2

    print(format_report(analysis, plot=not args.no_plot))

    try:
        if args.json:
            write_json(args.json, analysis)
            print(f"JSON: {args.json}")
        if args.csv:
            write_csv(args.csv, analysis)
            print(f"CSV : {args.csv}")
    except OSError as exc:
        print(f"错误: 无法写入文件: {exc}", file=sys.stderr)
        return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
