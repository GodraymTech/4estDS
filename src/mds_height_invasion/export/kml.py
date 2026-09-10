from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import List, Optional, Tuple
from shapely.geometry import Polygon, MultiPolygon

from ..contracts import InvasionPatch, TreeObservation
from ..log import get_logger

log = get_logger("export_kml")


class KMLExporter:

    @staticmethod
    def _create_kml_root(doc_name: str) -> Tuple[ET.Element, ET.Element]:
        kml = ET.Element("kml", xmlns="http://www.opengis.net/kml/2.2")
        doc = ET.SubElement(kml, "Document")
        name_tag = ET.SubElement(doc, "name")
        name_tag.text = doc_name
        return kml, doc

    @classmethod
    def export_trees_kml(
        cls,
        observations: List[TreeObservation],
        output_path: str | Path,
        layer_name: str = "Mangrove_Trees",
    ) -> Path:
        out_f = Path(output_path).with_suffix(".kml")
        out_f.parent.mkdir(parents=True, exist_ok=True)

        kml, doc = cls._create_kml_root(layer_name)

        folder = ET.SubElement(doc, "Folder")
        folder_name = ET.SubElement(folder, "name")
        folder_name.text = f"{layer_name} ({len(observations)} trees)"

        for obs in observations:
            if obs.center_geo is None:
                continue

            pm = ET.SubElement(folder, "Placemark")
            pm_name = ET.SubElement(pm, "name")
            pm_name.text = obs.tree_id

            desc = ET.SubElement(pm, "description")
            h_str = f"{obs.height_metrics.h_max:.2f}m" if obs.height_metrics else "N/A"
            w_str = f"{obs.crown_width_m:.2f}m" if obs.crown_width_m else "N/A"
            area_str = f"{obs.crown_area_m2:.2f}m²" if obs.crown_area_m2 else "N/A"

            desc_text = (
                f"ID: {obs.tree_id}\n"
                f"Species: {obs.class_name}\n"
                f"Confidence: {obs.confidence:.2f}\n"
                f"Height: {h_str}\n"
                f"Crown Width: {w_str}\n"
                f"Crown Area: {area_str}\n"
            )
            desc.text = desc_text

            point = ET.SubElement(pm, "Point")
            coords = ET.SubElement(point, "coordinates")
            coords.text = f"{obs.center_geo[0]},{obs.center_geo[1]},0"

        tree = ET.ElementTree(kml)
        ET.indent(tree, space="  ")
        tree.write(out_f, encoding="utf-8", xml_declaration=True)

        log.info("单木 KML 图层导出成功: '{}' ({} 株)", out_f, len(observations))
        return out_f

    @classmethod
    def export_invasion_kml(
        cls,
        patches: List[InvasionPatch],
        output_path: str | Path,
        layer_name: str = "Spartina_Invasion_Patches",
    ) -> Path:
        out_f = Path(output_path).with_suffix(".kml")
        out_f.parent.mkdir(parents=True, exist_ok=True)

        kml, doc = cls._create_kml_root(layer_name)

        folder = ET.SubElement(doc, "Folder")
        folder_name = ET.SubElement(folder, "name")
        folder_name.text = f"{layer_name} ({len(patches)} patches)"

        for p in patches:
            pm = ET.SubElement(folder, "Placemark")
            pm_name = ET.SubElement(pm, "name")
            pm_name.text = p.patch_id

            desc = ET.SubElement(pm, "description")
            desc.text = (
                f"Patch ID: {p.patch_id}\n"
                f"Species: {p.species}\n"
                f"Confidence: {p.confidence:.2f}\n"
                f"Area: {p.area_m2:.1f} m² ({p.area_hm2:.4f} hm²)\n"
                f"Perimeter: {p.perimeter_m:.1f} m\n"
            )

            poly_geom = p.polygon_geo
            if poly_geom is None:
                continue

            polys = [poly_geom] if isinstance(poly_geom, Polygon) else list(poly_geom.geoms)

            for poly in polys:
                poly_tag = ET.SubElement(pm, "Polygon")
                outer_boundary = ET.SubElement(poly_tag, "outerBoundaryIs")
                linear_ring = ET.SubElement(outer_boundary, "LinearRing")
                coords = ET.SubElement(linear_ring, "coordinates")

                coord_strings = [f"{x},{y},0" for x, y in poly.exterior.coords]
                coords.text = " ".join(coord_strings)

        tree = ET.ElementTree(kml)
        ET.indent(tree, space="  ")
        tree.write(out_f, encoding="utf-8", xml_declaration=True)

        log.info("入侵种 KML 图层导出成功: '{}' ({} 个斑块)", out_f, len(patches))
        return out_f
