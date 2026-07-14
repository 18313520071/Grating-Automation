# -*- coding: utf-8 -*-
"""OptimizationAgent — orchestrate coarse / fine parameter scans.

Workflow phase: 优化流程 (对应工作流 第6节 Step 2-4)
==================================================

职责
----
1. **粗扫** — 在大的参数范围内扫描（R、高度、pitch 等），找趋势
2. **细扫** — 在粗扫最优区域缩小步长，精确定位
3. **保存代表模型** — 每轮保存最优模型（最低 score / 最大 centroid / 最低 RMS / 折中）
4. **构建性能曲线** — 生成 R→centroid01, R→rms_avg, R→throughput 三条曲线

实现方式
--------
每个候选参数点执行完整 pipeline：build → setup → trace → measure。
所有结果收集后可用 rank_and_filter 做后处理。
"""

from __future__ import annotations

import csv
import math
import os
import time
from datetime import datetime
from itertools import product
from pathlib import Path
from typing import Any

from ..controller import LightToolsLCDGrating
from ..defaults import auto_stack_layers, evaluate_parameter_expression, grating_bottom_z
from ..interop import DEFAULT_LT_EXE
from ..models import GratingParams, LayerParams
from ..templates import (
    DEFAULT_GRATING_MATERIAL,
    DEFAULT_LAYERS,
    DEFAULT_NUMERIC_PARAMETER_TEMPLATES,
)
from .base_agent import BaseAgent
from .evaluation_agent import EvaluationAgent


# ── 默认参数模板（用于从 flat dict 构建模型） ────────────────
_PARAM_MAP = {
    "pitch": "pitch", "R": "R", "H_grating": "H_grating",
    "THETA": "THETA", "duty": "duty",
    "LCD_X": "LCD_X", "LCD_Y": "LCD_Y",
    "H_CF": "H_CF", "H_POL": "H_POL", "H_OCA": "H_OCA", "H_basal": "H_basal",
    "subpix_x": "subpix_x", "subpix_y": "subpix_y",
    "numberofsubpixel": "numberofsubpixel", "sc": "sc",
}


class OptimizationAgent(BaseAgent):
    """Parameter-scan orchestration for LCD grating optimisation.

    Usage
    -----
    >>> agent = OptimizationAgent()
    >>> result = agent.run_action("coarse_scan", param_ranges={
    ...     "R": [0.060, 0.070, 0.080],
    ...     "H_grating": [0.001],
    ... })
    """

    def __init__(self, lt_exe: str = DEFAULT_LT_EXE) -> None:
        super().__init__(lt_exe)
        self._scan_log: list[dict[str, Any]] = []

    # ------------------------------------------------------------------
    # Action registry
    # ------------------------------------------------------------------

    def _register_actions(self) -> None:
        self._actions.update({
            "suggest_candidates": self.suggest_candidates,
            "coarse_scan": self.coarse_scan,
            "fine_scan": self.fine_scan,
            "save_representative": self.save_representative,
            "build_performance_curves": self.build_performance_curves,
        })

    # ==================================================================
    # 参数候选生成
    # ==================================================================

    @staticmethod
    def suggest_candidates(
        param_ranges: dict[str, list[float]] | None = None,
    ) -> dict[str, Any]:
        """生成参数组合的笛卡尔积列表。

        Parameters
        ----------
        param_ranges : dict, optional
            ``{"R": [0.06, 0.07, 0.08], "H_grating": [0.001, 0.002]}``。
            不传则返回默认参数单点。

        Returns
        -------
        dict — ``{"candidates": [...], "count": N}``
        """
        if param_ranges is None:
            values = {t.name: float(t.value) for t in DEFAULT_NUMERIC_PARAMETER_TEMPLATES}
            return {"candidates": [values], "count": 1}

        names = list(param_ranges.keys())
        grids = [param_ranges[n] for n in names]
        candidates = []
        for combo in product(*grids):
            candidates.append(dict(zip(names, combo)))
        return {"candidates": candidates, "count": len(candidates)}

    # ==================================================================
    # 粗扫
    # ==================================================================

    def coarse_scan(
        self,
        *,
        param_ranges: dict[str, list[float]],
        target_period: float = 260.0,
        lcd_x: float = 110.59,
        lcd_y: float = 62.208,
        subpix_x: float = 0.0192,
        subpix_y: float = 0.0576,
        numberofsubpixel: int = 8,
        default_params: dict[str, float] | None = None,
        save_dir: str = "",
        save_top_n: int = 0,
        stop_on_error: bool = False,
        connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """执行粗扫。

        Parameters
        ----------
        param_ranges : dict
            扫描参数范围，如 ``{"R": [0.06, 0.07, ...], "H_grating": [0.001]}``。
            首个参数作为主变量（用于曲线横轴）。
        target_period : float
            目标分光周期（mm）。
        lcd_x, lcd_y : float
            LCD 有效区域尺寸。
        subpix_x, subpix_y : float
            子像素尺寸。
        numberofsubpixel : int
            周期子像素数。
        default_params : dict, optional
            未在 param_ranges 中出现的参数的默认值。
        save_dir : str
            若提供，扫描结束后在该目录保存代表模型。
        save_top_n : int
            保存前 N 个最优模型（0=不保存）。
        stop_on_error : bool
            遇到错误时是否停止（False=跳过继续）。
        connection : dict, optional
            LightTools 连接配置。

        Returns
        -------
        dict — ``{"results": [...], "best": {...}, "count": N}``
        """
        # 生成候选
        gen = self.suggest_candidates(param_ranges)
        candidates = gen["candidates"]
        if not candidates:
            return {"results": [], "best": None, "count": 0, "error": "No candidates"}

        defaults = _merge_defaults(default_params or {},
                                   lcd_x, lcd_y, subpix_x, subpix_y, numberofsubpixel)

        # 扫描循环
        results: list[dict[str, Any]] = []
        total = len(candidates)
        print(f"\n{'='*60}")
        print(f"Starting coarse scan: {total} candidates")
        print(f"Parameter ranges: {param_ranges}")
        print(f"{'='*60}\n")

        for idx, params in enumerate(candidates, 1):
            full_params = dict(defaults)
            full_params.update(params)
            candidate_key = _candidate_label(params)
            print(f"[{idx}/{total}] Testing {candidate_key} ...")

            try:
                result = self._run_single_candidate(
                    full_params, target_period,
                    lcd_x=lcd_x, lcd_y=lcd_y,
                    connection=connection,
                )
                result["parameters"] = dict(params)
                result["candidate_index"] = idx
                results.append(result)
                status = "OK"
                score_str = f"score={result.get('score', 'N/A'):.1f}" if result.get("score") else "no_score"
                print(f"       -> {status}: {score_str}, centroid={result.get('centroid01', 'N/A')}")

            except Exception as exc:
                status = "ERROR"
                print(f"       -> {status}: {exc}")
                if stop_on_error:
                    raise
                results.append({
                    "parameters": dict(params),
                    "candidate_index": idx,
                    "error": str(exc),
                    "score": float("inf"),
                })

            # 中间结果写入 CSV
            self._append_csv(results, str(Path(save_dir) / "_scan_progress.csv") if save_dir else "")

        # 排名 & 过滤
        valid = [r for r in results if r.get("score") is not None and r["score"] != float("inf")]
        ranked = EvaluationAgent.rank_candidates(valid, sort_by="score")
        filtered = EvaluationAgent.filter_false_long_period(ranked)

        # 保存代表模型
        saved_paths = []
        if save_dir and filtered:
            saved_paths = self._save_representative_models(
                filtered, save_dir, connection=connection,
                top_n=save_top_n or min(len(filtered), save_top_n or 4),
            )

        # 构建曲线
        main_param = list(param_ranges.keys())[0]
        curves = self._extract_curves(results, main_param)

        out = {
            "results": results,
            "ranked": ranked,
            "filtered": filtered,
            "best": filtered[0] if filtered else (ranked[0] if ranked else None),
            "count": len(results),
            "valid_count": len(valid),
            "filtered_count": len(filtered),
            "curves": curves,
            "saved_models": saved_paths,
        }
        self._scan_log = results
        print(f"\n{'='*60}")
        print(f"Scan complete: {len(results)} candidates, {len(filtered)} passed filter")
        print(f"Best: {out['best']}")
        print(f"{'='*60}\n")
        return out

    # ==================================================================
    # 细扫
    # ==================================================================

    def fine_scan(
        self,
        *,
        base_point: dict[str, float],
        ranges: dict[str, tuple[float, float, int]],
        target_period: float = 260.0,
        lcd_x: float = 110.59,
        lcd_y: float = 62.208,
        subpix_x: float = 0.0192,
        subpix_y: float = 0.0576,
        numberofsubpixel: int = 8,
        default_params: dict[str, float] | None = None,
        save_dir: str = "",
        save_top_n: int = 0,
        stop_on_error: bool = False,
        connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """在 *base_point* 附近执行细扫。

        Parameters
        ----------
        base_point : dict
            粗扫得到的最优点，如 ``{"R": 0.066, "H_grating": 0.001}``。
        ranges : dict
            每个参数的细扫范围 ``(start, stop, steps)``。
            如 ``{"R": (0.065, 0.067, 5)}`` → 在 base_point 周围生成 5 个点。
        target_period : float
            目标分光周期（mm）。
        save_dir : str
            模型保存目录。
        save_top_n : int
            保存前 N 个最优模型。

        Returns
        -------
        dict — 同 coarse_scan
        """
        # 在 base_point 周围生成精细网格
        fine_ranges: dict[str, list[float]] = {}
        label = _candidate_label(base_point)
        print(f"\nFine scan around {label}:")
        for pname, (start, stop, steps) in ranges.items():
            if steps <= 1:
                fine_ranges[pname] = [base_point.get(pname, start)]
            else:
                step = (stop - start) / max(steps - 1, 1)
                fine_ranges[pname] = [round(start + i * step, 6) for i in range(steps)]
            print(f"  {pname}: {fine_ranges[pname]}")

        return self.coarse_scan(
            param_ranges=fine_ranges,
            target_period=target_period,
            lcd_x=lcd_x, lcd_y=lcd_y,
            subpix_x=subpix_x, subpix_y=subpix_y,
            numberofsubpixel=numberofsubpixel,
            default_params=default_params,
            save_dir=save_dir,
            save_top_n=save_top_n,
            stop_on_error=stop_on_error,
            connection=connection,
        )

    # ==================================================================
    # 保存代表模型
    # ==================================================================

    def save_representative(
        self,
        *,
        candidates: list[dict[str, Any]],
        output_dir: str = "",
        top_n: int = 4,
        connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """从候选列表中保存代表模型。

        选择策略：
        1. 最低 score
        2. 最大 centroid01
        3. 最低 RMS
        4. 折中（最接近 target_period 且 RMS 可接受）

        Parameters
        ----------
        candidates : list of dict
            扫描结果，每项需含 ``parameters`` 和 score 等指标。
        output_dir : str
            保存目录。
        top_n : int
            保存数量。
        connection : dict, optional
            LightTools 连接。

        Returns
        -------
        dict — ``{"saved": [path, ...]}``
        """
        if not candidates:
            return {"saved": [], "error": "No candidates"}

        saved = self._save_representative_models(
            candidates, output_dir, top_n=top_n, connection=connection,
        )
        return {"saved": saved}

    @staticmethod
    def build_performance_curves(
        *,
        scan_results: list[dict[str, Any]],
        x_param: str = "R",
    ) -> dict[str, Any]:
        """从扫描结果中提取三条性能曲线。

        Returns
        -------
        dict — ``{x_param: [values], centroid01: [...], rms_avg: [...], throughput: [...]}``

        Phase 3 完整实现。
        """
        return OptimizationAgent._extract_curves(scan_results, x_param)

    # ==================================================================
    # 内部：单个候选的完整 pipeline
    # ==================================================================

    def _run_single_candidate(
        self,
        params: dict[str, float],
        target_period: float,
        lcd_x: float = 110.59,
        lcd_y: float = 62.208,
        connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """为单个候选参数执行完整的 build → trace → measure 循环。

        返回包含全部指标的 dict。
        """
        ctrl = self.controller if self._controller else self.connect(connection)

        # 1. 构建 LCD 模型
        layers = _make_layers(params, lcd_x, lcd_y)
        grating = _make_grating(params, layers)
        ctrl.start_lighttools()
        ctrl.new_model()
        ctrl.load_project_resource_libraries()
        ctrl.validate_layers(layers)
        ctrl.validate_grating(grating)

        layer_names = [ctrl.make_rectangular_slab(layer, apply_material=False) for layer in layers]
        grating_name = ctrl.create_grating_with_texture(grating)
        for lname, layer in zip(layer_names, layers):
            ctrl.set_entity_material(lname, layer.material)
        ctrl.apply_optical_contact_between_layers(layer_names, grating_name)
        ctrl.publish_parameter_controls(layers, grating, numeric_parameter_values=params)

        # 2. 创建 NS Ray Grid（3 组标准 placement）
        grid_spec = _make_grid_spec(lcd_x, lcd_y)
        from ..models import NSRayGridParams
        ns_params = NSRayGridParams(
            group_count=3, grid_zones=51, grid_lines=101,
            subtended_angle=30.0,
            placements=grid_spec.default_ns_grid_placements(0.0, 0.0),
        )
        ctrl.create_ns_ray_grids(ns_params)

        # 3. 创建眼盒接收器
        rx_name, _coord_name = ctrl.create_eyebox_receiver_from_coordinate(
            "eyebox", 300.0, 300.0, 0.01,
        )

        # 4. 等效点光源周期测量
        result = ctrl.measure_equivalent_point_source_period_x(
            receiver_name=rx_name,
        )

        # 5. 丰富指标
        enriched = EvaluationAgent._enrich_metrics(result, target_period, ctrl)
        enriched["parameters"] = dict(params)
        return enriched

    # ==================================================================
    # 内部：保存模型
    # ==================================================================

    def _save_representative_models(
        self,
        candidates: list[dict[str, Any]],
        output_dir: str,
        top_n: int = 4,
        connection: dict[str, Any] | None = None,
    ) -> list[str]:
        """选择 top_n 个候选并保存 LightTools 模型文件。"""
        ctrl = self.controller if self._controller else self.connect(connection)
        out = Path(output_dir)
        out.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        saved: list[str] = []
        for idx, candidate in enumerate(candidates[:top_n]):
            params = candidate.get("parameters", {})
            label = _candidate_label(params, max_len=30)
            score_val = candidate.get("score", "NA")
            cent_val = candidate.get("centroid01", "NA")
            model_name = f"scan_{timestamp}_n{idx}_{label}_s{score_val:.0f}_c{cent_val:.0f}.lts"
            model_path = str(out / model_name)
            try:
                ctrl.refresh_pointer()
                ctrl.lt.Cmd(f'SaveAs "{model_path}"')
                saved.append(model_path)
                print(f"  Saved model: {model_path}")
            except Exception as exc:
                print(f"  Warning: could not save model {model_path}: {exc}")
        return saved

    # ==================================================================
    # 内部：提取性能曲线
    # ==================================================================

    @staticmethod
    def _extract_curves(
        results: list[dict[str, Any]],
        x_param: str = "R",
    ) -> dict[str, Any]:
        """从扫描结果中按 *x_param* 分组提取三条曲线。

        取同一 x 值下 score 最低的点作为代表值。
        """
        groups: dict[float, dict[str, Any]] = {}
        for r in results:
            params = r.get("parameters", {})
            x_val = params.get(x_param)
            if x_val is None:
                continue
            x_key = round(float(x_val), 10)
            existing = groups.get(x_key)
            current_score = r.get("score") or float("inf")
            if existing is None or current_score < existing.get("score", float("inf")):
                groups[x_key] = {
                    "x": x_key,
                    "centroid01": r.get("centroid01"),
                    "rms_avg": r.get("rms_avg"),
                    "throughput": r.get("throughput"),
                    "score": current_score,
                }

        sorted_x = sorted(groups.keys())
        return {
            "x_param": x_param,
            "x_values": sorted_x,
            "centroid01": [groups[k]["centroid01"] for k in sorted_x],
            "rms_avg": [groups[k]["rms_avg"] for k in sorted_x],
            "throughput": [groups[k]["throughput"] for k in sorted_x],
            "score": [groups[k]["score"] for k in sorted_x],
            "points": [groups[k] for k in sorted_x],
        }

    # ==================================================================
    # 内部：CSV 记录
    # ==================================================================

    @staticmethod
    def _append_csv(results: list[dict[str, Any]], path: str) -> None:
        if not path:
            return
        try:
            p = Path(path)
            p.parent.mkdir(parents=True, exist_ok=True)
            fieldnames = [
                "candidate_index", "score", "centroid01", "peak01",
                "rms_avg", "mismatch", "throughput", "period_median",
                "parameters", "error",
            ]
            write_header = not p.exists()
            with open(p, "a", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
                if write_header:
                    writer.writeheader()
                for r in results:
                    row = {k: r.get(k) for k in fieldnames}
                    if row.get("parameters"):
                        row["parameters"] = str(row["parameters"])
                    writer.writerow(row)
        except Exception:
            pass


# ==================================================================
# 模块级辅助函数
# ==================================================================

def _merge_defaults(
    overrides: dict[str, float],
    lcd_x: float, lcd_y: float,
    subpix_x: float, subpix_y: float,
    numberofsubpixel: int,
) -> dict[str, float]:
    """合并用户覆盖值与模板默认值。"""
    values = {t.name: float(t.value) for t in DEFAULT_NUMERIC_PARAMETER_TEMPLATES}
    values.update(overrides)
    # 计算派生参数
    values.setdefault("LCD_X", lcd_x)
    values.setdefault("LCD_Y", lcd_y)
    values.setdefault("subpix_x", subpix_x)
    values.setdefault("subpix_y", subpix_y)
    values.setdefault("numberofsubpixel", float(numberofsubpixel))
    values.setdefault("sc", 1.0)
    lenth = values.get("lenthofpixel") or (subpix_x * numberofsubpixel)
    values.setdefault("lenthofpixel", lenth)
    values.setdefault("pitch", lenth * values.get("sc", 1.0))
    values.setdefault("duty", 0.5)
    values.setdefault("THETA", 0.0)
    values.setdefault("H_grating", 0.001)
    values.setdefault("R", 0.07)
    return values


def _make_layers(params: dict[str, float], lcd_x: float, lcd_y: float) -> list[LayerParams]:
    """从参数 dict 构建 LayerParams 列表。"""
    thickness_by_key = {
        "cfclass": params.get("H_CF", 0.5),
        "upper_pol": params.get("H_POL", 0.117),
        "oca": params.get("H_OCA", 0.025),
        "base": params.get("H_basal", 0.2),
    }
    layers: list[LayerParams] = []
    for key, label, entity_name, _w, _h, _t, material in DEFAULT_LAYERS:
        layers.append(LayerParams(
            key=key, label=label, entity_name=entity_name,
            width=lcd_x + 20.0, height=lcd_y + 20.0,
            thickness=thickness_by_key.get(key, 0.5),
            x=0.0, y=0.0, z=0.0, material=material,
        ))
    auto_stack_layers(layers, params.get("H_grating", 0.001))
    return layers


def _make_grating(params: dict[str, float], layers: list[LayerParams]) -> GratingParams:
    """从参数 dict 构建 GratingParams。"""
    pitch = max(params.get("pitch", 0.128), 1e-9)
    width = max(layer.width for layer in layers)
    length = max(layer.height for layer in layers)
    return GratingParams(
        pitch=pitch,
        duty=params.get("duty", 0.5),
        height=params.get("H_grating", 0.001),
        width=width,
        count=max(1, int(math.ceil(width / pitch))),
        length=length,
        gamma=params.get("THETA", 0.0),
        x=0.0, y=0.0, z=grating_bottom_z(layers),
        material=DEFAULT_GRATING_MATERIAL,
    )


def _make_grid_spec(lcd_x: float, lcd_y: float):
    """构建 LCDPixelGridSpec。"""
    from ..models import LCDPixelGridSpec
    return LCDPixelGridSpec(
        aa_width=lcd_x, aa_height=lcd_y,
        resolution_x=max(1, int(lcd_x / 0.0192)),
        resolution_y=max(1, int(lcd_y / 0.0576)),
        subpix_x=0.0192, subpix_y=0.0576,
    )


def _candidate_label(params: dict[str, Any], max_len: int = 0) -> str:
    """生成候选参数的紧凑标签（如 ``R0.066_T18.4``）。"""
    parts = []
    for k in ("R", "THETA", "H_grating", "pitch"):
        v = params.get(k)
        if v is not None:
            parts.append(f"{k}{v:.4g}".replace(".", "p"))
    label = "_".join(parts) if parts else f"c{hash(frozenset(params.items())) % 10000}"
    if max_len and len(label) > max_len:
        label = label[:max_len]
    return label
