from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Set, Tuple
from shapely.geometry import Point, Polygon, box as shapely_box
from shapely.geometry.base import BaseGeometry


class SpatialGridIndex:

    def __init__(self, cell_size: float = 50.0):
        self.cell_size = float(cell_size)
        self._grid: Dict[Tuple[int, int], List[Tuple[int, Tuple[float, float, float, float], Any]]] = {}
        self._items: Dict[int, Tuple[Tuple[float, float, float, float], Any]] = {}
        self._next_id = 1

    def _get_cell_coords(self, x: float, y: float) -> Tuple[int, int]:
        return int(math.floor(x / self.cell_size)), int(math.floor(y / self.cell_size))

    def insert(self, bbox: Tuple[float, float, float, float], item: Any) -> int:
        item_id = self._next_id
        self._next_id += 1
        self._items[item_id] = (bbox, item)
        minx, miny, maxx, maxy = bbox
        c_min_x, c_min_y = self._get_cell_coords(minx, miny)
        c_max_x, c_max_y = self._get_cell_coords(maxx, maxy)

        for cx in range(c_min_x, c_max_x + 1):
            for cy in range(c_min_y, c_max_y + 1):
                cell_key = (cx, cy)
                if cell_key not in self._grid:
                    self._grid[cell_key] = []
                self._grid[cell_key].append((item_id, bbox, item))

        return item_id

    def query_bbox(self, bbox: Tuple[float, float, float, float]) -> List[Any]:
        minx, miny, maxx, maxy = bbox
        c_min_x, c_min_y = self._get_cell_coords(minx, miny)
        c_max_x, c_max_y = self._get_cell_coords(maxx, maxy)

        candidate_ids: Set[int] = set()
        for cx in range(c_min_x, c_max_x + 1):
            for cy in range(c_min_y, c_max_y + 1):
                cell_items = self._grid.get((cx, cy))
                if cell_items:
                    for item_id, item_bbox, _ in cell_items:
                        if not (item_bbox[2] < minx or item_bbox[0] > maxx or item_bbox[3] < miny or item_bbox[1] > maxy):
                            candidate_ids.add(item_id)

        results = [self._items[iid][1] for iid in candidate_ids]
        return results

    def query_point(self, x: float, y: float) -> List[Any]:
        cell_key = self._get_cell_coords(x, y)
        cell_items = self._grid.get(cell_key, [])
        results = []
        for _, bbox, item in cell_items:
            if bbox[0] <= x <= bbox[2] and bbox[1] <= y <= bbox[3]:
                results.append(item)
        return results

    def query_intersect_geometry(self, geom: BaseGeometry) -> List[Any]:
        minx, miny, maxx, maxy = geom.bounds
        candidates = self.query_bbox((minx, miny, maxx, maxy))
        matched = []
        for item in candidates:
            if hasattr(item, "polygon_geo") and item.polygon_geo is not None:
                if geom.intersects(item.polygon_geo):
                    matched.append(item)
            elif hasattr(item, "crown_geom_geo") and item.crown_geom_geo is not None:
                if geom.intersects(item.crown_geom_geo):
                    matched.append(item)
            elif isinstance(item, BaseGeometry):
                if geom.intersects(item):
                    matched.append(item)
            else:
                matched.append(item)
        return matched

    def clear(self) -> None:
        self._grid.clear()
        self._items.clear()
        self._next_id = 1

    def count(self) -> int:
        return len(self._items)
