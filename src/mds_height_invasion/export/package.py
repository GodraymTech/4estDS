"""标准化 GeoPackage 成果交付与完整性校验。"""
from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

from ..analysis.quality import run_qc
from ..analysis.results import (
    discover_result_dirs,
    load_result_layers,
    sha256_file,
    write_json,
)
from ..analysis.spatial import read_vector, write_vector
from ..progress import Reporter, ensure_reporter


def package_results(
    source: str | Path,
    output_dir: str | Path,
    *,
    create_zip: bool = False,
    run_quality_checks: bool = True,
    reporter: Reporter | None = None,
) -> dict:
    rep = ensure_reporter(reporter)
    source_path = Path(source)
    output = Path(output_dir)
    if output.exists() and any(output.iterdir()):
        raise FileExistsError(f"交付目录必须为空: {output}")
    output.mkdir(parents=True, exist_ok=True)
    if run_quality_checks:
        rep.stage("交付前成果质检")
    qc = run_qc(source_path, output / "qc") if run_quality_checks else None
    if qc and not qc.is_valid:
        raise RuntimeError(f"成果 QC 未通过，已阻止交付: {qc.report_path}")

    rep.stage("写入 GeoPackage 图层")
    gpkg_path = output / "ecological_results.gpkg"
    layers = []
    for kind, layer in (("trees", "trees"), ("invasion", "invasion")):
        try:
            frame = load_result_layers(source_path, kind)
        except ValueError:
            continue
        write_vector(frame, gpkg_path, layer=layer)
        layers.append({"name": layer, "features": len(frame), "crs": frame.crs.to_string()})
    review_path = output / "qc" / "review.gpkg"
    if review_path.exists():
        review = read_vector(review_path, layer="review")
        write_vector(review, gpkg_path, layer="review")
        layers.append({"name": "review", "features": len(review), "crs": review.crs.to_string()})
    if not layers:
        raise ValueError("没有可交付的矢量图层")

    rep.stage("整理报告、表格与元数据")
    metadata_dir = output / "metadata"
    reports_dir = output / "reports"
    tables_dir = output / "tables"
    for directory in (metadata_dir, reports_dir, tables_dir):
        directory.mkdir(exist_ok=True)
    roots = discover_result_dirs(source_path)
    for index, root in enumerate(roots):
        manifest = root / "run.json"
        if manifest.exists():
            shutil.copy2(manifest, metadata_dir / f"run_{index + 1:04d}.json")
        for pattern, destination in (("*.md", reports_dir), ("*.html", reports_dir), ("*.csv", tables_dir)):
            for item in root.glob(pattern):
                target = destination / (item.name if len(roots) == 1 else f"{root.name}_{item.name}")
                shutil.copy2(item, target)
    if source_path.is_dir():
        for name in ("batch.json", "batch_summary.csv"):
            item = source_path / name
            if item.exists():
                shutil.copy2(item, (metadata_dir if name.endswith("json") else tables_dir) / name)
        for pattern in ("*.md", "*.html"):
            for item in source_path.glob(pattern):
                shutil.copy2(item, reports_dir / item.name)

    dictionary = {
        "trees": {
            "tree_id": "单木标识",
            "species": "树种",
            "confidence": "模型置信度",
            "crown_area": "冠幅面积（平方米）",
            "height_m": "单木株高（米）",
            "height_src": "高程数据源",
            "volume_m3": "估算树冠体积（立方米）",
        },
        "invasion": {"patch_id": "斑块标识", "species": "物种", "confidence": "模型置信度", "area_m2": "斑块面积（平方米）"},
        "review": "QC 建议人工复核对象，不参与原始指标统计",
    }
    write_json(metadata_dir / "data_dictionary.json", dictionary)
    package_manifest = {
        "schema_version": "1.0",
        "source": str(source_path),
        "format": "GeoPackage",
        "layers": layers,
        "qc_status": qc.status if qc else "skipped",
        "files": [],
    }
    write_json(output / "package.json", package_manifest)
    rep.stage("计算校验值并生成交付清单")
    files = []
    for item in sorted(output.rglob("*")):
        if item.is_file() and item.name != "package.json":
            files.append({"path": str(item.relative_to(output)), "size": item.stat().st_size, "sha256": sha256_file(item)})
    package_manifest["files"] = files
    write_json(output / "package.json", package_manifest)
    archive = None
    if create_zip:
        rep.stage("生成 ZIP 归档")
        archive = output.with_suffix(".zip")
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            for item in sorted(output.rglob("*")):
                if item.is_file():
                    bundle.write(item, arcname=str(Path(output.name) / item.relative_to(output)))
        package_manifest["zip_path"] = str(archive)
    return package_manifest
