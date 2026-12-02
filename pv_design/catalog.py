"""虚构的组件/逆变器参数库（数值参照市面主流档位设定，非真实厂家铭牌）。

设计服务的输入不依赖本库——这里只是给演示和测试提供一组自洽的样例。
"""

from __future__ import annotations

from .models import Inverter, PVModule

# ---------------------------------------------------------------- 组件

MODULE_JKM_550M = PVModule(
    model="(虚构) JKM-550M 单晶 PERC",
    pmax_w=550.0,
    vmp_v=42.10,
    imp_a=13.07,
    voc_v=49.80,
    isc_a=13.90,
    gamma_voc=-0.0027,   # -0.27 %/℃
    gamma_vmp=-0.0031,  # -0.31 %/℃
    length_mm=2278,
    width_mm=1134,
)

MODULE_TSM_600N = PVModule(
    model="(虚构) TSM-600N TOPCon",
    pmax_w=600.0,
    vmp_v=44.20,
    imp_a=13.58,
    voc_v=52.10,
    isc_a=14.35,
    gamma_voc=-0.0025,   # -0.25 %/℃
    gamma_vmp=-0.0029,  # -0.29 %/℃
    length_mm=2382,
    width_mm=1134,
)

# ---------------------------------------------------------------- 逆变器

INV_SG110CX = Inverter(
    model="(虚构) SG-110CX 110kW",
    rated_power_w=110_000.0,
    mppt_min_v=200.0,
    mppt_max_v=1000.0,
    mppt_rated_v=600.0,
    max_dc_v=1000.0,
    n_mppt=10,
    strings_per_mppt=2,
    max_input_current_per_mppt_a=30.0,
    max_short_circuit_per_mppt_a=36.0,
)

INV_SG50CX = Inverter(
    model="(虚构) SG-50CX 50kW",
    rated_power_w=50_000.0,
    mppt_min_v=200.0,
    mppt_max_v=1000.0,
    mppt_rated_v=600.0,
    max_dc_v=1000.0,
    n_mppt=6,
    strings_per_mppt=2,
    max_input_current_per_mppt_a=30.0,
    max_short_circuit_per_mppt_a=36.0,
)

MODULES = (MODULE_JKM_550M, MODULE_TSM_600N)
INVERTERS = (INV_SG110CX, INV_SG50CX)
