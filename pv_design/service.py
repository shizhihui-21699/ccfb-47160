"""服务门面：输入校验 + 串联计算 + 通道分配的一站式入口。"""

from __future__ import annotations

from dataclasses import dataclass

from .allocator import AllocationResult, allocate
from .models import DesignInput
from .string_calc import (
    StringDesign,
    build_string_design,
    choose_modules_per_string,
    compute_window,
)


class DesignError(ValueError):
    """设计不可行（无可行串块数、通道/功率不足等）。"""


@dataclass(frozen=True)
class DesignResult:
    """一次完整设计的输出。"""

    string_design: StringDesign
    allocation: AllocationResult

    @property
    def warnings(self) -> tuple[str, ...]:
        return self.allocation.warnings


def design_strings(inp: DesignInput) -> DesignResult:
    """执行组串设计。

    流程：
      1. 输入合法性校验；
      2. 计算串块数可行窗口（低温 Voc / 低温 Vmp / 高温 Vmp 三条约束）；
      3. 自动或按指定值选定串块数并生成各温度工况电压快照；
      4. 屋面朝向分组、自动定台数、MPPT 通道分配与电流校核；
      5. 汇总告警（容配比、尾料等）。
    """
    _validate(inp)

    try:
        window = compute_window(inp.module, inp.inverter, inp.climate)
    except ValueError as exc:
        raise DesignError(str(exc)) from exc

    if inp.target_modules_per_string is None:
        n = choose_modules_per_string(inp.module, inp.inverter, window)
    else:
        n = inp.target_modules_per_string
        if not window.contains(n):
            raise DesignError(
                f"指定串块数 {n} 超出可行窗口 [{window.n_min}, {window.n_max}]"
            )

    string_design = build_string_design(inp.module, inp.inverter, inp.climate, n)

    try:
        allocation = allocate(
            module=inp.module,
            inverter=inp.inverter,
            roof_areas=inp.roof_areas,
            string_design=string_design,
            azimuth_tolerance_deg=inp.azimuth_tolerance_deg,
            dc_ac_ratio_min=inp.dc_ac_ratio_min,
            dc_ac_ratio_max=inp.dc_ac_ratio_max,
        )
    except ValueError as exc:
        raise DesignError(str(exc)) from exc

    return DesignResult(string_design=string_design, allocation=allocation)


def _validate(inp: DesignInput) -> None:
    if inp.climate.t_min_c >= inp.climate.t_max_c:
        raise DesignError("极端最低气温必须低于极端最高气温")
    if not inp.roof_areas:
        raise DesignError("至少需要一个屋面分区")
    for area in inp.roof_areas:
        if area.module_count <= 0:
            raise DesignError(f"屋面分区 {area.name} 组件数必须为正")
    if inp.module.gamma_voc >= 0 or inp.module.gamma_vmp >= 0:
        raise DesignError("电压温度系数应为负值（温度越低电压越高）")
    if inp.inverter.mppt_min_v >= inp.inverter.max_dc_v:
        raise DesignError("逆变器 MPPT 下限必须低于最大直流电压")
    if inp.target_modules_per_string is not None and inp.target_modules_per_string < 1:
        raise DesignError("指定串块数必须 >= 1")
    if not (0 < inp.dc_ac_ratio_min <= inp.dc_ac_ratio_max):
        raise DesignError("容配比区间非法，需满足 0 < min <= max")
