"""演示：华北某屋面（四朝向分区）的组串设计全过程。

运行：python3 -I demo.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pv_design import (
    Climate,
    DesignError,
    DesignInput,
    RoofArea,
    design_strings,
)
from pv_design.catalog import INV_SG110CX, MODULE_JKM_550M
from pv_design.report import render_report


def main() -> None:
    # 华北某地：冬季极端 -15℃，屋面极端高温 40℃
    climate = Climate(t_min_c=-15.0, t_max_c=40.0)

    # 四块不同朝向的屋面区域（方位角：正南 0，东负西正）
    roof_areas = (
        RoofArea(name="A区", azimuth_deg=0.0,   tilt_deg=10.0, module_count=180),
        RoofArea(name="B区", azimuth_deg=-90.0, tilt_deg=10.0, module_count=126),
        RoofArea(name="C区", azimuth_deg=90.0,  tilt_deg=10.0, module_count=108),
        RoofArea(name="D区", azimuth_deg=180.0, tilt_deg=10.0, module_count=54),
    )

    inp = DesignInput(
        module=MODULE_JKM_550M,
        inverter=INV_SG110CX,
        climate=climate,
        roof_areas=roof_areas,
        target_modules_per_string=18,  # 也可传 None 让服务按额定 MPPT 电压自动选
        dc_ac_ratio_min=1.0,
        dc_ac_ratio_max=1.3,
        azimuth_tolerance_deg=5.0,
    )

    try:
        result = design_strings(inp)
    except DesignError as exc:
        print(f"设计失败：{exc}")
        raise SystemExit(1)

    print(render_report(inp, result))


if __name__ == "__main__":
    main()
