# -*- coding: utf-8 -*-
"""VerificationAgent — independently re-verify saved models.

Workflow phase: 独立复验 (对应工作流 第6节 Step 5)
==================================================

职责
----
1. **verify_model** — 打开已保存的 ``.lts`` 模型文件，在新的 LightTools
   会话中独立执行追迹并计算全部指标。
2. **compare_with_scan** — 对比复验结果与原始扫描结果，报告偏差。
3. **validate_ray_integrity** — 验证光线的完整性：
   - 光线是否正常通过柱镜
   - RMS 是否由真实汇聚产生，而非裁光
   - 有效通量是否合理

为什么需要独立复验
------------------
工作流文档指出：扫描工具在 LightTools 自动化中产生的指标可能受会话
状态影响（未清理的旧数据、错误的 ``z_exit`` 等）。独立复验通过在新
会话中重新打开模型，消除这些潜在偏差。

使用方式
--------
>>> agent = VerificationAgent()
>>> result = agent.run_action("verify_model", model_path="path/to/model.lts",
...     original_scan={"centroid01": 250.5, "score": 40.6})
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from ..controller import LightToolsLCDGrating
from ..interop import DEFAULT_LT_EXE
from ..models import LCDPixelGridSpec, NSRayGridParams
from .base_agent import BaseAgent
from .evaluation_agent import EvaluationAgent


class VerificationAgent(BaseAgent):
    """独立模型复验 Agent。

    Usage
    -----
    >>> agent = VerificationAgent()
    >>> v = agent.run_action("verify_model", model_path="results/model.lts")
    >>> c = agent.run_action("compare_with_scan",
    ...     original_metrics={"score": 40.0},
    ...     verified_metrics=v["metrics"])
    """

    def __init__(self, lt_exe: str = DEFAULT_LT_EXE) -> None:
        super().__init__(lt_exe)
        self._verified_results: dict[str, Any] = {}

    # ------------------------------------------------------------------
    # Action registry
    # ------------------------------------------------------------------

    def _register_actions(self) -> None:
        self._actions.update({
            "verify_model": self.verify_model,
            "compare_with_scan": self.compare_with_scan,
            "validate_ray_integrity": self.validate_ray_integrity,
            "batch_verify": self.batch_verify,
        })

    # ==================================================================
    # 独立复验
    # ==================================================================

    def verify_model(
        self,
        model_path: str,
        *,
        target_period: float = 260.0,
        ns_grid_zones: int = 51,
        ns_grid_lines: int = 101,
        subtended_angle: float = 30.0,
        receiver_width: float = 300.0,
        receiver_height: float = 300.0,
        recreate_ns_grids: bool = True,
        original_scan: dict[str, Any] | None = None,
        connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """打开已保存的 ``.lts`` 模型文件，独立执行复验。

        Parameters
        ----------
        model_path : str
            要验证的 ``.lts`` 文件路径。
        target_period : float
            目标分光周期（mm）。
        ns_grid_zones, ns_grid_lines : int
            新建 NS 光线网格的分辨率。
        subtended_angle : float
            光线锥角（度）。
        receiver_width, receiver_height : float
            眼盒接收器尺寸（mm）。
        recreate_ns_grids : bool
            是否重建 NS 光线网格。设为 False 则尝试使用模型中已存在的网格。
        original_scan : dict, optional
            原始扫描结果，用于自动对比（可选）。
        connection : dict, optional
            LightTools 连接配置。若提供则复用现有会话。

        Returns
        -------
        dict
            ``{"ok": bool, "model_path": str, "metrics": {...},
              "comparison": {...}, "integrity": {...}}``
        """
        path = Path(model_path)
        if not path.exists():
            return {
                "ok": False,
                "model_path": model_path,
                "error": f"Model file not found: {model_path}",
            }

        print(f"\n{'='*60}")
        print(f"VerificationAgent: verifying {path.name}")
        print(f"{'='*60}\n")

        # ── 打开模型 ──────────────────────────────────────────
        # 使用独立 LightTools 会话进行复验
        ctrl = self._open_model(path, connection)

        # ── 枚举模型中已有的内容 ──────────────────────────────
        existing_solids = self._list_model_solids(ctrl)
        existing_sources = self._list_sources(ctrl)
        existing_receivers = self._list_receivers(ctrl)
        existing_ns_grids = self._list_ns_grids(ctrl)

        print(f"  Existing: {len(existing_solids)} solids, {len(existing_sources)} sources, "
              f"{len(existing_receivers)} receivers, {len(existing_ns_grids)} NS grids")

        # ── 创建 NS 光线网格（如需要） ────────────────────────
        if recreate_ns_grids or not existing_ns_grids:
            self._create_verification_ns_grids(ctrl, ns_grid_zones, ns_grid_lines, subtended_angle)
            # 重新枚举
            existing_ns_grids = self._list_ns_grids(ctrl)
            print(f"  Created {len(existing_ns_grids)} NS ray grids for verification")

        # ── 创建接收器（如需要） ──────────────────────────────
        rx_name = "Verification_Receiver"
        if not existing_receivers:
            rx_name, _coord = ctrl.create_eyebox_receiver_from_coordinate(
                "eyebox", receiver_width, receiver_height, 0.01,
            )
            print(f"  Created receiver: {rx_name}")
        else:
            rx_name = existing_receivers[0].get("name", "")

        # ── 执行等效点光源测量 ────────────────────────────────
        try:
            result = ctrl.measure_equivalent_point_source_period_x(
                receiver_name=rx_name,
            )
            metrics = EvaluationAgent._enrich_metrics(result, target_period, ctrl)
            print(f"  Measured: centroid01={metrics.get('centroid01')}, "
                  f"score={metrics.get('score')}")
            ok = metrics.get("centroid01") is not None
        except Exception as exc:
            print(f"  Measurement failed: {exc}")
            ok = False
            metrics = {"error": str(exc)}

        # ── 完整性验证 ────────────────────────────────────────
        integrity = self._check_integrity(ctrl, metrics, existing_solids)

        # ── 与原始结果对比 ────────────────────────────────────
        comparison = {}
        if original_scan:
            comparison = self._compare_metrics(original_scan, metrics)

        result = {
            "ok": ok,
            "model_path": model_path,
            "model_name": path.name,
            "session_id": ctrl.session_id,
            "model_contents": {
                "solids": existing_solids,
                "sources": existing_sources,
                "receivers": existing_receivers,
                "ns_grids": existing_ns_grids,
            },
            "metrics": metrics,
            "integrity": integrity,
            "comparison": comparison,
        }
        self._verified_results[model_path] = result
        return result

    # ==================================================================
    # 对比
    # ==================================================================

    @staticmethod
    def compare_with_scan(
        *,
        original_metrics: dict[str, Any] | None = None,
        verified_metrics: dict[str, Any] | None = None,
        tolerances: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        """对比原始扫描与复验结果，报告偏差。

        Parameters
        ----------
        original_metrics : dict
            原始扫描结果（通常来自 OptimizationAgent 的扫描）。
        verified_metrics : dict
            复验结果（来自 verify_model 的 metrics）。
        tolerances : dict, optional
            各字段的允许偏差，如 ``{"centroid01": 5.0, "score": 10.0}``。
            未指定则使用默认值。

        Returns
        -------
        dict
            ``{"consistent": bool, "deviations": {...}, "fields": [...]}``
        """
        if not original_metrics or not verified_metrics:
            return {"consistent": False, "error": "Both original and verified metrics required"}

        defaults = {
            "centroid01": 5.0, "peak01": 10.0, "rms_avg": 5.0,
            "mismatch": 5.0, "score": 10.0, "throughput": 0.1,
            "period_median": 5.0,
        }
        tols = dict(defaults)
        if tolerances:
            tols.update(tolerances)

        fields = [
            "centroid01", "peak01", "rms_avg", "mismatch",
            "score", "throughput", "period_median",
        ]

        deviations = {}
        consistent = True
        compared_fields = []

        for field in fields:
            orig = original_metrics.get(field)
            veri = verified_metrics.get(field)
            if orig is None or veri is None:
                continue
            compared_fields.append(field)
            dev = abs(float(veri) - float(orig))
            tol = tols.get(field, float("inf"))
            ok = dev <= tol
            deviations[field] = {
                "original": orig, "verified": veri,
                "deviation": dev, "tolerance": tol, "ok": ok,
            }
            if not ok:
                consistent = False

        summary = f"{'CONSISTENT' if consistent else 'INCONSISTENT'}"
        print(f"  Comparison: {summary} ({len(compared_fields)} fields)")
        for field, d in deviations.items():
            status = "OK" if d["ok"] else "WARN"
            print(f"    {field}: orig={d['original']}, veri={d['verified']}, "
                  f"dev={d['deviation']:.2f} ({status})")

        return {
            "consistent": consistent,
            "summary": summary,
            "fields_compared": compared_fields,
            "deviations": deviations,
        }

    # ==================================================================
    # 完整性验证
    # ==================================================================

    def validate_ray_integrity(
        self,
        *,
        metrics: dict[str, Any] | None = None,
        connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """验证光线的完整性。

        Checks
        ------
        1. **有足够的光线** — count0 + count1 > 1000
        2. **质心合理** — 在接收器范围内
        3. **不是假长周期** — mismatch / centroid01 < 25%
        4. **不是裁光** — throughput > 0.1（至少 10% 有效通量）
        5. **有至少 2 个视点** — 检测到的 centroid 区域数 >= 2

        Parameters
        ----------
        metrics : dict
            包含 ``centroid01``, ``peak01``, ``rms_avg``, ``throughput``,
            ``centroids`` 等字段的测评结果。

        Returns
        -------
        dict
            ``{"ok": bool, "checks": {...}, "warnings": [str]}``
        """
        if not metrics:
            return {"ok": False, "error": "No metrics provided", "checks": {}, "warnings": ["No metrics to validate"]}

        checks: dict[str, dict[str, Any]] = {}
        warnings: list[str] = []

        # 1. 光线数量
        centroids = metrics.get("centroids") or []
        total_rays = sum(
            int(c.get("flux", 0)) for c in centroids
        )
        has_enough_rays = total_rays > 1000
        checks["ray_count"] = {
            "ok": has_enough_rays,
            "value": total_rays,
            "threshold": 1000,
            "message": f"{'Sufficient' if has_enough_rays else 'Low'} ray count: {total_rays}",
        }
        if not has_enough_rays:
            warnings.append(f"Low ray count ({total_rays} < 1000) — results may be unreliable")

        # 2. 质心位置
        centroid01 = metrics.get("centroid01")
        if centroid01 is not None:
            centroid_ok = 50.0 < float(centroid01) < 500.0
            checks["centroid_range"] = {
                "ok": centroid_ok,
                "value": centroid01,
                "range": "[50, 500] mm",
                "message": f"Centroid01={centroid01:.1f} mm {'within' if centroid_ok else 'outside'} expected range",
            }
            if not centroid_ok:
                warnings.append(f"Centroid01={centroid01:.1f} outside expected range [50, 500] mm")

        # 3. 假长周期检测
        peak01 = metrics.get("peak01")
        if centroid01 and peak01 and float(centroid01) > 0:
            mismatch_ratio = abs(float(peak01) - float(centroid01)) / float(centroid01)
            mismatch_ok = mismatch_ratio < 0.25
            checks["false_long_period"] = {
                "ok": mismatch_ok,
                "value": mismatch_ratio,
                "threshold": 0.25,
                "message": f"Peak-centroid mismatch ratio = {mismatch_ratio:.2%} "
                           f"{'OK' if mismatch_ok else 'EXCEEDS 25% — likely false long period'}",
            }
            if not mismatch_ok:
                warnings.append(f"High mismatch ratio ({mismatch_ratio:.2%}) — possible false long period")

        # 4. 通量检查
        throughput = metrics.get("throughput")
        if throughput is not None:
            throughput_ok = float(throughput) > 0.1
            checks["throughput"] = {
                "ok": throughput_ok,
                "value": throughput,
                "threshold": 0.1,
                "message": f"Throughput = {float(throughput):.2%} "
                           f"{'adequate' if throughput_ok else 'VERY LOW — possible clipping'}",
            }
            if not throughput_ok:
                warnings.append(f"Very low throughput ({float(throughput):.2%}) — possible aperture clipping")

        # 5. 视点数量
        num_regions = len(centroids)
        has_regions = num_regions >= 2
        checks["view_regions"] = {
            "ok": has_regions,
            "value": num_regions,
            "threshold": 2,
            "message": f"{num_regions} view region(s) detected "
                       f"{'OK' if has_regions else 'NEED AT LEAST 2 for period measurement'}",
        }
        if not has_regions:
            warnings.append(f"Only {num_regions} view region(s) detected — need at least 2")

        # 总体判定
        all_ok = all(c.get("ok", False) for c in checks.values())
        overall = "PASS" if all_ok else "WARNINGS"
        if all_ok and not warnings:
            print("  Integrity: PASS — all checks passed")
        else:
            print(f"  Integrity: {overall} — {len(warnings)} warning(s)")
            for w in warnings:
                print(f"    Warning: {w}")

        return {
            "ok": all_ok,
            "overall": overall,
            "checks": checks,
            "warnings": warnings,
        }

    # ==================================================================
    # 批量复验
    # ==================================================================

    def batch_verify(
        self,
        *,
        model_paths: list[str],
        target_period: float = 260.0,
        original_results: list[dict[str, Any]] | None = None,
        connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """批量复验多个模型。

        Parameters
        ----------
        model_paths : list of str
            ``.lts`` 文件路径列表。
        target_period : float
            目标分光周期。
        original_results : list of dict, optional
            原始扫描结果列表（与 model_paths 顺序对应）。

        Returns
        -------
        dict
            ``{"results": [{...}], "summary": {...}}``
        """
        all_results: list[dict[str, Any]] = []
        for idx, mp in enumerate(model_paths):
            orig = original_results[idx] if original_results and idx < len(original_results) else None
            res = self.verify_model(
                mp,
                target_period=target_period,
                original_scan=orig,
                connection=connection,
            )
            all_results.append(res)

        # 汇总统计
        passed = sum(1 for r in all_results if r.get("ok"))
        consistent = sum(1 for r in all_results
                         if r.get("comparison", {}).get("consistent"))
        total_integrity_warnings = sum(
            len(r.get("integrity", {}).get("warnings", []))
            for r in all_results
        )

        summary = {
            "total": len(all_results),
            "passed": passed,
            "consistent_with_scan": consistent,
            "total_integrity_warnings": total_integrity_warnings,
        }
        print(f"\nBatch verification: {passed}/{len(all_results)} passed, "
              f"{consistent} consistent with scan\n")

        return {"results": all_results, "summary": summary}

    # ==================================================================
    # 内部方法
    # ==================================================================

    def _open_model(
        self, path: Path, connection: dict[str, Any] | None = None,
    ) -> LightToolsLCDGrating:
        """在独立会话中打开模型文件。"""
        # 创建新 controller（独立会话）
        ctrl = LightToolsLCDGrating(self.lt_exe)
        ctrl.start_lighttools()

        # 尝试打开文件：优先使用 OpenV3D，回退至 Cmd
        model_path_abs = str(path.resolve())
        opened = False

        # 方式 1: JSNET2 OpenV3D
        if hasattr(ctrl.js, "OpenV3D"):
            try:
                result = ctrl.js.OpenV3D(model_path_abs)
                if ctrl._status_value(result) == 0:
                    opened = True
                    ctrl.has_model = True
            except Exception:
                pass

        # 方式 2: LTAPI Cmd
        if not opened:
            for cmd in (
                f'Open "{model_path_abs}"',
                f'FileOpen "{model_path_abs}"',
                f'\\V3D Open "{model_path_abs}"',
            ):
                try:
                    result = ctrl.lt.Cmd(cmd)
                    if ctrl._status_value(result) == 0:
                        opened = True
                        break
                except Exception:
                    continue

        if not opened:
            # 最后尝试 JSNET2.NewV3D + import
            try:
                ctrl.new_model()
                ctrl.lt.Cmd(f'Merge "{model_path_abs}"')
                opened = True
            except Exception as exc:
                raise RuntimeError(
                    f"Cannot open model file {model_path_abs}. "
                    f"Try opening manually in LightTools. Error: {exc}"
                )

        ctrl.refresh_pointer()
        time.sleep(1)
        ctrl.repaint()
        print(f"  Opened model: {path.name}")
        return ctrl

    @staticmethod
    def _list_model_solids(ctrl: LightToolsLCDGrating) -> list[str]:
        """列出模型中的所有实体。"""
        from ..optical_mixins import OpticalModelMixin
        names = OpticalModelMixin.solid_names_with_keys(ctrl)
        return sorted(names.keys())

    @staticmethod
    def _list_sources(ctrl: LightToolsLCDGrating) -> list[dict[str, Any]]:
        """列出所有光源。"""
        from ..source_mixins import SourceMixin
        names = SourceMixin.source_names(ctrl)
        return [{"name": n} for n in names]

    @staticmethod
    def _list_receivers(ctrl: LightToolsLCDGrating) -> list[dict[str, Any]]:
        """列出所有接收器。"""
        from ..simulation_mixins import SimulationMixin
        keys = SimulationMixin.list_receiver_keys(ctrl)
        receivers = []
        for key in keys:
            name = SimulationMixin.db_name(ctrl, key)
            receivers.append({"key": key, "name": name or key})
        return receivers

    @staticmethod
    def _list_ns_grids(ctrl: LightToolsLCDGrating) -> list[dict[str, Any]]:
        """列出所有 NS 光线网格。"""
        from ..simulation_mixins import SimulationMixin
        keys = SimulationMixin.list_ns_grid_keys(ctrl)
        names = []
        for key in keys:
            name = SimulationMixin.db_name(ctrl, key)
            names.append({"key": key, "name": name or key})
        return names

    @staticmethod
    def _create_verification_ns_grids(
        ctrl: LightToolsLCDGrating,
        zones: int, lines: int, angle: float,
    ) -> None:
        """为复验创建标准 NS Ray Grids。"""
        grid_spec = LCDPixelGridSpec(
            aa_width=110.59, aa_height=62.208,
            resolution_x=5760, resolution_y=1080,
            subpix_x=0.0192, subpix_y=0.0576,
        )
        params = NSRayGridParams(
            group_count=3, grid_zones=zones, grid_lines=lines,
            subtended_angle=angle,
            placements=grid_spec.default_ns_grid_placements(0.0, 0.0),
        )
        ctrl.create_ns_ray_grids(params)

    @staticmethod
    def _check_integrity(
        ctrl: LightToolsLCDGrating,
        metrics: dict[str, Any],
        solid_names: list[str],
    ) -> dict[str, Any]:
        """检查模型的完整性。"""
        checks: dict[str, Any] = {}

        # 有实体
        checks["has_solids"] = bool(solid_names)

        # 有光栅实体（包含 Grating 关键字）
        checks["has_grating"] = any("Grating" in s or "grating" in s for s in solid_names)

        # 有指标
        checks["has_metrics"] = metrics.get("centroid01") is not None

        # 材料设置（检查是否设置了材料）
        try:
            mat = ctrl.db_get_text("LCD_05_Grating", "Material")
            checks["grating_material_set"] = bool(mat)
        except Exception:
            checks["grating_material_set"] = False

        return checks

    @staticmethod
    def _compare_metrics(
        original: dict[str, Any],
        verified: dict[str, Any],
        tolerances: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        """内联对比函数。"""
        return VerificationAgent.compare_with_scan(
            original_metrics=original,
            verified_metrics=verified,
            tolerances=tolerances,
        )
