"""电压-温度修正。

晶体硅组件电压随温度线性变化（厂家给出的温度系数在工程温区内按线性处理）：
    V(T) = V_stc * (1 + gamma * (T - 25))
gamma 为负值，因此温度越低电压越高，这是串联块数受低温约束的根因。
"""

from __future__ import annotations

from .models import PVModule

STC_TEMP_C = 25.0


def voc_at_temp(module: PVModule, temp_c: float) -> float:
    """指定温度下的组件开路电压。"""
    return module.voc_v * (1.0 + module.gamma_voc * (temp_c - STC_TEMP_C))


def vmp_at_temp(module: PVModule, temp_c: float) -> float:
    """指定温度下的组件最大功率点电压。"""
    return module.vmp_v * (1.0 + module.gamma_vmp * (temp_c - STC_TEMP_C))
