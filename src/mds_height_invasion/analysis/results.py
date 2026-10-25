"""版本化运行清单与现有 GIS 成果的统一读取契约。"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any, Iterable

import geopandas as gpd
import pandas as pd

from .. import __version__
from .spatial import read_vector

SCHEMA_VERSION = "1.0"
RUN_MANIFEST = "run.json"
BATCH_MANIFEST = "batch.json"


def write_json(path: str | Path, payload: Any) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    os.replace(temporary, target)
    return target


def read_json(path: str | Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def file_fingerprint(path: str | Path) -> dict:
    source = Path(path).resolve()
    stat = source.stat()
    return {"path": str(source), "size": stat.st_size, "sha256": sha256_file(source)}


def processing_fingerprint(image_path, config, **extra) -> str:
    payload = {
        "image": file_fingerprint(image_path),
        "config": config.model_dump(mode="json") if hasattr(config, "model_dump") else config,
        "extra": extra,
        "version": __version__,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def relative_artifact(path: str | Path, root: str | Path) -> str:
    item = Path(path).resolve()
    try:
        return str(item.relative_to(Path(root).resolve()))
    except ValueError:
        return str(item)


def create_run_manifest(
    *,
    output_dir: str | Path,
    operation: str,
    summary,
    config=None,
    artifacts: dict[str, Iterable[str | Path]] | None = None,
    analysis_extent: str | Path | None = None,
    processing: dict | None = None,
    status: str = "succeeded",
    qc: dict | None = None,
) -> dict:
    root = Path(output_dir)
    indexed = {
        name: [relative_artifact(path, root) for path in paths]
        for name, paths in (artifacts or {}).items()
        if paths
    }
    if analysis_extent:
        indexed["analysis_extent"] = [relative_artifact(analysis_extent, root)]
    return {
        "schema_version": SCHEMA_VERSION,
        "product": "mds-HI",
        "product_version": __version__,
        "operation": operation,
        "status": status,
        "run_id": summary.run_id,
        "timestamp": summary.timestamp,
        "summary": asdict(summary) if is_dataclass(summary) else summary,
        "processing": processing or (
            config.model_dump(mode="json") if hasattr(config, "model_dump") else config or {}
        ),
        "artifacts": indexed,
        "qc": qc or {},
    }


def save_run_manifest(output_dir: str | Path, manifest: dict) -> Path:
    return write_json(Path(output_dir) / RUN_MANIFEST, manifest)


def read_run_manifest(source: str | Path) -> tuple[Path, dict]:
    root = Path(source)
    path = root / RUN_MANIFEST if root.is_dir() else root
    if not path.exists():
        raise FileNotFoundError(f"运行清单不存在: {path}")
    manifest = read_json(path)
    if "schema_version" not in manifest:
        raise ValueError(f"无效运行清单: {path}")
    return path.parent, manifest


def discover_result_dirs(source: str | Path) -> list[Path]:
    root = Path(source)
    if root.is_file():
        return []
    if (root / RUN_MANIFEST).exists():
        _, manifest = read_run_manifest(root)
        if manifest.get("operation") != "batch":
            return [root]
    batch_path = root / BATCH_MANIFEST
    if batch_path.exists():
        ledger = read_json(batch_path)
        return [root / item["output_dir"] for item in ledger.get("tasks", []) if item.get("status") == "succeeded"]
    children = sorted(path.parent for path in root.glob(f"*/{RUN_MANIFEST}"))
    return children or ([root] if any(root.iterdir()) else [])


def _legacy_layers(root: Path) -> dict[str, list[Path]]:
    result = {"trees": [], "invasion": []}
    for pattern, kind in (("*_trees.shp", "trees"), ("*_trees.geojson", "trees"),
                          ("*_spartina.shp", "invasion"), ("*_spartina.geojson", "invasion")):
        result[kind].extend(path for path in root.glob(pattern) if "_level_" not in path.name)
    return result


def _direct_file_matches(item: Path, kind: str) -> bool:
    fields = set(gpd.read_file(item, rows=1).columns)
    if kind == "trees":
        return "tree_id" in fields or "crown_area" in fields
    return "patch_id" in fields or "area_m2" in fields


def result_layer_paths(source: str | Path, kind: str) -> list[Path]:
    item = Path(source)
    if item.is_file() and item.suffix.lower() != ".json":
        if not _direct_file_matches(item, kind):
            raise ValueError(f"直接矢量 {item} 不是 {kind} 成果")
        return [item]
    paths = []
    for root in discover_result_dirs(item):
        manifest_path = root / RUN_MANIFEST
        if manifest_path.exists():
            manifest = read_json(manifest_path)
            paths.extend(root / relative for relative in manifest.get("artifacts", {}).get(kind, []))
        else:
            paths.extend(_legacy_layers(root).get(kind, []))
    if not paths and item.is_dir():
        paths = _legacy_layers(item).get(kind, [])
    unique = list(dict.fromkeys(path.resolve() for path in paths))
    if not unique:
        raise ValueError(f"在 {item} 中未找到 {kind} 成果")
    for path in unique:
        if not path.exists():
            raise FileNotFoundError(f"清单引用的成果不存在: {path}")
    return unique


def load_result_layers(source: str | Path, kind: str) -> gpd.GeoDataFrame:
    frames = []
    for index, path in enumerate(result_layer_paths(source, kind)):
        frame = read_vector(path).copy()
        if frames and frame.crs != frames[0].crs:
            frame = frame.to_crs(frames[0].crs)
        frame["source_run"] = str(path.parent)
        frame["source_feature"] = [f"{index}:{value}" for value in range(len(frame))]
        frames.append(frame)
    combined = gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs=frames[0].crs)
    id_field = "tree_id" if kind == "trees" else "patch_id"
    if id_field not in combined:
        combined[id_field] = [f"{kind[:2].upper()}_{index:06d}" for index in range(1, len(combined) + 1)]
    if "confidence" not in combined:
        combined["confidence"] = 1.0
    return combined


def analysis_extent_paths(source: str | Path) -> list[Path]:
    item = Path(source)
    if item.is_file():
        return []
    paths = []
    for root in discover_result_dirs(item):
        manifest_path = root / RUN_MANIFEST
        if not manifest_path.exists():
            continue
        manifest = read_json(manifest_path)
        paths.extend(root / relative for relative in manifest.get("artifacts", {}).get("analysis_extent", []))
    return [path for path in paths if path.exists()]
