"""把设计结果渲染成中文纯文本报告（也可直接对接日志/打印）。"""

from __future__ import annotations

from .allocator import AllocationResult, InverterAssignment
from .models import DesignInput
from .service import DesignResult
from .string_calc import StringDesign, VoltageCheckpoint

_LINE = "=" * 72
_THIN = "-" * 72


def render_report(inp: DesignInput, result: DesignResult) -> str:
    """渲染完整设计报告。"""
    parts: list[str] = [
        _LINE,
        "光伏组串设计报告",
        _LINE,
        _section_inputs(inp),
        _section_window(inp, result.string_design),
        _section_checkpoints(result.string_design),
        _section_allocation(inp, result),
        _section_warnings(result.allocation.warnings),
        _LINE,
    ]
    return "\n".join(parts)


def _section_inputs(inp: DesignInput) -> str:
    m, inv, c = inp.module, inp.inverter, inp.climate
    lines = [
        "【1】输入参数",
        f"  组件：{m.model}  Pmax={m.pmax_w:.0f}W  Vmp={m.vmp_v:.2f}V  "
        f"Imp={m.imp_a:.2f}A  Voc={m.voc_v:.2f}V  Isc={m.isc_a:.2f}A",
        f"       γVoc={m.gamma_voc*100:.3f}%/℃  γVmp={m.gamma_vmp*100:.3f}%/℃",
        f"  逆变器：{inv.model}  额定={inv.rated_power_w/1000:.0f}kW  "
        f"Vdc,max={inv.max_dc_v:.0f}V  MPPT=[{inv.mppt_min_v:.0f},{inv.mppt_max_v:.0f}]V "
        f"额定点 {inv.mppt_rated_v:.0f}V",
        f"       MPPT 通道={inv.n_mppt}  每通道最多 {inv.strings_per_mppt} 并  "
        f"通道电流限 {inv.max_input_current_per_mppt_a:.0f}A / 短路 {inv.max_short_circuit_per_mppt_a:.0f}A",
        f"  极端气温：最低 {c.t_min_c:.0f}℃ / 最高 {c.t_max_c:.0f}℃",
        "  屋面分区：",
    ]
    for area in inp.roof_areas:
        lines.append(
            f"    - {area.name:<6} 方位角 {area.azimuth_deg:>+6.1f}°  "
            f"倾角 {area.tilt_deg:>4.1f}°  组件 {area.module_count} 块"
        )
    return "\n".join(lines)


def _section_window(inp: DesignInput, sd: StringDesign) -> str:
    w = sd.window
    lines = [
        "【2】串联块数可行窗口",
        f"  极低温 {inp.climate.t_min_c:.0f}℃ 单块电压："
        f"Voc={w.voc_cold_v:.2f}V  Vmp={w.vmp_cold_v:.2f}V",
        f"  极高温 {inp.climate.t_max_c:.0f}℃ 单块 Vmp={w.vmp_hot_v:.2f}V",
        f"  约束① 冷态开路 n·Voc ≤ {inp.inverter.max_dc_v:.0f}V  → n ≤ {w.limit_cold_voc}",
        f"  约束② 冷态工作 n·Vmp ≤ {inp.inverter.mppt_max_v:.0f}V  → n ≤ {w.limit_cold_vmp}",
        f"  约束③ 热态工作 n·Vmp ≥ {inp.inverter.mppt_min_v:.0f}V  → n ≥ {w.limit_hot_vmp}",
        f"  ★ 可行窗口：{w.n_min} ≤ n ≤ {w.n_max}，"
        f"本次选定 n = {sd.modules_per_string} 块/串",
    ]
    return "\n".join(lines)


def _section_checkpoints(sd: StringDesign) -> str:
    header = "  工况        温度     单块Voc   单块Vmp   整串Voc    整串Vmp"
    rows = [
        "【3】整串电压校核",
        header,
        "  " + _THIN[2:],
        _checkpoint_row("极低温", sd.cold),
        _checkpoint_row("STC", sd.stc),
        _checkpoint_row("极高温", sd.hot),
    ]
    return "\n".join(rows)


def _checkpoint_row(name: str, cp: VoltageCheckpoint) -> str:
    return (
        f"  {name:<6}  {cp.temp_c:>5.0f}℃  "
        f"{cp.voc_module_v:>7.2f}V {cp.vmp_module_v:>7.2f}V "
        f"{cp.voc_string_v:>8.2f}V {cp.vmp_string_v:>8.2f}V"
    )


def _section_allocation(inp: DesignInput, result: DesignResult) -> str:
    alloc = result.allocation
    n = result.string_design.modules_per_string
    lines = [
        "【4】逆变器与 MPPT 通道分配",
        f"  朝向分组 {len(alloc.groups)} 个，总串数 {alloc.total_strings}，"
        f"装机组件 {alloc.total_modules} 块，"
        f"直流 {alloc.total_strings * inp.module.pmax_w * n/1000:.1f}kW，"
        f"启用逆变器 {alloc.n_inverters} 台",
    ]
    for g in alloc.groups:
        lines.append(
            f"    {g.label}（方位角 {g.azimuth_key:+.1f}°）：{len(g.strings)} 串"
        )

    for ass in alloc.inverter_assignments:
        lines.append(_render_inverter(ass))
    return "\n".join(lines)


def _render_inverter(ass: InverterAssignment) -> str:
    lines = [
        _THIN,
        f"  INV{ass.inverter_index}  {ass.inverter.model}  "
        f"串数 {ass.n_strings}  占用通道 {ass.used_mppt}/{ass.inverter.n_mppt}  "
        f"直流 {ass.dc_power_w/1000:.1f}kW  容配比 {ass.dc_ac_ratio:.3f}",
        "    通道  朝向        并联串数  串编号",
    ]
    for tidx, tr in ass.trackers.items():
        ids = ", ".join(tr.string_ids)
        lines.append(
            f"    M{tidx:<3} {tr.azimuth_key:>+7.1f}°     {tr.parallel_strings} 并     {ids}"
        )
    return "\n".join(lines)


def _section_warnings(warnings: tuple[str, ...]) -> str:
    lines = ["【5】告警与提示"]
    if not warnings:
        lines.append("  无。所有硬约束通过，容配比与尾料检查正常。")
    else:
        for w in warnings:
            lines.append(f"  ⚠ {w}")
    return "\n".join(lines)
