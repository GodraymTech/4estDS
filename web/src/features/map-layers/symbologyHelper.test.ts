import { describe, it, expect } from "vitest";
import {
  extractAttributeFields,
  generateCategorizedSymbology,
  buildMapLibreColorExpression,
} from "./symbologyHelper";

describe("symbologyHelper", () => {
  const mockGeoJson = {
    type: "FeatureCollection",
    features: [
      { type: "Feature", properties: { species: "红树林", height: 5.2 }, geometry: null },
      { type: "Feature", properties: { species: "秋茄", height: 3.1 }, geometry: null },
      { type: "Feature", properties: { species: "红树林", height: 4.8 }, geometry: null },
      { type: "Feature", properties: { species: "桐花树", area: 120 }, geometry: null },
    ],
  };

  it("should extract distinct attribute fields", () => {
    const fields = extractAttributeFields(mockGeoJson);
    expect(fields).toContain("species");
    expect(fields).toContain("height");
    expect(fields).toContain("area");
    expect(fields.length).toBe(3);
  });

  it("should generate categorized symbology for small unique values", () => {
    const sym = generateCategorizedSymbology(mockGeoJson, "species");
    expect(sym.mode).toBe("categorized");
    expect(sym.field).toBe("species");
    expect(sym.categories).toBeDefined();
    // 3 种树种：红树林 (2), 秋茄 (1), 桐花树 (1)
    expect(sym.categories?.length).toBe(3);
    const top = sym.categories![0];
    expect(top.value).toBe("红树林");
    expect(top.count).toBe(2);
  });

  it("should collapse excess categories into other when > 12 unique values", () => {
    const bigGeoJson = {
      type: "FeatureCollection",
      features: Array.from({ length: 20 }, (_, i) => ({
        type: "Feature",
        properties: { code: `item_${i}` },
        geometry: null,
      })),
    };

    const sym = generateCategorizedSymbology(bigGeoJson, "code");
    // 前 10 种 + 1 个 "__other__" = 11 规则
    expect(sym.categories?.length).toBe(11);
    const lastCat = sym.categories![10];
    expect(lastCat.value).toBe("__other__");
    expect(lastCat.count).toBe(10);
  });

  it("should build MapLibre match expression", () => {
    const sym = generateCategorizedSymbology(mockGeoJson, "species", "#38bdf8");
    const expr = buildMapLibreColorExpression(sym);
    expect(Array.isArray(expr)).toBe(true);
    expect(expr[0]).toBe("match");
    expect(expr[1]).toEqual(["to-string", ["get", "species"]]);
    expect(expr).toContain("红树林");
  });
});
