"""MPPT 通道与屋面分区的分配算法。

规则（对应设计任务里的硬约束）：
  1. 同一跟踪通道（MPPT）下，各串的块数必须一致、朝向必须一致；
  2. 屋面按方位角分组（容差内视为同一朝向），不同朝向的串只能落到不同通道；
  3. 每通道并联串数、并联工作电流/短路电流不得超过逆变器限值；
  4. 逆变器台数自动取「通道数、串数、容配比功率」三项需求的最大值；
  5. 分配采用组内轮询、全局选当前最轻载且可容纳的逆变器，尽量均衡各机负载；
  6. 分区分完后剩余不足一串的组件作为尾料告警，不静默丢弃。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .models import Inverter, PVModule, RoofArea
from .string_calc import StringDesign


# ---------------------------------------------------------------- 结果数据结构

@dataclass
class TrackerAssignment:
    """一个 MPPT 通道的占用情况。"""

    tracker_index: int          # 1 起编号
    azimuth_key: float          # 通道朝向（分组基准方位角）
    area_names: list[str] = field(default_factory=list)
    string_ids: list[str] = field(default_factory=list)
    parallel_strings: int = 0


@dataclass
class InverterAssignment:
    """一台逆变器的完整接线方案。"""

    inverter_index: int
    inverter: Inverter
    trackers: dict[int, TrackerAssignment] = field(default_factory=dict)
    string_ids: list[str] = field(default_factory=list)
    dc_power_w: float = 0.0
    n_strings: int = 0

    @property
    def used_mppt(self) -> int:
        return len(self.trackers)

    @property
    def dc_ac_ratio(self) -> float:
        return self.dc_power_w / self.inverter.rated_power_w


@dataclass
class GroupedStrings:
    """一个朝向分组拆出的串。"""

    azimuth_key: float
    label: str
    strings: list[str]            # 串编号
    area_of_string: dict[str, str]
    leftover_modules: dict[str, int]  # 区域名 -> 不足一串的尾料


# ---------------------------------------------------------------- 方位分组

def _azimuth_label(azimuth_deg: float) -> str:
    """方位角转中文朝向（正南 0°，东负西正）。"""
    a = ((azimuth_deg + 180.0) % 360.0) - 180.0
    if -22.5 <= a < 22.5:
        return "正南"
    if 22.5 <= a < 67.5:
        return "南偏西"
    if 67.5 <= a < 112.5:
        return "正西"
    if 112.5 <= a <= 180.0 or -180.0 <= a < -157.5:
        return "正北"
    if -112.5 <= a < -67.5:
        return "正东"
    return "南偏东" if -67.5 <= a < -22.5 else "北偏"


def group_roof_areas(
    roof_areas: tuple[RoofArea, ...],
    modules_per_string: int,
    azimuth_tolerance_deg: float,
) -> list[GroupedStrings]:
    """按方位角容差把屋面分区分组，并把每区组件拆成整串 + 尾料。"""
    # 简单就近聚类：按方位角排序后，相邻差值超过容差即另开一组
    ordered = sorted(roof_areas, key=lambda r: r.azimuth_deg)
    groups: list[list[RoofArea]] = []
    for area in ordered:
        if not groups:
            groups.append([area])
            continue
        ref = sum(r.azimuth_deg for r in groups[-1]) / len(groups[-1])
        if abs(area.azimuth_deg - ref) <= azimuth_tolerance_deg:
            groups[-1].append(area)
        else:
            groups.append([area])

    result: list[GroupedStrings] = []
    for gi, members in enumerate(groups, start=1):
        key = sum(r.azimuth_deg for r in members) / len(members)
        strings: list[str] = []
        area_of: dict[str, str] = {}
        leftover: dict[str, int] = {}
        for area in members:
            n_full, rem = divmod(area.module_count, modules_per_string)
            for k in range(1, n_full + 1):
                sid = f"{area.name}-S{k:02d}"
                strings.append(sid)
                area_of[sid] = area.name
            if rem:
                leftover[area.name] = rem
        label = _azimuth_label(key)
        result.append(
            GroupedStrings(
                azimuth_key=key,
                label=f"G{gi}-{label}",
                strings=strings,
                area_of_string=area_of,
                leftover_modules=leftover,
            )
        )
    # 串数多的组先分配（大件优先，利于装箱均衡）
    result.sort(key=lambda g: len(g.strings), reverse=True)
    return result


# ---------------------------------------------------------------- 单机分配状态

class _InverterState:
    """分配过程中一台逆变器的可变状态。

    注意：同一朝向可以占用多个 MPPT 通道——硬约束只是「同一通道内各串
    朝向、块数一致」，并不禁止两个通道都朝正南。通道并满或电流到限时
    为该朝向新开下一个通道。
    """

    def __init__(self, index: int, inverter: Inverter):
        self.index = index
        self.inverter = inverter
        # tracker_index -> TrackerAssignment
        self.trackers: dict[int, TrackerAssignment] = {}
        # 朝向 -> 已服务该朝向的通道编号列表
        self.trackers_by_azimuth: dict[float, list[int]] = {}
        self.string_ids: list[str] = []
        self.dc_power_w = 0.0
        self._next_free_tracker = 1

    @property
    def n_strings(self) -> int:
        return len(self.string_ids)

    @staticmethod
    def _parallel_ok(inverter: Inverter, module: PVModule, parallel: int) -> bool:
        """并联到 parallel 串时电流是否仍在通道限值内。"""
        if parallel > inverter.strings_per_mppt:
            return False
        if parallel * module.imp_a > inverter.max_input_current_per_mppt_a:
            return False
        if parallel * module.isc_a > inverter.max_short_circuit_per_mppt_a:
            return False
        return True

    def can_take(
        self,
        azimuth_key: float,
        module: PVModule,
    ) -> tuple[bool, str]:
        """判断能否再接收一个给定朝向的串，并给出拒绝原因。"""
        if self.n_strings >= self.inverter.max_strings:
            return False, "串位已满（通道数×每通道并联数）"

        # 已有同朝向通道：找一个还能再并一串的
        for tidx in self.trackers_by_azimuth.get(azimuth_key, ()):
            tracker = self.trackers[tidx]
            if self._parallel_ok(self.inverter, module, tracker.parallel_strings + 1):
                return True, ""

        # 现有通道都装不下，尝试新开通道
        if len(self.trackers) >= self.inverter.n_mppt:
            return False, "空闲 MPPT 通道不足（同朝向通道已并满且无新通道可开）"
        if not self._parallel_ok(self.inverter, module, 1):
            return False, "单串工作/短路电流即超过通道限值"
        return True, ""

    def take(self, azimuth_key: float, string_id: str, area_name: str,
             module: PVModule, string_power_w: float) -> None:
        """把一个串装入本机。"""
        target_tidx: int | None = None
        # 优先并入现有同朝向、并联数最少且仍满足电流限值的通道
        candidates = [
            self.trackers[tidx]
            for tidx in self.trackers_by_azimuth.get(azimuth_key, ())
            if self._parallel_ok(
                self.inverter, module, self.trackers[tidx].parallel_strings + 1
            )
        ]
        if candidates:
            target_tidx = min(candidates, key=lambda t: t.parallel_strings).tracker_index
        else:
            target_tidx = self._next_free_tracker
            self._next_free_tracker += 1
            self.trackers[target_tidx] = TrackerAssignment(
                tracker_index=target_tidx, azimuth_key=azimuth_key
            )
            self.trackers_by_azimuth.setdefault(azimuth_key, []).append(target_tidx)

        tracker = self.trackers[target_tidx]
        tracker.parallel_strings += 1
        tracker.string_ids.append(string_id)
        if area_name not in tracker.area_names:
            tracker.area_names.append(area_name)
        self.string_ids.append(string_id)
        self.dc_power_w += string_power_w

    def snapshot(self) -> InverterAssignment:
        return InverterAssignment(
            inverter_index=self.index,
            inverter=self.inverter,
            trackers=dict(sorted(self.trackers.items())),
            string_ids=list(self.string_ids),
            dc_power_w=self.dc_power_w,
            n_strings=len(self.string_ids),
        )


# ---------------------------------------------------------------- 总分配入口

@dataclass(frozen=True)
class AllocationResult:
    inverter_assignments: tuple[InverterAssignment, ...]
    groups: tuple[GroupedStrings, ...]
    n_inverters: int
    total_strings: int
    total_modules: int
    leftover_modules: dict[str, int]
    warnings: tuple[str, ...]


def allocate(
    module: PVModule,
    inverter: Inverter,
    roof_areas: tuple[RoofArea, ...],
    string_design: StringDesign,
    azimuth_tolerance_deg: float,
    dc_ac_ratio_min: float,
    dc_ac_ratio_max: float,
) -> AllocationResult:
    """执行完整分配，返回每台逆变器的通道接线方案与告警。"""
    n = string_design.modules_per_string
    groups = group_roof_areas(roof_areas, n, azimuth_tolerance_deg)

    total_strings = sum(len(g.strings) for g in groups)
    total_modules = sum(r.module_count for r in roof_areas)
    if total_strings == 0:
        raise ValueError("所有屋面区域的组件数均不足以组成一串，请检查分区组件数")

    string_power_w = string_design.string_power_w(module)
    total_dc_power_w = total_strings * string_power_w

    # ---- 逆变器台数：串位、功率（按容配比上限放宽）两项需求取大 ----
    need_by_strings = math.ceil(total_strings / inverter.max_strings)
    # 容配比上限内一台机能吸收的最大直流功率
    acceptable_power_per_unit = inverter.rated_power_w * dc_ac_ratio_max
    need_by_power = math.ceil(total_dc_power_w / acceptable_power_per_unit - 1e-9)
    n_inverters = max(need_by_strings, need_by_power, 1)

    # ---- 前置可行性硬校验：总通道槽位至少要装得下全部串 ----
    total_tracker_slots = n_inverters * inverter.n_mppt
    if total_strings > total_tracker_slots * inverter.strings_per_mppt:
        raise ValueError(
            f"{n_inverters} 台逆变器共 {total_tracker_slots} 个通道、"
            f"每通道 {inverter.strings_per_mppt} 并，装不下 {total_strings} 串"
        )
    if total_dc_power_w > n_inverters * acceptable_power_per_unit:
        raise ValueError(
            f"直流侧 {total_dc_power_w/1000:.1f}kW 超过 {n_inverters} 台逆变器按容配比上限 "
            f"{dc_ac_ratio_max:.2f} 允许的 {n_inverters * acceptable_power_per_unit/1000:.1f}kW"
        )

    states = [_InverterState(i + 1, inverter) for i in range(n_inverters)]
    warnings: list[str] = []

    # ---- 逐串分配：组内轮询、全局选最轻载且可容纳的逆变器 ----
    for group in groups:
        cursor = 0
        for sid in group.strings:
            area_name = group.area_of_string[sid]
            # 从 cursor 起环形找一圈，候选里挑 dc 功率最轻载者
            ordered_states = [states[(cursor + k) % n_inverters] for k in range(n_inverters)]
            eligible = [
                st for st in ordered_states
                if st.can_take(group.azimuth_key, module)[0]
            ]
            if not eligible:
                # 理论上前置校验已覆盖，这里兜底并给出具体拒因
                reasons = "; ".join(
                    f"INV{st.index}: {st.can_take(group.azimuth_key, module)[1]}"
                    for st in states
                )
                raise ValueError(f"串 {sid}（{group.label}）无法分配：{reasons}")
            chosen = min(eligible, key=lambda st: (st.dc_power_w, st.n_strings))
            chosen.take(
                group.azimuth_key, sid, area_name, module, string_power_w
            )
            cursor = (states.index(chosen) + 1) % n_inverters

    # ---- 告警 ----
    overall_ratio = total_dc_power_w / (n_inverters * inverter.rated_power_w)
    if overall_ratio > dc_ac_ratio_max:
        warnings.append(
            f"总容配比 {overall_ratio:.3f} 超过上限 {dc_ac_ratio_max:.2f}"
        )
    if overall_ratio < dc_ac_ratio_min:
        warnings.append(
            f"总容配比 {overall_ratio:.3f} 低于下限 {dc_ac_ratio_min:.2f}，逆变器容量闲置"
        )
    for st in states:
        if st.dc_power_w > 0:
            r = st.dc_power_w / inverter.rated_power_w
            if r > dc_ac_ratio_max or r < dc_ac_ratio_min:
                warnings.append(
                    f"INV{st.index} 单机容配比 {r:.3f} 超出建议区间 "
                    f"[{dc_ac_ratio_min:.2f}, {dc_ac_ratio_max:.2f}]"
                )

    leftover: dict[str, int] = {}
    for g in groups:
        for area_name, rem in g.leftover_modules.items():
            leftover[area_name] = rem
            warnings.append(
                f"区域 {area_name} 有 {rem} 块组件不足一串（{n} 块/串），未纳入接线"
            )

    return AllocationResult(
        inverter_assignments=tuple(st.snapshot() for st in states),
        groups=tuple(groups),
        n_inverters=n_inverters,
        total_strings=total_strings,
        total_modules=total_modules - sum(leftover.values()),
        leftover_modules=leftover,
        warnings=tuple(warnings),
    )
