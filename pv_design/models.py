"""领域模型：组件、逆变器、屋面分区、气象与设计输入。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PVModule:
    """光伏组件（STC 标准测试条件下的铭牌参数）。"""

    model: str
    pmax_w: float            # 峰值功率 W
    vmp_v: float             # 最大功率点电压 V
    imp_a: float             # 最大功率点电流 A
    voc_v: float             # 开路电压 V
    isc_a: float             # 短路电流 A
    gamma_voc: float         # Voc 温度系数，1/℃，负值（如 -0.0027 表示 -0.27%/℃）
    gamma_vmp: float         # Vmp 温度系数，1/℃，负值
    length_mm: float = 0.0
    width_mm: float = 0.0

    @property
    def area_m2(self) -> float | None:
        if self.length_mm > 0 and self.width_mm > 0:
            return self.length_mm * self.width_mm / 1e6
        return None


@dataclass(frozen=True)
class Inverter:
    """组串式逆变器直流侧参数。"""

    model: str
    rated_power_w: float                 # 额定交流功率 W
    mppt_min_v: float                    # MPPT 电压下限 V
    mppt_max_v: float                    # MPPT 电压上限 V
    mppt_rated_v: float                  # 额定/最佳 MPPT 电压 V，用于自动选串电压
    max_dc_v: float                      # 最大直流输入电压 V
    n_mppt: int                          # MPPT 跟踪通道数
    strings_per_mppt: int                # 每通道最大并联串数
    max_input_current_per_mppt_a: float  # 每通道最大工作电流 A
    max_short_circuit_per_mppt_a: float  # 每通道最大短路电流 A

    @property
    def max_strings(self) -> int:
        return self.n_mppt * self.strings_per_mppt


@dataclass(frozen=True)
class RoofArea:
    """屋面一个朝向区域。

    方位角约定：正南为 0°，偏东为负、偏西为正，正北为 ±180°。
    """

    name: str
    azimuth_deg: float
    tilt_deg: float
    module_count: int


@dataclass(frozen=True)
class Climate:
    """当地极端气温。"""

    t_min_c: float   # 极端最低气温（用于开路电压校核）
    t_max_c: float   # 极端最高气温（用于工作电压下限校核）


@dataclass(frozen=True)
class DesignInput:
    """组串设计的完整输入。"""

    module: PVModule
    inverter: Inverter
    climate: Climate
    roof_areas: tuple[RoofArea, ...]
    target_modules_per_string: int | None = None  # 不指定则按额定 MPPT 电压自动选
    dc_ac_ratio_min: float = 1.0                  # 容配比告警下限
    dc_ac_ratio_max: float = 1.3                  # 容配比告警上限
    azimuth_tolerance_deg: float = 5.0            # 方位角分组容差
