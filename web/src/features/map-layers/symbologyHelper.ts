import type { LayerSymbology, CategorizedRule } from "../../shared/api/types";

export const GIS_PALETTE = [
  { hex: "#00f5d4", name: "荧光青" },
  { hex: "#fee440", name: "明亮黄" },
  { hex: "#ff006e", name: "洋红色" },
  { hex: "#8338ec", name: "电光紫" },
  { hex: "#3a86ff", name: "皇家蓝" },
  { hex: "#fb5607", name: "耀眼橙" },
  { hex: "#70e000", name: "荧光绿" },
  { hex: "#f15bb5", name: "樱花粉" },
  { hex: "#00bbf9", name: "天空蓝" },
  { hex: "#ffbe0b", name: "琥珀金" },
  { hex: "#a855f7", name: "紫晶色" },
  { hex: "#10b981", name: "翡翠绿" },
];

const DEFAULT_OTHER_COLOR = "#94a3b8"; // 剩余归入“其他”的灰色

/**
 * 提取 GeoJSON 所有 features 中出现的属性字段名
 */
export function extractAttributeFields(geojson: any): string[] {
  if (!geojson) return [];
  const features = Array.isArray(geojson.features)
    ? geojson.features
    : geojson.type === "Feature"
    ? [geojson]
    : [];

  const fieldSet = new Set<string>();
  for (const f of features) {
    if (f.properties && typeof f.properties === "object") {
      Object.keys(f.properties).forEach((k) => fieldSet.add(k));
    }
  }
  return Array.from(fieldSet);
}

/**
 * 基于字段自动提取枚举值、统计频次并分配高辨识度颜色
 */
export function generateCategorizedSymbology(
  geojson: any,
  field: string,
  fallbackColor = "#38bdf8"
): LayerSymbology {
  const features = Array.isArray(geojson?.features)
    ? geojson.features
    : geojson?.type === "Feature"
    ? [geojson]
    : [];

  const counts = new Map<string, number>();
  for (const f of features) {
    const rawVal = f.properties?.[field];
    const valStr = rawVal == null || rawVal === "" ? "(空值)" : String(rawVal);
    counts.set(valStr, (counts.get(valStr) || 0) + 1);
  }

  // 按频次从大到小排序
  const sorted = Array.from(counts.entries()).sort((a, b) => b[1] - a[1]);

  const categories: CategorizedRule[] = [];
  const maxExplicit = 12;

  if (sorted.length <= maxExplicit) {
    sorted.forEach(([val, count], idx) => {
      categories.push({
        value: val,
        color: GIS_PALETTE[idx % GIS_PALETTE.length].hex,
        count,
        label: val,
      });
    });
  } else {
    // 超过12种，前10种分配专属色，剩余归为“其他”
    const top10 = sorted.slice(0, 10);
    top10.forEach(([val, count], idx) => {
      categories.push({
        value: val,
        color: GIS_PALETTE[idx].hex,
        count,
        label: val,
      });
    });

    const remaining = sorted.slice(10);
    const otherTotal = remaining.reduce((sum, item) => sum + item[1], 0);
    categories.push({
      value: "__other__",
      color: DEFAULT_OTHER_COLOR,
      count: otherTotal,
      label: `其他 (${remaining.length} 种值)`,
    });
  }

  return {
    mode: "categorized",
    field,
    categories,
    defaultColor: fallbackColor,
    opacity: 0.35,
    lineWidth: 2,
  };
}

/**
 * 生成 MapLibre 数据驱动着色 match 表达式
 */
export function buildMapLibreColorExpression(
  symbology?: LayerSymbology,
  fallbackColor = "#38bdf8"
): any {
  if (
    !symbology ||
    symbology.mode !== "categorized" ||
    !symbology.field ||
    !symbology.categories?.length
  ) {
    return symbology?.defaultColor || fallbackColor;
  }

  const { field, categories, defaultColor = fallbackColor } = symbology;
  const matchExpr: any[] = ["match", ["to-string", ["get", field]]];

  let otherColor = DEFAULT_OTHER_COLOR;

  for (const cat of categories) {
    if (cat.value === "__other__") {
      otherColor = cat.color;
    } else {
      matchExpr.push(cat.value, cat.color);
    }
  }

  // 默认 fallback 颜色（当不在 match 列表中时）
  matchExpr.push(otherColor || defaultColor);
  return matchExpr;
}
