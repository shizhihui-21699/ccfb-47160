# 光伏组串设计服务（pv_design）

给定组件参数、逆变器参数和当地极端气温，完成：

1. **串联块数窗口计算**——低温开路电压不超逆变器最大直流电压，高温工作电压不低于 MPPT 下限；
2. **MPPT 通道分配**——同一跟踪通道内各串块数、朝向一致，不同朝向的屋面区域自动分组并分配到各逆变器通道；
3. **并联电流校核、容配比/尾料告警**和中文设计报告输出。

## 目录结构

```
pv_design/
├── models.py       # 领域模型：PVModule / Inverter / RoofArea / Climate / DesignInput
├── temperature.py  # 电压-温度线性修正（Voc、Vmp）
├── string_calc.py  # 串块数可行窗口、自动选档、整串电压校核快照
├── allocator.py    # 朝向分组、逆变器台数测算、MPPT 通道贪心分配
├── catalog.py      # 虚构的 2 款组件 + 2 款逆变器样例参数
├── service.py      # 门面：design_strings() 一站式入口，DesignError 统一异常
└── report.py       # 中文纯文本报告
demo.py             # 四朝向屋面完整示例
tests/              # 15 个单元测试
```

## 快速开始

```bash
python3 -I demo.py
python3 -I tests/test_pv_design.py
```

```python
from pv_design import Climate, DesignInput, RoofArea, design_strings
from pv_design.catalog import MODULE_JKM_550M, INV_SG110CX
from pv_design.report import render_report

inp = DesignInput(
    module=MODULE_JKM_550M,
    inverter=INV_SG110CX,
    climate=Climate(t_min_c=-15.0, t_max_c=40.0),
    roof_areas=(
        RoofArea("南屋面", azimuth_deg=0.0,   tilt_deg=10.0, module_count=180),
        RoofArea("东屋面", azimuth_deg=-90.0, tilt_deg=10.0, module_count=126),
    ),
    target_modules_per_string=None,  # None = 按额定 MPPT 电压自动选档
)
result = design_strings(inp)
print(render_report(inp, result))
```

## 核心计算口径

电压随温度线性修正（γ 为厂家温度系数，负值）：

```
V(T) = V_stc × (1 + γ × (T − 25))
```

串联块数 `n` 的三条约束：

| 约束 | 工况 | 表达式 | 作用 |
|---|---|---|---|
| ① 开路电压 | 极端最低温 | `n·Voc(t_min) ≤ Vdc,max` | 冷态开路不击穿逆变器（最严上限） |
| ② 工作电压上限 | 极端最低温 | `n·Vmp(t_min) ≤ Vmpp,max` | 冷天带载不跑出 MPPT 窗口 |
| ③ 工作电压下限 | 极端最高温 | `n·Vmp(t_max) ≥ Vmpp,min` | 热天中午满发仍可跟踪 |

可行窗口 `[ceil(Vmpp,min/Vmp热), min(floor(Vdc,max/Voc冷), floor(Vmpp,max/Vmp冷))]`；
窗口为空时抛 `DesignError`。自动选档在窗口内挑选整串 STC Vmp 最贴近逆变器额定 MPPT 电压的块数。

## 通道分配规则

- 屋面分区按方位角聚类（`azimuth_tolerance_deg` 容差，默认 5°），同组串才能进同一 MPPT 通道；
- 同一朝向可占用多个通道（通道并满或电流到限即新开），但**单个通道内朝向、块数必须一致**；
- 逆变器台数 = max(串位需求, 按容配比上限折算的功率需求)，分配时组内轮询、全局选最轻载机型，保证各机负载均衡；
- 每并一串前校核工作电流 `k·Imp` 与短路电流 `k·Isc` 不超通道限值；
- 不足一串的尾料不静默丢弃，计入 `warnings`。

## 虚构样例参数

**组件**

| 型号 | Pmax | Vmp | Imp | Voc | Isc | γVoc | γVmp |
|---|---|---|---|---|---|---|---|
| JKM-550M 单晶 PERC | 550W | 42.10V | 13.07A | 49.80V | 13.90A | −0.27%/℃ | −0.31%/℃ |
| TSM-600N TOPCon | 600W | 44.20V | 13.58A | 52.10V | 14.35A | −0.25%/℃ | −0.29%/℃ |

**逆变器**

| 型号 | 额定 | Vdc,max | MPPT 窗口 | 通道 | 每通道 |
|---|---|---|---|---|---|
| SG-110CX | 110kW | 1000V | 200–1000V（额定 600V） | 10 | 2 并，30A/36A |
| SG-50CX | 50kW | 1000V | 200–1000V（额定 600V） | 6 | 2 并，30A/36A |

以上参数为参照市面主流档位虚构，仅用于演示与测试，不代表真实厂家铭牌。
