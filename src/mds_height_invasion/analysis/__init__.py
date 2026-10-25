"""遥感成果的空间分析、质量评估与变化监测 API。"""
from .compare import compare_results
from .evaluate import evaluate_results
from .quality import QualityReport, run_qc
from .results import load_result_layers, read_run_manifest
from .summarize import summarize_results

__all__ = [
    "QualityReport",
    "compare_results",
    "evaluate_results",
    "load_result_layers",
    "read_run_manifest",
    "run_qc",
    "summarize_results",
]
