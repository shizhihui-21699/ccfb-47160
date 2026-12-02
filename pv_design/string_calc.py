"""串联块数计算：确定满足电压约束的串联块数窗口。

约束有三条（工程上常用的校核口径）：
  1. 极低温开路电压：n * Voc(t_min) <= 逆变器最大直流电压 Vdc,max
     —— 最严格的低温约束，组件冷态开路时绝不能击穿逆变器。
  2. 极低温工作电压：n * Vmp(t_min) <= MPPT 上限
     —— 冷天带载工作时电压不能跑出跟踪范围（部分厂家不强制，作为校核项保留）。
  3. 极高温工作电压：n * Vmp(t_max) >= MPPT 下限
     —— 热天 Vmp 最低，保证中午高温满发时仍在跟踪窗口内。

输出可行区间 [n_min, n_max]；若区间为空则该组件/逆变器/气温组合不可行。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .models import Climate, Inverter, PVModule
from .temperature import vmp_at_temp, voc_at_temp

# 浮点比较留 1e-9 的余量，避免边界值被误判
_EPS = 1e-9


@dataclass(frozen=True)
class VoltageCheckpoint:
    """一个温度工况点的组件/串电压快照，供报告展示。"""

    temp_c: float
    voc_module_v: float
    vmp_module_v: float
    voc_string_v: float   # 按最终选定 n 折算
    vmp_string_v: float


@dataclass(frozen=True)
class StringWindow:
    """串联块数可行窗口及边界依据。"""

    n_min: int
    n_max: int
    limit_cold_voc: int          # 约束1 给出的上限
    limit_cold_vmp: int          # 约束2 给出的上限
    limit_hot_vmp: int           # 约束3 给出的下限
    voc_cold_v: float            # 极低温单块 Voc
    vmp_cold_v: float            # 极低温单块 Vmp
    vmp_hot_v: float             # 极高温单块 Vmp

    def contains(self, n: int) -> bool:
        return self.n_min <= n <= self.n_max


def compute_window(module: PVModule, inverter: Inverter, climate: Climate) -> StringWindow:
    """计算串联块数可行窗口。"""
    voc_cold = voc_at_temp(module, climate.t_min_c)
    vmp_cold = vmp_at_temp(module, climate.t_min_c)
    vmp_hot = vmp_at_temp(module, climate.t_max_c)

    if vmp_hot <= 0 or vmp_cold <= 0 or voc_cold <= 0:
        raise ValueError("温度修正后出现非正电压，请检查温度系数与极端气温输入")

    # 上限（低温）：n <= 限值 / 单块电压，向下取整
    limit_cold_voc = math.floor(inverter.max_dc_v / voc_cold + _EPS)
    limit_cold_vmp = math.floor(inverter.mppt_max_v / vmp_cold + _EPS)
    n_max = min(limit_cold_voc, limit_cold_vmp)

    # 下限（高温）：n >= MPPT 下限 / 热天单块 Vmp，向上取整
    limit_hot_vmp = math.ceil(inverter.mppt_min_v / vmp_hot - _EPS)
    n_min = limit_hot_vmp

    if n_max < n_min:
        raise ValueError(
            "串联块数无可行解："
            f"低温上限 n<={n_max}（Voc 约束 {limit_cold_voc}、冷 Vmp 约束 {limit_cold_vmp}），"
            f"高温下限 n>={n_min}（热 Vmp 约束 {limit_hot_vmp}）。"
            "可换用 MPPT 窗口更宽的逆变器或复核极端气温。"
        )
    if n_min < 1:
        n_min = 1

    return StringWindow(
        n_min=n_min,
        n_max=n_max,
        limit_cold_voc=limit_cold_voc,
        limit_cold_vmp=limit_cold_vmp,
        limit_hot_vmp=limit_hot_vmp,
        voc_cold_v=voc_cold,
        vmp_cold_v=vmp_cold,
        vmp_hot_v=vmp_hot,
    )


def choose_modules_per_string(
    module: PVModule, inverter: Inverter, window: StringWindow
) -> int:
    """在可行窗口内挑选串块数。

    策略：让 STC 下整串 Vmp 尽量贴近逆变器额定 MPPT 电压（整机效率通常在该点附近最优），
    但不突破低温上限。若理想点超出窗口，则取窗口内最接近的一档。
    """
    ideal = inverter.mppt_rated_v / module.vmp_v
    ideal_floor = math.floor(ideal + _EPS)
    ideal_ceil = math.ceil(ideal - _EPS)

    candidates = [ideal_floor, ideal_ceil, window.n_max, window.n_min]
    feasible = [n for n in candidates if window.contains(n)]
    # 以整串 STC Vmp 与额定 MPPT 电压的偏差最小为目标
    return min(
        feasible,
        key=lambda n: abs(n * module.vmp_v - inverter.mppt_rated_v),
    )


@dataclass(frozen=True)
class StringDesign:
    """最终选定的串块数及关键电压校核结果。"""

    modules_per_string: int
    window: StringWindow
    cold: VoltageCheckpoint
    hot: VoltageCheckpoint
    stc: VoltageCheckpoint

    def string_power_w(self, module: PVModule) -> float:
        """单串 STC 峰值功率 W。"""
        return module.pmax_w * self.modules_per_string


def build_string_design(
    module: PVModule, inverter: Inverter, climate: Climate, n: int
) -> StringDesign:
    """根据选定串块数 n 生成完整电压校核快照。"""
    window = compute_window(module, inverter, climate)
    if not window.contains(n):
        raise ValueError(
            f"串块数 {n} 不在可行窗口 [{window.n_min}, {window.n_max}] 内"
        )

    def checkpoint(temp_c: float) -> VoltageCheckpoint:
        return VoltageCheckpoint(
            temp_c=temp_c,
            voc_module_v=voc_at_temp(module, temp_c),
            vmp_module_v=vmp_at_temp(module, temp_c),
            voc_string_v=voc_at_temp(module, temp_c) * n,
            vmp_string_v=vmp_at_temp(module, temp_c) * n,
        )

    return StringDesign(
        modules_per_string=n,
        window=window,
        cold=checkpoint(climate.t_min_c),
        hot=checkpoint(climate.t_max_c),
        stc=checkpoint(25.0),
    )
