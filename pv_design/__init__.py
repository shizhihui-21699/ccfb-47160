"""光伏组串设计服务（pv_design）。

对外主要接口：
    pv_design.service.design_strings
    pv_design.report.render_report
"""

from .models import (
    Climate,
    DesignInput,
    Inverter,
    PVModule,
    RoofArea,
)
from .service import DesignError, design_strings

__all__ = [
    "Climate",
    "DesignInput",
    "Inverter",
    "PVModule",
    "RoofArea",
    "DesignError",
    "design_strings",
]
