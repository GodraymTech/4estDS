import { describe, it, expect, beforeEach } from "vitest";
import { useTempLayersStore } from "./tempLayersStore";
import type { TempMapLayer } from "../../shared/api/types";

describe("useTempLayersStore", () => {
  beforeEach(() => {
    useTempLayersStore.getState().clearAllLayers();
    useTempLayersStore.getState().setPanelOpen(false);
  });

  const mockLayer: TempMapLayer = {
    id: "layer_test_1",
    name: "测试红树林图层.shp",
    visible: true,
    color: "#00f5d4",
    featureCount: 10,
    geometryTypes: ["Polygon"],
    geojson: { type: "FeatureCollection", features: [] },
  };

  it("should add and retain layers across state access", () => {
    useTempLayersStore.getState().addLayer(mockLayer);
    expect(useTempLayersStore.getState().layers).toHaveLength(1);
    expect(useTempLayersStore.getState().layers[0].name).toBe("测试红树林图层.shp");
  });

  it("should toggle panel open state without clearing layers", () => {
    useTempLayersStore.getState().addLayer(mockLayer);
    useTempLayersStore.getState().togglePanel();
    expect(useTempLayersStore.getState().panelOpen).toBe(true);
    expect(useTempLayersStore.getState().layers).toHaveLength(1);

    useTempLayersStore.getState().togglePanel();
    expect(useTempLayersStore.getState().panelOpen).toBe(false);
    // 关闭面板后，图层数据完好无损
    expect(useTempLayersStore.getState().layers).toHaveLength(1);
  });

  it("should toggle visibility and change color", () => {
    useTempLayersStore.getState().addLayer(mockLayer);

    useTempLayersStore.getState().toggleLayerVisibility("layer_test_1", false);
    expect(useTempLayersStore.getState().layers[0].visible).toBe(false);

    useTempLayersStore.getState().changeLayerColor("layer_test_1", "#ff006e");
    expect(useTempLayersStore.getState().layers[0].color).toBe("#ff006e");
  });

  it("should remove single layer or clear all", () => {
    useTempLayersStore.getState().addLayer(mockLayer);
    expect(useTempLayersStore.getState().layers).toHaveLength(1);

    useTempLayersStore.getState().removeLayer("layer_test_1");
    expect(useTempLayersStore.getState().layers).toHaveLength(0);

    useTempLayersStore.getState().addLayer(mockLayer);
    useTempLayersStore.getState().clearAllLayers();
    expect(useTempLayersStore.getState().layers).toHaveLength(0);
  });
});
