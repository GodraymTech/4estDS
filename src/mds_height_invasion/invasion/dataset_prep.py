"""互花米草 (Spartina) 小样本 YOLO-Seg 分割数据集生成工具.

从大幅面正射影像 (TIF) 与地理标注矢量 (SHP) 中切取高信度切片，
自动完成投影对齐、边界裁剪、坐标归一化转换、负样本补充与 train/val 划分。
"""

from __future__ import annotations

import argparse
import random
import shutil
from pathlib import Path
from typing import Any, Dict, List, Tuple

import geopandas as gpd
import numpy as np
from PIL import Image
import rasterio
from rasterio.windows import Window
from shapely.geometry import MultiPolygon, Polygon, box

from mds_height_invasion.log import get_logger

logger = get_logger("spartina_dataset_prep")


def _get_polygon_candidates(
    polys: List[Polygon | MultiPolygon],
    inv_t: rasterio.Affine,
    transform: rasterio.Affine,
    w_tif: int,
    h_tif: int,
    tile_size: int = 1024,
    step: int = 800,
) -> List[Tuple[int, int]]:
    """根据多边形分布生成覆盖切片窗口左上角 (col_off, row_off)."""
    candidate_windows: List[Tuple[int, int]] = []

    for poly in polys:
        minx, miny, maxx, maxy = poly.bounds
        c1, r1 = inv_t * (minx, maxy)
        c2, r2 = inv_t * (maxx, miny)
        col_min, col_max = min(c1, c2), max(c1, c2)
        row_min, row_max = min(r1, r2), max(r1, r2)

        pw = col_max - col_min
        ph = row_max - row_min

        if pw <= tile_size and ph <= tile_size:
            # 尺寸小于切片，以多边形中心为切片中心
            c_cen = (col_min + col_max) / 2
            r_cen = (row_min + row_max) / 2
            c_off = int(np.clip(c_cen - tile_size / 2, 0, w_tif - tile_size))
            r_off = int(np.clip(r_cen - tile_size / 2, 0, h_tif - tile_size))
            candidate_windows.append((c_off, r_off))
        else:
            # 较大连片斑块，按步长平铺网格覆盖
            for c_start in range(int(col_min), int(col_max), step):
                for r_start in range(int(row_min), int(row_max), step):
                    c_off = int(np.clip(c_start, 0, w_tif - tile_size))
                    r_off = int(np.clip(r_start, 0, h_tif - tile_size))
                    p1 = transform * (c_off, r_off)
                    p2 = transform * (c_off + tile_size, r_off + tile_size)
                    w_box = box(
                        min(p1[0], p2[0]), min(p1[1], p2[1]),
                        max(p1[0], p2[0]), max(p1[1], p2[1]),
                    )
                    if poly.intersects(w_box):
                        candidate_windows.append((c_off, r_off))

    # 去重
    unique_windows: List[Tuple[int, int]] = []
    seen = set()
    for c, r in candidate_windows:
        if (c, r) not in seen:
            seen.add((c, r))
            unique_windows.append((c, r))

    return unique_windows


def _select_high_coverage_tiles(
    candidate_windows: List[Tuple[int, int]],
    polys: List[Polygon | MultiPolygon],
    transform: rasterio.Affine,
    tile_size: int = 1024,
    coverage_target: float = 0.90,
) -> List[Tuple[int, int]]:
    """贪心法选取高覆盖率正样本切片子集."""
    poly_boxes = []
    for c, r in candidate_windows:
        p1 = transform * (c, r)
        p2 = transform * (c + tile_size, r + tile_size)
        b = box(
            min(p1[0], p2[0]), min(p1[1], p2[1]),
            max(p1[0], p2[0]), max(p1[1], p2[1]),
        )
        poly_boxes.append(b)

    poly_areas = [p.area for p in polys]
    covered_poly_area = np.zeros(len(polys))
    selected_indices: List[int] = []

    for i, b in enumerate(poly_boxes):
        has_new = False
        for p_id, p in enumerate(polys):
            if p.intersects(b):
                inter_area = p.intersection(b).area
                if covered_poly_area[p_id] < coverage_target * poly_areas[p_id]:
                    has_new = True
                covered_poly_area[p_id] += inter_area
        if has_new:
            selected_indices.append(i)

    # 兜底：若仍有个别小多边形未达到目标，补充包含它的窗口
    for p_id, p in enumerate(polys):
        if covered_poly_area[p_id] < 0.5 * poly_areas[p_id]:
            for i, b in enumerate(poly_boxes):
                if i not in selected_indices and p.intersects(b):
                    selected_indices.append(i)
                    covered_poly_area[p_id] += p.intersection(b).area
                    break

    selected_tiles = [candidate_windows[i] for i in selected_indices]
    return selected_tiles


def _find_negative_tiles(
    src: rasterio.DatasetReader,
    grass_union: Polygon | MultiPolygon,
    tile_size: int = 1024,
    neg_count: int = 15,
    buffer_dist: float = 100.0,
) -> List[Tuple[int, int]]:
    """在远离互花米草的非空区域采样高信度背景负样本切片."""
    transform = src.transform
    w_tif, h_tif = src.width, src.height
    grass_buffer = grass_union.buffer(buffer_dist)

    candidates: List[Tuple[int, int]] = []
    # 按步长 2048 粗筛
    step = 2048
    for r in range(1000, h_tif - tile_size - 1000, step):
        for c in range(1000, w_tif - tile_size - 1000, step):
            p1 = transform * (c, r)
            p2 = transform * (c + tile_size, r + tile_size)
            tb = box(
                min(p1[0], p2[0]), min(p1[1], p2[1]),
                max(p1[0], p2[0]), max(p1[1], p2[1]),
            )
            if not tb.intersects(grass_buffer):
                # 快速验证切片非 nodata
                img = src.read(window=Window(c, r, tile_size, tile_size))
                if img.shape[0] >= 4:
                    valid_mask = img[3] > 0
                else:
                    valid_mask = img[:3].sum(axis=0) > 0

                if np.mean(valid_mask) > 0.98 and np.std(img[:3]) > 10:
                    candidates.append((c, r))

    if len(candidates) <= neg_count:
        return candidates

    # 均匀抽样 neg_count 个
    step_idx = max(1, len(candidates) // neg_count)
    selected = [candidates[i] for i in range(0, len(candidates), step_idx)][:neg_count]
    return selected


def _extract_yolo_labels_for_tile(
    c_off: int,
    r_off: int,
    tile_size: int,
    transform: rasterio.Affine,
    inv_t: rasterio.Affine,
    gdf: gpd.GeoDataFrame,
    min_area_px: float = 50.0,
    simplify_tol: float = 0.5,
) -> List[str]:
    """计算单个切片与所有互花米草多边形的相交区域并转为 YOLO-Seg txt 行."""
    p1 = transform * (c_off, r_off)
    p2 = transform * (c_off + tile_size, r_off + tile_size)
    tile_box = box(
        min(p1[0], p2[0]), min(p1[1], p2[1]),
        max(p1[0], p2[0]), max(p1[1], p2[1]),
    )

    # 像元面积转换
    px_area_m2 = abs(transform.a * transform.e)
    min_area_geo = min_area_px * px_area_m2

    label_lines: List[str] = []

    for geom in gdf.geometry:
        if not geom.intersects(tile_box):
            continue

        clipped = geom.intersection(tile_box)
        if clipped.is_empty:
            continue

        # 展开 MultiPolygon
        sub_polys: List[Polygon] = []
        if clipped.geom_type == "Polygon":
            sub_polys.append(clipped)
        elif clipped.geom_type == "MultiPolygon":
            sub_polys.extend([p for p in clipped.geoms if p.geom_type == "Polygon"])

        for p in sub_polys:
            if p.area < min_area_geo:
                continue

            # 拓扑简化保持紧凑
            if simplify_tol > 0:
                p_simplified = p.simplify(simplify_tol * abs(transform.a), preserve_topology=True)
                if p_simplified.geom_type == "Polygon":
                    p = p_simplified

            coords = list(p.exterior.coords)
            norm_pts: List[str] = []
            for gx, gy in coords:
                col, row = inv_t * (gx, gy)
                nx = np.clip((col - c_off) / tile_size, 0.0, 1.0)
                ny = np.clip((row - r_off) / tile_size, 0.0, 1.0)
                norm_pts.extend([f"{nx:.6f}", f"{ny:.6f}"])

            # 至少需要 3 个顶点 (6 个数值)
            if len(norm_pts) >= 6:
                label_lines.append("0 " + " ".join(norm_pts))

    return label_lines


def build_spartina_dataset(
    tif_path: str | Path,
    shp_path: str | Path,
    output_dir: str | Path,
    tile_size: int = 1024,
    val_ratio: float = 0.2,
    neg_count: int = 15,
    min_poly_px: float = 50.0,
    random_seed: int = 42,
) -> Dict[str, Any]:
    """自动化构建互花米草小样本 YOLO-Seg 训练数据集.

    Args:
        tif_path: 高分辨率正射影像 (RGB/RGBA) 路径.
        shp_path: 互花米草人工或先验分割矢量 (Shapefile) 路径.
        output_dir: 数据集输出根目录 (如 data/invasion/spartina_seg_dataset).
        tile_size: 训练切片大小 (默认 1024x1024).
        val_ratio: 验证集比例 (默认 0.2, 即 8:2 划分).
        neg_count: 纯背景负样本切片数量 (默认 15).
        min_poly_px: 最小有效多边形相交像素面积阈值 (默认 50).
        random_seed: 随机数种子.

    Returns:
        数据集构建统计指标字典.
    """
    tif_p = Path(tif_path).resolve()
    shp_p = Path(shp_path).resolve()
    out_p = Path(output_dir).resolve()

    if not tif_p.exists():
        raise FileNotFoundError(f"TIF 文件不存在: {tif_p}")
    if not shp_p.exists():
        raise FileNotFoundError(f"SHP 文件不存在: {shp_p}")

    logger.info("开始构建互花米草小样本训练数据集: TIF=%s, SHP=%s", tif_p.name, shp_p.name)

    # 1. 读取 TIF 与矢量
    with rasterio.open(tif_p) as src:
        tif_crs = src.crs
        transform = src.transform
        inv_t = ~transform
        w_tif, h_tif = src.width, src.height

        gdf = gpd.read_file(shp_p)
        if gdf.crs != tif_crs:
            logger.info("重新投影矢量数据: %s -> %s", gdf.crs, tif_crs)
            gdf = gdf.to_crs(tif_crs)

        polys = list(gdf.geometry)
        logger.info("输入矢量多边形数量: %d, 总面积: %.2f m²", len(polys), gdf.area.sum())

        # 2. 筛选正样本覆盖切片
        candidates = _get_polygon_candidates(
            polys, inv_t, transform, w_tif, h_tif, tile_size=tile_size, step=800
        )
        selected_pos_tiles = _select_high_coverage_tiles(
            candidates, polys, transform, tile_size=tile_size, coverage_target=0.90
        )
        logger.info("优选正样本切片窗口数量: %d (覆盖全部 %d 个多边形)", len(selected_pos_tiles), len(polys))

        # 3. 采样纯背景负样本
        grass_union = gdf.union_all() if hasattr(gdf, "union_all") else gdf.unary_union
        selected_neg_tiles = _find_negative_tiles(
            src, grass_union, tile_size=tile_size, neg_count=neg_count, buffer_dist=100.0
        )
        logger.info("优选背景负样本切片数量: %d", len(selected_neg_tiles))

        # 4. 准备目录结构
        img_train_dir = out_p / "images" / "train"
        img_val_dir = out_p / "images" / "val"
        lbl_train_dir = out_p / "labels" / "train"
        lbl_val_dir = out_p / "labels" / "val"

        for d in [img_train_dir, img_val_dir, lbl_train_dir, lbl_val_dir]:
            if d.exists():
                shutil.rmtree(d)
            d.mkdir(parents=True, exist_ok=True)

        # 5. 划分数据集 (分层打乱)
        rng = random.Random(random_seed)
        rng.shuffle(selected_pos_tiles)
        rng.shuffle(selected_neg_tiles)

        n_pos_val = int(len(selected_pos_tiles) * val_ratio)
        pos_val = selected_pos_tiles[:n_pos_val]
        pos_train = selected_pos_tiles[n_pos_val:]

        n_neg_val = max(1, int(len(selected_neg_tiles) * val_ratio))
        neg_val = selected_neg_tiles[:n_neg_val]
        neg_train = selected_neg_tiles[n_neg_val:]

        all_tasks = [
            (pos_train, "train", True),
            (pos_val, "val", True),
            (neg_train, "train", False),
            (neg_val, "val", False),
        ]

        tile_counter = 0
        total_poly_labels = 0

        for tile_list, split, is_pos in all_tasks:
            target_img_dir = img_train_dir if split == "train" else img_val_dir
            target_lbl_dir = lbl_train_dir if split == "train" else lbl_val_dir

            for c_off, r_off in tile_list:
                tile_counter += 1
                prefix = "spartina_pos" if is_pos else "spartina_neg"
                base_name = f"{prefix}_{c_off}_{r_off}"

                # 读取 RGB 图像并保存高质量 JPEG
                raw = src.read(window=Window(c_off, r_off, tile_size, tile_size))
                # 仅保留前3通道 RGB
                rgb = raw[:3].transpose(1, 2, 0)
                if rgb.dtype != np.uint8:
                    rgb = np.clip(rgb, 0, 255).astype(np.uint8)

                img = Image.fromarray(rgb)
                img_path = target_img_dir / f"{base_name}.jpg"
                img.save(img_path, format="JPEG", quality=95)

                # 生成 label 文件
                lbl_path = target_lbl_dir / f"{base_name}.txt"
                if is_pos:
                    lines = _extract_yolo_labels_for_tile(
                        c_off, r_off, tile_size, transform, inv_t, gdf, min_area_px=min_poly_px
                    )
                    with open(lbl_path, "w", encoding="utf-8") as f:
                        if lines:
                            f.write("\n".join(lines) + "\n")
                    total_poly_labels += len(lines)
                else:
                    # 负样本为空 txt
                    lbl_path.touch()

    # 6. 生成 data.yaml
    data_yaml_path = out_p / "data.yaml"
    yaml_content = f"""# 互花米草 (Spartina alterniflora) YOLO-Seg 分割小样本数据集
path: {out_p.as_posix()}
train: images/train
val: images/val

names:
  0: spartina
"""
    with open(data_yaml_path, "w", encoding="utf-8") as f:
        f.write(yaml_content)

    train_count = len(pos_train) + len(neg_train)
    val_count = len(pos_val) + len(neg_val)
    total_count = train_count + val_count

    stats = {
        "output_dir": str(out_p),
        "data_yaml": str(data_yaml_path),
        "total_tiles": total_count,
        "train_tiles": train_count,
        "val_tiles": val_count,
        "pos_tiles": len(selected_pos_tiles),
        "neg_tiles": len(selected_neg_tiles),
        "total_labels": total_poly_labels,
        "tile_size": tile_size,
    }

    logger.info(
        "数据集构建完成: 总切片=%d (训练=%d, 验证=%d, 正样本=%d, 负样本=%d, 标注多边形=%d)",
        total_count, train_count, val_count, len(selected_pos_tiles), len(selected_neg_tiles), total_poly_labels
    )
    return stats


def main() -> None:
    """CLI 入口."""
    parser = argparse.ArgumentParser(description="互花米草 YOLO-Seg 数据集生成工具")
    parser.add_argument("--tif", required=True, help="正射影像 TIF 路径")
    parser.add_argument("--shp", required=True, help="互花米草矢量 SHP 路径")
    parser.add_argument("--output", required=True, help="数据集输出目录")
    parser.add_argument("--tile-size", type=int, default=1024, help="切片尺寸 (默认 1024)")
    parser.add_argument("--val-ratio", type=float, default=0.2, help="验证集比例 (默认 0.2)")
    parser.add_argument("--neg-count", type=int, default=15, help="负样本切片数量 (默认 15)")
    args = parser.parse_args()

    stats = build_spartina_dataset(
        tif_path=args.tif,
        shp_path=args.shp,
        output_dir=args.output,
        tile_size=args.tile_size,
        val_ratio=args.val_ratio,
        neg_count=args.neg_count,
    )

    print("\n" + "=" * 50)
    print(" 互花米草小样本训练数据集构建成功！")
    print("=" * 50)
    for k, v in stats.items():
        print(f" - {k}: {v}")
    print("=" * 50)


if __name__ == "__main__":
    main()
