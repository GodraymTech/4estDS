from __future__ import annotations

from pathlib import Path
from typing import List, Optional
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from ..contracts import InvasionPatch, TreeObservation
from ..log import get_logger

log = get_logger("report_charts")


class EcologicalChartGenerator:

    @staticmethod
    def plot_crown_area_distribution(
        observations: List[TreeObservation],
        output_image: str | Path,
        dpi: int = 150,
    ) -> Optional[Path]:
        crown_areas = [
            obs.crown_area_m2
            for obs in observations
            if obs.crown_area_m2 is not None and obs.crown_area_m2 > 0.0
        ]

        if not crown_areas:
            return None

        out_p = Path(output_image)
        out_p.parent.mkdir(parents=True, exist_ok=True)

        fig, ax = plt.subplots(figsize=(8, 5))
        n, bins, patches = ax.hist(
            crown_areas,
            bins=min(20, max(5, len(crown_areas) // 5)),
            color="#2E7D32",
            edgecolor="#1B5E20",
            alpha=0.85,
        )

        mean_val = float(np.mean(crown_areas))
        p95_val = float(np.percentile(crown_areas, 95))

        ax.axvline(mean_val, color="#D32F2F", linestyle="--", linewidth=2, label=f"Mean: {mean_val:.2f}m²")
        ax.axvline(p95_val, color="#FF8F00", linestyle=":", linewidth=2, label=f"P95: {p95_val:.2f}m²")

        ax.set_title("Mangrove Tree Crown Area Distribution", fontsize=14, pad=12)
        ax.set_xlabel("Crown Area (m²)", fontsize=11)
        ax.set_ylabel("Tree Count (stems)", fontsize=11)
        ax.grid(True, linestyle="--", alpha=0.5)
        ax.legend(frameon=True)

        fig.tight_layout()
        fig.savefig(out_p, dpi=dpi)
        plt.close(fig)

        log.info("单木冠幅面积分布统计图表生成成功: '{}'", out_p)
        return out_p

    @staticmethod
    def plot_invasion_size_ladder(
        patches: List[InvasionPatch],
        output_image: str | Path,
        dpi: int = 150,
    ) -> Optional[Path]:
        if not patches:
            return None

        out_p = Path(output_image)
        out_p.parent.mkdir(parents=True, exist_ok=True)

        areas = [p.area_m2 for p in patches]

        small = sum(1 for a in areas if a < 100.0)
        medium = sum(1 for a in areas if 100.0 <= a < 500.0)
        large = sum(1 for a in areas if a >= 500.0)

        categories = ["Small (<100m²)", "Medium (100-500m²)", "Large (>=500m²)"]
        counts = [small, medium, large]
        colors = ["#81C784", "#FFB74D", "#E57373"]

        fig, ax = plt.subplots(figsize=(7, 5))
        bars = ax.bar(categories, counts, color=colors, edgecolor="#424242", width=0.55)

        for bar in bars:
            h = bar.get_height()
            if h > 0:
                ax.text(bar.get_x() + bar.get_width() / 2.0, h + 0.1, f"{int(h)}", ha="center", va="bottom", fontsize=11)

        ax.set_title("Spartina Invasion Patch Scale Distribution", fontsize=13, pad=12)
        ax.set_ylabel("Patch Count", fontsize=11)
        ax.grid(axis="y", linestyle="--", alpha=0.5)

        fig.tight_layout()
        fig.savefig(out_p, dpi=dpi)
        plt.close(fig)

        log.info("外来入侵斑块规模梯队图表生成成功: '{}'", out_p)
        return out_p
