# -*- coding: utf-8 -*-
"""EvaluationAgent — compute split-period metrics and merit scores.

Workflow phase: 核心指标 + 推荐 merit function (对应工作流 第4、5节)

Metrics implemented (per workflow document)
--------------------------------------------
- ``centroid01``   : centroid spacing between adjacent view groups
- ``peak01``       : peak spacing between adjacent view groups
- ``rms_avg``      : energy-weighted RMS of the view groups
- ``mismatch``     : ``abs(peak01 - centroid01)`` — identifies false
                     long-period solutions
- ``score``        : ``abs(centroid01 - target) + 0.8 * rms_avg
                      + 0.4 * mismatch``  — combined merit function
- ``throughput``   : effective ray fraction (total_flux / source_power)

Responsibilities
----------------
- Read illuminance mesh data from the receiver.
- Analyse the 1-D cross-section profile (Y-averaged).
- Detect individual view-group regions via peak finding.
- Compute centroid and RMS per group.
- Pair adjacent groups and compute period metrics.
- Rank / filter candidates by score, centroid, RMS.

Code sources
------------
- ``simulation_mixins.SimulationMixin`` — centroid_regions_from_mesh_profile,
  adjacent_beam_pair_from_centroids, receiver_mesh_centroid_x,
  analyze_receiver_mesh_profile, median_value, measurement_source_pitch.
"""

from __future__ import annotations

import math
from typing import Any

from .base_agent import BaseAgent


class EvaluationAgent(BaseAgent):
    """Evaluate LCD grating split-period performance.

    Usage
    -----
    >>> agent = EvaluationAgent()
    >>> agent.connect()
    >>> result = agent.run_action("measure_period_metrics",
    ...     receiver_name="Eyebox_DummyPlane_Receiver",
    ...     target_period=260.0)
    """

    # ------------------------------------------------------------------
    # Action registry
    # ------------------------------------------------------------------

    def _register_actions(self) -> None:
        self._actions.update({
            "measure_period_metrics": self.measure_period_metrics,
            "read_mesh_profile": self.read_mesh_profile,
            "detect_view_regions": self.detect_view_regions,
            "compute_score": self.compute_score,
            "rank_candidates": self.rank_candidates,
            "filter_false_long_period": self.filter_false_long_period,
            "measure_ns_grid_centroid": self.measure_ns_grid_centroid,
        })

    # ------------------------------------------------------------------
    # Primary metric action
    # ------------------------------------------------------------------

    def measure_period_metrics(
        self,
        receiver_name: str = "Eyebox_DummyPlane_Receiver",
        *,
        target_period: float = 260.0,
        connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Run equi alent point-source period measurement and compute all
        metrics defined in the workflow document.

        Parameters
        ----------
        receiver_name : str
            Name of the receiver entity.
        target_period : float
            Target split period in mm (default 260.0 for Sharp 3.0).
        connection : dict, optional
            Session connection spec.

        Returns
        -------
        metrics : dict
            Contains centroids, periods, beam_pair, beam_spacing,
            centroid01, peak01, rms_avg, mismatch, score, throughput,
            and measurement metadata.
        """
        ctrl = self.controller if self._controller else self.connect(connection)
        result = ctrl.measure_equivalent_point_source_period_x(
            receiver_name=receiver_name,
        )
        # Enrich with computed metrics
        return self._enrich_metrics(result, target_period, ctrl)

    def measure_ns_grid_centroid(
        self,
        receiver_name: str = "Eyebox_DummyPlane_Receiver",
        *, connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Quick single-NS-grid centroid measurement (first grid only)."""
        ctrl = self.controller if self._controller else self.connect(connection)
        result = ctrl.measure_first_ns_grid_eyebox_x(receiver_name=receiver_name)
        return {
            "centroid_x": result.get("centroid_x"),
            "peak_x": result.get("peak_x"),
            "total_flux": result.get("total_flux"),
            "receiver": receiver_name,
        }

    # ------------------------------------------------------------------
    # Mesh profile analysis
    # ------------------------------------------------------------------

    def read_mesh_profile(
        self,
        receiver_name: str = "Eyebox_DummyPlane_Receiver",
        *, connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Read and analyse the receiver's 1-D Y-averaged profile."""
        ctrl = self.controller if self._controller else self.connect(connection)
        mesh_info = ctrl.receiver_mesh_info(receiver_name)
        mesh_data = ctrl.read_receiver_illuminance_mesh(receiver_name, mesh_info)
        profile = ctrl.analyze_receiver_mesh_profile(mesh_data, mesh_info)
        return {
            "receiver": receiver_name,
            "mesh_info": mesh_info,
            "profile_stats": {
                "total_flux": profile["total"],
                "max_value": profile["max_value"],
                "y_span": profile["y_span"],
                "y_min": profile["y_min"],
                "y_max": profile["y_max"],
            },
        }

    def detect_view_regions(
        self,
        receiver_name: str = "Eyebox_DummyPlane_Receiver",
        *, connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Detect individual view-group regions and compute centroids.

        Returns
        -------
        dict with ``centroids``, ``periods``, ``period_median``,
        ``beam_pair``, ``beam_spacing``.
        """
        ctrl = self.controller if self._controller else self.connect(connection)
        mesh_info = ctrl.receiver_mesh_info(receiver_name)
        mesh_data = ctrl.read_receiver_illuminance_mesh(receiver_name, mesh_info)
        centroids, periods = ctrl.centroid_regions_from_mesh_profile(mesh_data, mesh_info)
        beam_pair, beam_spacing = ctrl.adjacent_beam_pair_from_centroids(centroids)
        return {
            "centroids": centroids,
            "periods": periods,
            "period_median": ctrl.median_value(periods),
            "beam_pair": beam_pair,
            "beam_spacing": beam_spacing,
            "num_regions": len(centroids),
        }

    # ------------------------------------------------------------------
    # Score computation (workflow §5)
    # ------------------------------------------------------------------

    @staticmethod
    def compute_score(
        *,
        centroid01: float,
        peak01: float,
        rms_avg: float,
        target_period: float = 260.0,
        rms_weight: float = 0.8,
        mismatch_weight: float = 0.4,
        throughput: float | None = None,
        throughput_penalty_weight: float = 0.0,
    ) -> dict[str, float]:
        """Compute the workflow-defined merit score.

        ``score = abs(centroid01 - target)
                + rms_weight * rms_avg
                + mismatch_weight * abs(peak01 - centroid01)``

        If *throughput* is provided and *throughput_penalty_weight* > 0,
        a penalty term is added when throughput falls below 80 %.

        Parameters
        ----------
        centroid01 : float
            Measured centroid split period.
        peak01 : float
            Measured peak split period.
        rms_avg : float
            Average RMS width.
        target_period : float
            Target period (mm).
        rms_weight : float
            RMS weight in score (default 0.8).
        mismatch_weight : float
            Peak-centroid mismatch weight (default 0.4).
        throughput : float, optional
            Throughput fraction (0..1).
        throughput_penalty_weight : float
            Extra penalty coefficient for low throughput.

        Returns
        -------
        metrics : dict
            ``centroid01``, ``peak01``, ``rms_avg``, ``mismatch``,
            ``score``, ``throughput``, ``score_breakdown``.
        """
        mismatch = abs(peak01 - centroid01)
        period_error = abs(centroid01 - target_period)
        score = period_error + rms_weight * rms_avg + mismatch_weight * mismatch

        throughput = float(throughput or 1.0)
        throughput_penalty = 0.0
        if throughput_penalty_weight > 0.0 and throughput < 0.8:
            throughput_penalty = throughput_penalty_weight * (0.8 - throughput)
            score += throughput_penalty

        return {
            "centroid01": centroid01,
            "peak01": peak01,
            "rms_avg": rms_avg,
            "mismatch": mismatch,
            "score": score,
            "throughput": throughput,
            "score_breakdown": {
                "period_error": period_error,
                "rms_contribution": rms_weight * rms_avg,
                "mismatch_contribution": mismatch_weight * mismatch,
                "throughput_penalty": throughput_penalty,
            },
        }

    # ------------------------------------------------------------------
    # Candidate ranking & filtering (workflow §7 — 结果分析工具)
    # ------------------------------------------------------------------

    @staticmethod
    def rank_candidates(
        candidates: list[dict[str, Any]],
        sort_by: str = "score",
        top_n: int | None = None,
    ) -> list[dict[str, Any]]:
        """Rank a list of candidate result dicts by a numeric field.

        Parameters
        ----------
        candidates : list of dict
            Each dict should contain the field specified by *sort_by*.
        sort_by : str
            Field to sort by (``"score"``, ``"centroid01"``, ``"rms_avg"``,
            ``"period_median"``).  Default ``"score"`` (ascending).
        top_n : int, optional
            Return only the first *top_n* entries.

        Returns
        -------
        list of dict, sorted.
        """
        if not candidates:
            return []
        key = sort_by if sort_by in candidates[0] else "score"
        reverse = key in ("centroid01", "peak01", "period_median")  # larger is better
        ranked = sorted(candidates, key=lambda c: float(c.get(key, 0.0)), reverse=reverse)
        if top_n is not None and top_n > 0:
            ranked = ranked[:top_n]
        return ranked

    @staticmethod
    def filter_false_long_period(
        candidates: list[dict[str, Any]],
        max_mismatch_ratio: float = 0.25,
        min_centroid: float = 50.0,
        min_count: int = 1000,
        min_throughput: float = 0.0,
    ) -> list[dict[str, Any]]:
        """Remove candidates that are likely false long-period solutions.

        Filters:
        - ``mismatch / centroid01 > max_mismatch_ratio`` → false peak
        - ``centroid01 < min_centroid`` → not a real split
        - ``count < min_count`` → insufficient rays
        - ``throughput < min_throughput`` → too much light loss
        """
        filtered: list[dict[str, Any]] = []
        for c in candidates:
            centroid01 = float(c.get("centroid01", c.get("centroid_x", 0.0)))
            mismatch = float(c.get("mismatch", abs(c.get("peak01", 0.0) - centroid01)))
            count = int(c.get("count0", 0)) + int(c.get("count1", 0))
            throughput = float(c.get("throughput", c.get("total_flux", 1.0)))

            # False-peak detection
            if centroid01 > 0 and mismatch / max(centroid01, 1e-9) > max_mismatch_ratio:
                continue
            if centroid01 < min_centroid:
                continue
            if count < min_count:
                continue
            if throughput < min_throughput - 1e-9:
                continue
            filtered.append(c)
        return filtered

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _enrich_metrics(
        raw: dict[str, Any],
        target_period: float,
        ctrl: Any,
    ) -> dict[str, Any]:
        """Add workflow-defined metrics to a raw measurement result."""
        centroids = raw.get("centroids") or []
        periods = raw.get("periods") or []
        beam_pair = raw.get("beam_pair") or []
        beam_spacing = raw.get("beam_spacing")

        # Derive centroid01 / peak01 from the strongest beam pair
        centroid01 = float(beam_spacing) if beam_spacing is not None else None
        peak01: float | None = None
        if beam_pair and len(beam_pair) == 2:
            p0 = float(beam_pair[0].get("peak_x", 0.0))
            p1 = float(beam_pair[1].get("peak_x", 0.0))
            peak01 = abs(p1 - p0)

        rms_avg = None
        if beam_pair:
            rms_values = [
                float(b.get("rms", 0.0))
                for b in beam_pair if b.get("rms") is not None
            ]
            # Fallback: approximate RMS from flux distribution width
            if not rms_values:
                rms_values = []
                for b in beam_pair:
                    w = abs(float(b.get("end_x", 0.0)) - float(b.get("start_x", 0.0)))
                    rms_values.append(w / (2.0 * math.sqrt(3.0)))  # uniform approx
            rms_avg = sum(rms_values) / max(len(rms_values), 1) if rms_values else None

        throughput = None
        total_flux = raw.get("total_flux")
        centroids_flux = sum(float(c.get("flux", 0.0)) for c in centroids)
        if total_flux and total_flux > 0:
            throughput = min(1.0, centroids_flux / float(total_flux))

        # Build enriched result
        enriched = dict(raw)
        enriched["centroid01"] = centroid01
        enriched["peak01"] = peak01
        enriched["rms_avg"] = rms_avg
        enriched["mismatch"] = abs(peak01 - centroid01) if (peak01 is not None and centroid01 is not None) else None
        enriched["throughput"] = throughput

        # Score
        if centroid01 is not None and rms_avg is not None:
            score_metrics = EvaluationAgent.compute_score(
                centroid01=centroid01,
                peak01=peak01 or centroid01,
                rms_avg=rms_avg,
                target_period=target_period,
                throughput=throughput,
            )
            enriched.update(score_metrics)

        return enriched
