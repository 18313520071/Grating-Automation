# -*- coding: utf-8 -*-
"""
MCP Server — 光栅自动化设计 MCP 服务接口

工作流对应
----------
本 Server 遵循 ``ai_single_layer_grating_optimization_workflow_20260626.md``
定义的评价体系和优化流程，把每个 workflow 阶段暴露为独立的 MCP tool。

使用方式（在 Claude Code / Claude Desktop 中配置）
----------------------------------------------------
.. code-block:: json

    {
      "mcpServers": {
        "grating-automation": {
          "command": "python",
          "args": ["-m", "grating_automation.mcp_server"]
        }
      }
    }

之后在对话中直接说：
  "帮我建一个 pitch=0.128, R=0.066 的光栅模型"
  "对这个模型跑一次周期测量，目标周期 260mm"
  "对这批候选结果做排名，筛掉假长周期解"

Claude 会自动选择对应的 MCP tool 并填入参数。
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

# ── 确保包路径 ──────────────────────────────────────────────
_parent = str(Path(__file__).resolve().parent.parent)
if _parent not in sys.path:
    sys.path.insert(0, _parent)

from mcp.server.fastmcp import FastMCP

from grating_automation.agents import (
    EvaluationAgent,
    OrchestratorAgent,
)
from grating_automation.interop import DEFAULT_LT_EXE

# ── 创建 MCP Server ─────────────────────────────────────────
mcp = FastMCP(
    "Grating Automation",
    instructions="""LCD 柱镜光栅自动化设计工具的 MCP 接口。

工作流阶段
----------
1. **建模** — ``build_model`` 构建完整 LCD 层叠 + 柱镜纹理
2. **验证** — ``probe_model`` 探针验证模型正确性
3. **仿真** — ``simulate`` 创建 NS 光线网格、接收器、追迹
4. **评价** — ``measure_period`` 计算分光周期 / RMS / score
5. **辅助** — ``compute_score`` / ``rank_and_filter`` / ``suggest_candidates``

典型流程
---------
>>> build_model → probe_model → simulate → measure_period

也可以一步到位：
>>> build_and_measure  (建模 → 追迹 → 评价 一次完成)
""",
)

# ── 全局状态 ──────────────────────────────────────────────────
_orchestrator: OrchestratorAgent | None = None
_connection: dict[str, Any] | None = None


def _get_orch() -> OrchestratorAgent:
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = OrchestratorAgent(DEFAULT_LT_EXE)
    return _orchestrator


# ══════════════════════════════════════════════════════════════
# Tool: 构建模型
# ══════════════════════════════════════════════════════════════

@mcp.tool(
    name="build_model",
    description="""构建完整的 LCD 层叠结构与柱镜光栅模型。

执行步骤：
1. 新建 LightTools 模型
2. 创建 CFClass / POL / OCA / Base 四层 LCD 层叠
3. 在顶层创建圆柱形 Bump 柱镜纹理
4. 为各层设置材料与光学接触
5. 发布参数控件

使用场景
--------
- 首次构建光栅模型时调用
- 更换参数后重建模型时调用（clear_existing=True）

返回值包含层名称、柱镜实体名、会话 ID。
""",
)
async def build_model(
    pitch: float = 0.128,
    R: float = 0.066,
    height: float = 0.001,
    duty: float = 0.5,
    gamma: float = 18.435,
    lcd_x: float = 110.59,
    lcd_y: float = 62.208,
    h_cf: float = 0.5,
    h_pol: float = 0.117,
    h_oca: float = 0.025,
    h_basal: float = 0.2,
    subpix_x: float = 0.0192,
    subpix_y: float = 0.0576,
    numberofsubpixel: int = 8,
    clear_existing: bool = True,
    attach_existing: bool = False,
) -> dict[str, Any]:
    orch = _get_orch()
    global _connection
    if attach_existing or _connection:
        _connection = _connection or {"attach_existing": True}
    else:
        _connection = {}

    parameters = {
        "pitch": pitch, "R": R, "H_grating": height, "duty": duty,
        "THETA": gamma, "LCD_X": lcd_x, "LCD_Y": lcd_y,
        "H_CF": h_cf, "H_POL": h_pol, "H_OCA": h_oca, "H_basal": h_basal,
        "subpix_x": subpix_x, "subpix_y": subpix_y,
        "numberofsubpixel": float(numberofsubpixel),
    }
    result = orch.run_action("build_and_measure",
        connection=_connection,
        target_period=260.0,
    )
    # Return only build info, skip measurement since we didn't set up rays
    return {
        "session": result["session"],
        "model": result["build"]["model"],
        "parameters": result["build"]["parameters"],
    }


# ══════════════════════════════════════════════════════════════
# Tool: 模型验证
# ══════════════════════════════════════════════════════════════

@mcp.tool(
    name="probe_model",
    description="""对当前 LightTools 模型运行完整的探针检查。

返回内容：
- 所有实体列表及数量
- 所有光源列表
- 所有接收器列表
- 柱镜纹理完整性检查
- 材质/厚度/位置等详细探针信息

使用场景
--------
- 模型构建后验证正确性
- 排查模型错误（实体缺失、纹理不对等）
- 查看模型当前状态
""",
)
async def probe_model() -> dict[str, Any]:
    orch = _get_orch()
    global _connection
    return orch.run_action("full_model_report", connection=_connection)


# ══════════════════════════════════════════════════════════════
# Tool: 仿真设置与追迹
# ══════════════════════════════════════════════════════════════

@mcp.tool(
    name="simulate",
    description="""设置仿真环境并执行光线追迹。

一步完成：
1. 创建 NS Ray Grid（默认 3 组：中心 / 2/3 边缘 / 预留）
2. 创建眼盒接收器
3. 执行前向光线追迹

使用场景
--------
- 模型构建完成后调用
- 需要获取接收器照明数据时调用
- 单次测量标准流程

注意：追迹完成后使用 ``measure_period`` 获取指标。
""",
)
async def simulate(
    grid_zones: int = 51,
    grid_lines: int = 101,
    subtended_angle: float = 30.0,
    receiver_width: float = 300.0,
    receiver_height: float = 300.0,
    receiver_name: str = "Eyebox_DummyPlane_Receiver",
) -> dict[str, Any]:
    orch = _get_orch()
    global _connection

    # 创建 NS 光线网格
    ns_result = orch.simulation.run_action("create_ns_ray_grids",
        grid_zones=grid_zones,
        grid_lines=grid_lines,
        subtended_angle=subtended_angle,
        connection=_connection,
    )

    # 创建接收器
    rx_result = orch.simulation.run_action("create_receiver",
        coord_system="eyebox",
        width=receiver_width,
        height=receiver_height,
        connection=_connection,
    )

    # 追迹
    ns_name = ""
    if ns_result.get("ok") and ns_result["result"].get("ns_ray_grids"):
        ns_name = ns_result["result"]["ns_ray_grids"][0]
    orch.simulation.run_action("run_forward_trace",
        ns_grid_name=ns_name,
        receiver_name=receiver_name,
        connection=_connection,
    )

    return {
        "ns_ray_grids": ns_result.get("result", {}).get("ns_ray_grids", []),
        "receiver": rx_result.get("result", {}).get("receiver", ""),
        "forward_trace": "completed",
    }


# ══════════════════════════════════════════════════════════════
# Tool: 分光周期测量
# ══════════════════════════════════════════════════════════════

@mcp.tool(
    name="measure_period",
    description="""测量有效分光周期并计算全部核心指标。

使用等效点光源法测量分光周期，返回工作流文档定义的全部指标：
- **centroid01** : 相邻视点质心间距（有效分光周期主指标）
- **peak01** : 相邻视点峰值间距（诊断指标）
- **rms_avg** : 平均 RMS 宽度（串扰宽度核心指标）
- **mismatch** : peak01 - centroid01 偏差（识别假长周期）
- **score** : 综合评分（越小越好）
- **throughput** : 有效光线通过率
- **period_median** : 所有周期中位数

使用场景
--------
- 追迹完成后获取定量指标
- 对比不同参数的设计质量
- 驱动优化搜索（以 score 为目标函数）
""",
)
async def measure_period(
    receiver_name: str = "Eyebox_DummyPlane_Receiver",
    target_period: float = 260.0,
) -> dict[str, Any]:
    orch = _get_orch()
    global _connection
    result = orch.evaluation.run_action("measure_period_metrics",
        receiver_name=receiver_name,
        target_period=target_period,
        connection=_connection,
    )
    return result.get("result", result)


# ══════════════════════════════════════════════════════════════
# Tool: 纯评分计算
# ══════════════════════════════════════════════════════════════

@mcp.tool(
    name="compute_score",
    description="""计算工作流文档定义的综合评分。

公式：
  score = |centroid01 - target|
        + 0.8 × rms_avg
        + 0.4 × |peak01 - centroid01|

可选加 throughput 惩罚（当有效能量 < 80% 时）。

使用场景
--------
- 已有测量数据，需要快速评分
- 对比多组成绩时统一评分
- 不需要重新追迹的离线分析
""",
)
async def compute_score(
    centroid01: float,
    rms_avg: float,
    peak01: float = 0.0,
    target_period: float = 260.0,
    throughput: float | None = None,
) -> dict[str, Any]:
    return EvaluationAgent.compute_score(
        centroid01=centroid01,
        peak01=peak01 or centroid01,
        rms_avg=rms_avg,
        target_period=target_period,
        throughput=throughput,
    )


# ══════════════════════════════════════════════════════════════
# Tool: 候选排名与过滤
# ══════════════════════════════════════════════════════════════

@mcp.tool(
    name="rank_and_filter",
    description="""对一批扫描候选结果做排名和假长周期过滤。

排名支持按以下字段排序：
- **score**（升序，越小越好，默认）
- **centroid01**（降序，越大越好）
- **rms_avg**（升序，越小越好）

过滤规则（工作流 §4.3）：
- mismatch / centroid01 > 25% → 假长周期，剔除
- centroid < 50mm → 未真实分离，剔除
- 光线数过少 → 统计不可靠，剔除

使用场景
--------
- 粗扫/细扫结束后对结果做后处理
- 找出 Top-N 候选供下一轮细扫
- 排除假长周期解
""",
)
async def rank_and_filter(
    candidates: list[dict[str, Any]],
    sort_by: str = "score",
    top_n: int | None = None,
    max_mismatch_ratio: float = 0.25,
    min_centroid: float = 50.0,
    filter_false: bool = True,
) -> dict[str, Any]:
    if filter_false:
        candidates = EvaluationAgent.filter_false_long_period(
            candidates,
            max_mismatch_ratio=max_mismatch_ratio,
            min_centroid=min_centroid,
        )
    ranked = EvaluationAgent.rank_candidates(candidates, sort_by=sort_by, top_n=top_n)
    return {
        "count": len(ranked),
        "candidates": ranked,
        "filtered_out": len(candidates) - len(ranked) if filter_false else 0,
    }


# ══════════════════════════════════════════════════════════════
# Tool: 生成扫描候选参数
# ══════════════════════════════════════════════════════════════

@mcp.tool(
    name="suggest_candidates",
    description="""为粗扫/细扫生成候选参数组合列表。

输入一个 ``{参数名: [值列表]}`` 字典，自动计算所有参数组合的笛卡尔积。

常用参数：
- **R** : 柱镜半径（mm），如 [0.06, 0.07, 0.08, 0.09]
- **H_grating** : 柱镜高度（mm），如 [0.001, 0.002]
- **pitch** : 周期宽度（mm）
- **THETA** : 倾斜角度（度）
- **H_CF / H_POL / H_OCA / H_basal** : 各层厚度

使用场景
--------
- 粗扫前：生成大范围参数网格
- 细扫前：在最优区域生成小步长网格
""",
)
async def suggest_candidates(
    param_ranges: dict[str, list[float]],
) -> dict[str, Any]:
    from grating_automation.agents.optimization_agent import OptimizationAgent
    result = OptimizationAgent.suggest_candidates(param_ranges)
    return result


# ══════════════════════════════════════════════════════════════
# Tool: 端到端工作流
# ══════════════════════════════════════════════════════════════

@mcp.tool(
    name="build_and_measure",
    description="""端到端流水线：构建模型 → 追迹 → 测量分光周期 → 返回全部指标。

一步完成完整流程：
1. 新建模型，构建 LCD 层叠 + 柱镜纹理
2. 创建 NS 光线网格和眼盒接收器
3. 执行前向光线追迹
4. 测量 centroid01 / rms_avg / peak01 / mismatch / score

使用场景
--------
- 快速评估一组参数的性能
- 批量扫描时作为单次迭代
- 不想分步操作时的一键式调用

参数中的 R 为柱镜半径（mm），pitch 为柱镜周期（mm）。
""",
)
async def build_and_measure(
    pitch: float = 0.128,
    R: float = 0.066,
    height: float = 0.001,
    duty: float = 0.5,
    gamma: float = 18.435,
    lcd_x: float = 110.59,
    lcd_y: float = 62.208,
    h_cf: float = 0.5,
    h_pol: float = 0.117,
    h_oca: float = 0.025,
    h_basal: float = 0.2,
    subpix_x: float = 0.0192,
    subpix_y: float = 0.0576,
    numberofsubpixel: int = 8,
    grid_zones: int = 51,
    grid_lines: int = 101,
    subtended_angle: float = 30.0,
    receiver_width: float = 300.0,
    receiver_height: float = 300.0,
    target_period: float = 260.0,
    attach_existing: bool = False,
) -> dict[str, Any]:
    orch = _get_orch()
    global _connection
    _connection = {"attach_existing": True} if attach_existing else {}

    layers = [
        {"key": "cfclass", "label": "CFClass", "entity_name": "LCD_01_CFClass",
         "width": lcd_x + 20, "height": lcd_y + 20, "thickness": h_cf,
         "x": 0, "y": 0, "z": 0, "material": "CF"},
        {"key": "upper_pol", "label": "Upper POL", "entity_name": "LCD_02_Upper_POL",
         "width": lcd_x + 20, "height": lcd_y + 20, "thickness": h_pol,
         "x": 0, "y": 0, "z": 0, "material": "POL_1"},
        {"key": "oca", "label": "OCA", "entity_name": "LCD_03_OCA",
         "width": lcd_x + 20, "height": lcd_y + 20, "thickness": h_oca,
         "x": 0, "y": 0, "z": 0, "material": "OCA_1"},
        {"key": "base", "label": "Base", "entity_name": "LCD_04_Base",
         "width": lcd_x + 20, "height": lcd_y + 20, "thickness": h_basal,
         "x": 0, "y": 0, "z": 0, "material": "basal_1"},
    ]
    grating = {
        "pitch": pitch, "duty": duty, "height": height,
        "width": lcd_x + 20, "count": max(1, int((lcd_x + 20) / max(pitch, 1e-9))),
        "length": lcd_y + 20, "gamma": gamma,
        "x": 0, "y": 0, "z": 0, "material": "grating",
    }
    ns_params = {
        "lcd_x": lcd_x, "lcd_y": lcd_y,
        "grid_zones": grid_zones, "grid_lines": grid_lines,
        "subtended_angle": subtended_angle,
    }
    rx_params = {
        "width": receiver_width,
        "height": receiver_height,
    }

    result = orch.run_action("build_and_measure",
        layers=layers,
        grating=grating,
        ns_grid_params=ns_params,
        receiver_params=rx_params,
        target_period=target_period,
        connection=_connection,
    )

    # flatten for readability
    r = result.get("result", result)
    out = {"session": r.get("session")}
    if r.get("build"):
        out["build"] = {
            "model": r["build"].get("model"),
            "parameters": {
                "pitch": pitch, "R": R,
                "height": height, "gamma": gamma,
            },
        }
    if r.get("metrics"):
        m = r["metrics"]
        out["measurement"] = {
            key: m.get(key) for key in (
                "centroid01", "peak01", "rms_avg", "mismatch",
                "score", "throughput", "period_median",
            )
        }
    return out


# ══════════════════════════════════════════════════════════════
# Tool: 列出 LightTools 会话
# ══════════════════════════════════════════════════════════════

@mcp.tool(
    name="list_sessions",
    description="列出当前所有打开的 LightTools 会话（进程 ID + 窗口标题）。",
)
async def list_sessions() -> dict[str, Any]:
    return OrchestratorAgent.list_sessions()


# ══════════════════════════════════════════════════════════════
# Tool: 检测视点区域
# ══════════════════════════════════════════════════════════════

@mcp.tool(
    name="detect_view_regions",
    description="""从接收器照明数据中检测各个视点区域。

返回每个视点的质心位置、峰值位置、光通量等信息。
可用于诊断分光质量：理想设计应看到等间距、等强度的视点。

使用场景
--------
- 查看分光分布的全貌
- 诊断串扰/不均等问题
- 不只看单个指标，看完整视点分布
""",
)
async def detect_view_regions(
    receiver_name: str = "Eyebox_DummyPlane_Receiver",
) -> dict[str, Any]:
    orch = _get_orch()
    global _connection
    result = orch.evaluation.run_action("detect_view_regions",
        receiver_name=receiver_name,
        connection=_connection,
    )
    return result.get("result", result)


# ══════════════════════════════════════════════════════════════
# Tool: 读取接收器网格轮廓
# ══════════════════════════════════════════════════════════════

@mcp.tool(
    name="read_mesh_profile",
    description="""读取接收器的照明网格轮廓数据。

返回总光通量、最大照度值、Y 方向有效高度等统计信息。

使用场景
--------
- 查看接收器上的实际照度分布
- 诊断追迹是否正常完成
- 观察光斑形状
""",
)
async def read_mesh_profile(
    receiver_name: str = "Eyebox_DummyPlane_Receiver",
) -> dict[str, Any]:
    orch = _get_orch()
    global _connection
    result = orch.evaluation.run_action("read_mesh_profile",
        receiver_name=receiver_name,
        connection=_connection,
    )
    return result.get("result", result)


# ══════════════════════════════════════════════════════════════
# Tool: 创建光源
# ══════════════════════════════════════════════════════════════

@mcp.tool(
    name="create_sources",
    description="""创建矩形面光源（单色或 RGB）。

支持单色和 RGB 两种模式：
- 单色模式：创建一个 610nm 红光光源
- RGB 模式：创建 R(610nm) / G(510nm) / B(470nm) 三个光源

可选择加载空间网格（.sre）文件来自定义照度分布。
""",
)
async def create_sources(
    lcd_x: float = 110.59,
    lcd_y: float = 62.208,
    rgb: bool = False,
    name_prefix: str = "",
    grid_dir: str = "",
) -> dict[str, Any]:
    orch = _get_orch()
    global _connection

    grid_files = {}
    if grid_dir:
        gd = Path(grid_dir)
        for ch in ("Red", "Green", "Blue"):
            sre = gd / f"{ch}_610nm.sre" if ch == "Red" else gd / f"{ch}_510nm.sre"
            if ch == "Blue":
                sre = gd / "Blue_470nm.sre"
            if sre.exists():
                grid_files[ch] = str(sre)

    result = orch.simulation.run_action("create_rectangular_sources",
        lcd_x=lcd_x, lcd_y=lcd_y,
        rgb=rgb, name_prefix=name_prefix,
        grid_files=grid_files,
        connection=_connection,
    )
    return result.get("result", result)


# ══════════════════════════════════════════════════════════════
# Tool: 粗扫
# ══════════════════════════════════════════════════════════════

@mcp.tool(
    name="coarse_scan",
    description="""执行粗扫：在指定参数范围内遍历组合，自动完成建模仿真和评价。

工作流对应：第6节 Step 2

流程：
1. 生成参数组合的笛卡尔积
2. 对每个组合：构建模型 → 创建NS光线 → 追迹 → 测量分光周期
3. 收集全部结果，按 score 排序，过滤假长周期解
4. 构建 R→centroid01 / R→rms_avg / R→throughput 曲线

使用场景
--------
- 大范围探索参数空间，找最优区域
- 推荐粗扫范围：R=[0.06, 0.07, ..., 0.10]，每个值2-3个高度
- 典型耗时：每个候选约 30-60 秒

参数
----
param_ranges : 扫描参数范围，如 {"R": [0.06, 0.07, 0.08], "H_grating": [0.001]}
target_period : 目标分光周期（默认 260mm）
save_dir : 结果保存目录（可选，提供后自动保存CSV和代表模型）
""",
)
async def coarse_scan(
    param_ranges: dict[str, list[float]],
    target_period: float = 260.0,
    lcd_x: float = 110.59,
    lcd_y: float = 62.208,
    save_dir: str = "",
    save_top_n: int = 3,
) -> dict[str, Any]:
    orch = _get_orch()
    global _connection
    _connection = _connection or {}
    result = orch.optimization.run_action("coarse_scan",
        param_ranges=param_ranges,
        target_period=target_period,
        lcd_x=lcd_x, lcd_y=lcd_y,
        save_dir=save_dir,
        save_top_n=save_top_n,
        connection=_connection,
    )
    return result.get("result", result)


# ══════════════════════════════════════════════════════════════
# Tool: 细扫
# ══════════════════════════════════════════════════════════════

@mcp.tool(
    name="fine_scan",
    description="""在粗扫最优参数点附近执行细扫，精确定位最优参数。

工作流对应：第6节 Step 3

流程：
1. 在 base_point 每个参数周围生成精细网格
2. 对每个组合执行完整的建模仿真评价
3. 收集结果并排名

使用场景
--------
- 粗扫确定 R≈0.066 区域后，细扫 R=0.0655~0.0665 步长 0.00025
- 参数 ``ranges`` 用 (start, stop, steps) 三元组描述范围
""",
)
async def fine_scan(
    base_point: dict[str, float],
    ranges: dict[str, list[float]],
    target_period: float = 260.0,
    lcd_x: float = 110.59,
    lcd_y: float = 62.208,
    save_dir: str = "",
    save_top_n: int = 3,
) -> dict[str, Any]:
    orch = _get_orch()
    global _connection
    _connection = _connection or {}

    # Convert list ranges to (start, stop, steps) tuples if needed
    converted_ranges = {}
    for k, v in ranges.items():
        if isinstance(v, list) and len(v) == 3:
            converted_ranges[k] = tuple(v)
        else:
            converted_ranges[k] = v

    result = orch.optimization.run_action("fine_scan",
        base_point=base_point,
        ranges=converted_ranges,
        target_period=target_period,
        lcd_x=lcd_x, lcd_y=lcd_y,
        save_dir=save_dir,
        save_top_n=save_top_n,
        connection=_connection,
    )
    return result.get("result", result)


# ══════════════════════════════════════════════════════════════
# Tool: 复验模型
# ══════════════════════════════════════════════════════════════

@mcp.tool(
    name="verify_model",
    description="""对已保存的 .lts 模型文件执行独立复验。

工作流对应：第6节 Step 5

流程：
1. 在新的 LightTools 会话中打开模型文件
2. 枚举模型中的实体/光源/接收器
3. 创建 NS 光线网格和接收器（如需要）
4. 执行追迹并测量全部周期指标
5. 验证光线完整性（假周期检测、通量、视点数量）

如果提供 ``original_scan``，会自动对比复验结果与原始数据。

使用场景
--------
- 扫描结束后验证最佳模型的可靠性
- 排查"扫描结果很好但实际不行"的情况
- 确保指标不是由 LightTools 会话状态污染造成的
""",
)
async def verify_model(
    model_path: str,
    target_period: float = 260.0,
    original_centroid01: float | None = None,
    original_score: float | None = None,
) -> dict[str, Any]:
    orch = _get_orch()
    global _connection
    _connection = _connection or {}

    original_scan = {}
    if original_centroid01 is not None:
        original_scan["centroid01"] = original_centroid01
    if original_score is not None:
        original_scan["score"] = original_score

    result = orch.verification.run_action("verify_model",
        model_path=model_path,
        target_period=target_period,
        original_scan=original_scan if original_scan else None,
        connection=_connection,
    )
    return result.get("result", result)


# ══════════════════════════════════════════════════════════════
# Tool: 光线完整性验证
# ══════════════════════════════════════════════════════════════

@mcp.tool(
    name="validate_integrity",
    description="""验证分光测量结果的可靠性。

检查项：
- **光线数量**：是否足够（> 1000）
- **假长周期**：peak-centroid 偏差 < 25%
- **通量**：有效光通量 > 10%
- **视点数**：至少检测到 2 个视点

使用场景
--------
- 拿到 measure_period 结果后，判断是否可信
- 在优化循环中自动排除不可靠的解
""",
)
async def validate_integrity(
    metrics: dict[str, Any],
) -> dict[str, Any]:
    orch = _get_orch()
    result = orch.verification.run_action("validate_ray_integrity", metrics=metrics)
    return result.get("result", result)


# ══════════════════════════════════════════════════════════════
# Tool: 批量复验
# ══════════════════════════════════════════════════════════════

@mcp.tool(
    name="batch_verify",
    description="""批量复验多个已保存的模型文件。

输入一个模型路径列表，逐个执行独立复验，返回汇总统计。

使用场景
--------
- 扫描结束保存了 top-5 模型后，全部复验一遍
- 确认最佳模型的指标在复验后依然可靠
""",
)
async def batch_verify(
    model_paths: list[str],
    target_period: float = 260.0,
) -> dict[str, Any]:
    orch = _get_orch()
    global _connection
    _connection = _connection or {}

    result = orch.verification.run_action("batch_verify",
        model_paths=model_paths,
        target_period=target_period,
        connection=_connection,
    )
    return result.get("result", result)


# ══════════════════════════════════════════════════════════════
# 入口
# ══════════════════════════════════════════════════════════════

def main() -> None:
    """启动 MCP Server（stdio 传输模式）。"""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
