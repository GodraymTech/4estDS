import type { TempMapLayer } from "../../shared/api/types";
import { endpoints } from "../../shared/api/endpoints";

/**
 * 纯前端离线瞬间导出 GeoJSON 文件
 */
export function exportGeoJsonFile(layer: TempMapLayer) {
  const content = JSON.stringify(layer.geojson, null, 2);
  const blob = new Blob([content], { type: "application/geo+json;charset=utf-8" });
  const filename = `${layer.name.replace(/\.[^/.]+$/, "")}.geojson`;
  downloadBlob(blob, filename);
}

/**
 * 服务端 GeoPandas 导出 ESRI Shapefile 并以 zip 下载
 */
export async function exportShapefileZipFile(layer: TempMapLayer) {
  const blob = await endpoints.exportShapefileZip(layer.name, layer.geojson);
  const cleanName = layer.name.replace(/\.[^/.]+$/, "");
  downloadBlob(blob, `${cleanName}.zip`);
}

/**
 * 通用 Blob 下载辅助
 */
export function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}
