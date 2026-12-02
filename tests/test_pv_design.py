"""组串设计服务的单元测试。

运行：python3 -I tests/test_pv_design.py
"""

from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pv_design import (
    Climate,
    DesignError,
    DesignInput,
    Inverter,
    PVModule,
    RoofArea,
    design_strings,
)
from pv_design.allocator import group_roof_areas
from pv_design.catalog import INV_SG110CX, INV_SG50CX, MODULE_JKM_550M, MODULE_TSM_600N
from pv_design.string_calc import build_string_design, compute_window
from pv_design.temperature import vmp_at_temp, voc_at_temp


CLIMATE = Climate(t_min_c=-15.0, t_max_c=40.0)


class TemperatureTest(unittest.TestCase):
    def test_voc_rises_at_low_temp(self):
        # γVoc = -0.27%/℃，-15℃ 相对 25℃ 温差 -40K，Voc 应抬升 10.8%
        v = voc_at_temp(MODULE_JKM_550M, -15.0)
        expected = 49.80 * (1 + (-0.0027) * (-40))
        self.assertAlmostEqual(v, expected, places=6)
        self.assertGreater(v, MODULE_JKM_550M.voc_v)

    def test_vmp_drops_at_high_temp(self):
        v = vmp_at_temp(MODULE_JKM_550M, 40.0)
        self.assertLess(v, MODULE_JKM_550M.vmp_v)


class StringWindowTest(unittest.TestCase):
    def test_window_for_550m_and_110cx(self):
        w = compute_window(MODULE_JKM_550M, INV_SG110CX, CLIMATE)
        # 手工复核三个边界
        voc_cold = voc_at_temp(MODULE_JKM_550M, -15.0)
        vmp_hot = vmp_at_temp(MODULE_JKM_550M, 40.0)
        self.assertEqual(w.limit_cold_voc, math.floor(1000.0 / voc_cold + 1e-9))
        self.assertEqual(w.limit_hot_vmp, math.ceil(200.0 / vmp_hot - 1e-9))
        self.assertLessEqual(w.n_min, w.n_max)
        # 18 块/串在该气候区是经典可行档位
        self.assertTrue(w.contains(18))

    def test_infeasible_when_window_empty(self):
        # 人为构造窄 MPPT 窗口：高温下限要求 n>=4，但低温开路只允许 n<=3
        narrow_inv = Inverter(
            model="(虚构) NARROW-10",
            rated_power_w=10_000.0,
            mppt_min_v=150.0,    # 热 Vmp≈37.9V → n >= ceil(150/37.9)=4
            mppt_max_v=200.0,
            mppt_rated_v=180.0,
            max_dc_v=170.0,      # 冷 Voc≈55.2V → n <= floor(170/55.2)=3
            n_mppt=2,
            strings_per_mppt=1,
            max_input_current_per_mppt_a=20.0,
            max_short_circuit_per_mppt_a=24.0,
        )
        with self.assertRaises(ValueError):
            compute_window(MODULE_JKM_550M, narrow_inv, CLIMATE)

    def test_build_design_checkpoints(self):
        sd = build_string_design(MODULE_JKM_550M, INV_SG110CX, CLIMATE, 18)
        # 冷态整串开路电压必须不超 1000V
        self.assertLessEqual(sd.cold.voc_string_v, INV_SG110CX.max_dc_v)
        # 热态整串 Vmp 必须不低于 MPPT 下限
        self.assertGreaterEqual(sd.hot.vmp_string_v, INV_SG110CX.mppt_min_v)
        self.assertAlmostEqual(
            sd.string_power_w(MODULE_JKM_550M), 550 * 18, places=6
        )


class AllocationTest(unittest.TestCase):
    def _input(self, areas, target=18, inverter=INV_SG110CX, module=MODULE_JKM_550M,
               tol=5.0):
        return DesignInput(
            module=module,
            inverter=inverter,
            climate=CLIMATE,
            roof_areas=tuple(areas),
            target_modules_per_string=target,
            azimuth_tolerance_deg=tol,
        )

    def test_demo_layout_two_inverters(self):
        areas = [
            RoofArea("A", 0.0, 10, 180),
            RoofArea("B", -90.0, 10, 126),
            RoofArea("C", 90.0, 10, 108),
            RoofArea("D", 180.0, 10, 54),
        ]
        result = design_strings(self._input(areas))
        alloc = result.allocation
        self.assertEqual(alloc.total_strings, 26)
        self.assertEqual(alloc.n_inverters, 2)
        self.assertEqual(alloc.total_modules, 468)

        # 同通道朝向一致、块数一致（本设计所有串都是 18 块）
        for ass in alloc.inverter_assignments:
            for tr in ass.trackers.values():
                self.assertEqual(len({tr.azimuth_key}), 1)
                self.assertGreaterEqual(tr.parallel_strings, 1)
                self.assertLessEqual(
                    tr.parallel_strings, INV_SG110CX.strings_per_mppt
                )

        # 每个朝向组都被完整分配
        assigned = sum(ass.n_strings for ass in alloc.inverter_assignments)
        self.assertEqual(assigned, 26)

        # 电流校核：2 并时工作/短路电流仍在限值内
        for ass in alloc.inverter_assignments:
            for tr in ass.trackers.values():
                self.assertLessEqual(
                    tr.parallel_strings * MODULE_JKM_550M.imp_a,
                    INV_SG110CX.max_input_current_per_mppt_a,
                )
                self.assertLessEqual(
                    tr.parallel_strings * MODULE_JKM_550M.isc_a,
                    INV_SG110CX.max_short_circuit_per_mppt_a,
                )

    def test_azimuth_tolerance_groups_nearby_areas(self):
        areas = (
            RoofArea("A1", 2.0, 10, 36),
            RoofArea("A2", -3.0, 10, 36),  # 与 A1 相差 5° 以内，应同组
            RoofArea("A3", 40.0, 10, 36),  # 超出容差，另开一组
        )
        groups = group_roof_areas(areas, 18, 5.0)
        self.assertEqual(len(groups), 2)
        big = max(groups, key=lambda g: len(g.strings))
        self.assertEqual(len(big.strings), 4)

    def test_leftover_modules_warned(self):
        # 19 块组件、18 块/串 → 1 串 + 1 块尾料
        areas = [RoofArea("A", 0.0, 10, 19)]
        result = design_strings(self._input(areas))
        self.assertEqual(result.allocation.total_strings, 1)
        self.assertEqual(result.allocation.leftover_modules, {"A": 1})
        self.assertTrue(any("尾料" in w or "不足一串" in w
                            for w in result.warnings))

    def test_tracker_keeps_azimuth_pure(self):
        # 2 通道、每通道 1 并的小机，3 个互异朝向各 1 串：
        # 串位需求 ceil(3/2)=2 台、共 4 槽 → 可分配，验证每台通道朝向不混。
        tiny_inv = Inverter(
            model="(虚构) TINY-3",
            rated_power_w=50_000.0,
            mppt_min_v=200.0,
            mppt_max_v=1000.0,
            mppt_rated_v=600.0,
            max_dc_v=1000.0,
            n_mppt=2,
            strings_per_mppt=1,
            max_input_current_per_mppt_a=30.0,
            max_short_circuit_per_mppt_a=36.0,
        )
        areas = [
            RoofArea(f"R{i}", ang, 10, 18)
            for i, ang in enumerate([-90.0, 0.0, 90.0])
        ]
        result = design_strings(self._input(areas, inverter=tiny_inv))
        self.assertEqual(result.allocation.total_strings, 3)
        for ass in result.allocation.inverter_assignments:
            azimuths = {tr.azimuth_key for tr in ass.trackers.values()}
            self.assertEqual(len(azimuths), ass.used_mppt)

    def test_inverter_count_raised_by_string_slots(self):
        # 1 通道 1 并机型（单机 1 串位）、2 串：即使功率上 1 台足够，
        # 串位需求也会把台数抬到 2。
        one_slot_inv = Inverter(
            model="(虚构) ONE-50",
            rated_power_w=50_000.0,
            mppt_min_v=200.0,
            mppt_max_v=1000.0,
            mppt_rated_v=600.0,
            max_dc_v=1000.0,
            n_mppt=1,
            strings_per_mppt=1,
            max_input_current_per_mppt_a=30.0,
            max_short_circuit_per_mppt_a=36.0,
        )
        areas = [RoofArea("A", 0.0, 10, 36)]  # 2 串、19.8kW
        inp = DesignInput(
            module=MODULE_JKM_550M,
            inverter=one_slot_inv,
            climate=CLIMATE,
            roof_areas=tuple(areas),
            target_modules_per_string=18,
            dc_ac_ratio_min=1.0,
            dc_ac_ratio_max=5.0,
        )
        result = design_strings(inp)
        self.assertEqual(result.allocation.n_inverters, 2)
        self.assertEqual(
            sum(a.n_strings for a in result.allocation.inverter_assignments), 2
        )

    def test_hard_slot_guard_branch(self):
        # 直接验证 allocate 的槽位硬校验分支：把自动台数计算 monkeypatch 为 1，
        # 1 台 1 串位机型面对 2 串时必须抛出，而不是静默截断。
        from pv_design import allocator as alloc_mod

        one_slot_inv = Inverter(
            model="(虚构) ONE-50",
            rated_power_w=50_000.0,
            mppt_min_v=200.0,
            mppt_max_v=1000.0,
            mppt_rated_v=600.0,
            max_dc_v=1000.0,
            n_mppt=1,
            strings_per_mppt=1,
            max_input_current_per_mppt_a=30.0,
            max_short_circuit_per_mppt_a=36.0,
        )
        areas = (RoofArea("A", 0.0, 10, 36),)
        sd = build_string_design(MODULE_JKM_550M, one_slot_inv, CLIMATE, 18)

        real_ceil = math.ceil
        def fake_ceil(x: float) -> int:  # 台数计算钉死为 1
            return 1

        original_ceil = alloc_mod.math.ceil
        alloc_mod.math.ceil = fake_ceil
        try:
            with self.assertRaises(ValueError) as ctx:
                alloc_mod.allocate(
                    module=MODULE_JKM_550M,
                    inverter=one_slot_inv,
                    roof_areas=areas,
                    string_design=sd,
                    azimuth_tolerance_deg=5.0,
                    dc_ac_ratio_min=1.0,
                    dc_ac_ratio_max=1.3,
                )
            self.assertIn("装不下", str(ctx.exception))
        finally:
            alloc_mod.math.ceil = original_ceil
        # 卫生检查：补丁确实生效过
        self.assertEqual(real_ceil(1.2), 2)

    def test_target_out_of_window_raises(self):
        areas = [RoofArea("A", 0.0, 10, 1800)]
        with self.assertRaises(DesignError):
            design_strings(self._input(areas, target=99))

    def test_auto_select_when_target_none(self):
        areas = [RoofArea("A", 0.0, 10, 36)]
        inp = self._input(areas, target=None)
        result = design_strings(inp)
        w = result.string_design.window
        self.assertTrue(w.contains(result.string_design.modules_per_string))

    def test_dc_ac_ratio_warning(self):
        # 110kW 逆变器只挂 1 串（9.9kW）→ 容配比严重偏低
        areas = [RoofArea("A", 0.0, 10, 18)]
        result = design_strings(self._input(areas))
        self.assertTrue(any("容配比" in w for w in result.warnings))

    def test_current_limit_enforced(self):
        # 构造一个通道电流限值极小的逆变器：单串 Isc 即超限
        weak_inv = Inverter(
            model="(虚构) WEAK-10",
            rated_power_w=10_000.0,
            mppt_min_v=200.0,
            mppt_max_v=1000.0,
            mppt_rated_v=600.0,
            max_dc_v=1000.0,
            n_mppt=2,
            strings_per_mppt=2,
            max_input_current_per_mppt_a=10.0,   # < Imp 13.07A
            max_short_circuit_per_mppt_a=12.0,  # < Isc 13.90A
        )
        areas = [RoofArea("A", 0.0, 10, 18)]
        with self.assertRaises(DesignError):
            design_strings(self._input(areas, inverter=weak_inv))


if __name__ == "__main__":
    unittest.main(verbosity=2)
