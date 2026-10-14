import {
  TerraDraw,
  TerraDrawPointMode,
  TerraDrawLineStringMode,
  TerraDrawPolygonMode,
  TerraDrawRectangleMode,
  TerraDrawSelectMode,
} from "terra-draw";
import { TerraDrawMapLibreGLAdapter } from "terra-draw-maplibre-gl-adapter";

export type VectorEditorMode = "select" | "polygon" | "linestring" | "point" | "rectangle";

export class VectorLayerEditorAdapter {
  private readonly draw: TerraDraw;
  private currentMode: VectorEditorMode = "select";

  constructor(map: any, initialGeoJson: any) {
    this.draw = new TerraDraw({
      adapter: new TerraDrawMapLibreGLAdapter({ map }),
      modes: [
        new TerraDrawSelectMode({
          flags: {
            polygon: {
              feature: { draggable: true, coordinates: { draggable: true, midpoints: true, deletable: true } },
            },
            linestring: {
              feature: { draggable: true, coordinates: { draggable: true, midpoints: true, deletable: true } },
            },
            point: {
              feature: { draggable: true },
            },
            freehand: {
              feature: { draggable: true },
            },
          },
          keyEvents: { delete: "Delete", deselect: "Escape", rotate: null, scale: null },
          styles: {
            selectedPolygonColor: "#38bdf8",
            selectedPolygonFillOpacity: 0.35,
            selectedPolygonOutlineColor: "#0284c7",
            selectedPolygonOutlineWidth: 2.5,
            selectedLineStringColor: "#0284c7",
            selectedLineStringWidth: 3,
            selectedPointColor: "#ffffff",
            selectedPointOutlineColor: "#0284c7",
            selectedPointWidth: 8,
            selectedPointOutlineWidth: 2,
            midPointColor: "#38bdf8",
            midPointOutlineColor: "#ffffff",
            midPointWidth: 6,
            midPointOutlineWidth: 1.5,
          } as never,
        }),
        new TerraDrawPolygonMode({
          styles: {
            fillColor: "#38bdf8",
            fillOpacity: 0.25,
            outlineColor: "#0284c7",
            outlineWidth: 2,
          } as never,
        }),
        new TerraDrawLineStringMode({
          styles: {
            lineColor: "#38bdf8",
            lineWidth: 2.5,
          } as never,
        }),
        new TerraDrawPointMode({
          styles: {
            pointColor: "#0284c7",
            pointOutlineColor: "#ffffff",
            pointWidth: 6,
            pointOutlineWidth: 1.5,
          } as never,
        }),
        new TerraDrawRectangleMode({
          styles: {
            fillColor: "#38bdf8",
            fillOpacity: 0.25,
            outlineColor: "#0284c7",
            outlineWidth: 2,
          } as never,
        }),
      ],
    });

    this.draw.start();

    // 加载初始要素到 TerraDraw 中（限制前 500 个避免极端大图层卡顿）
    if (initialGeoJson) {
      const rawFeatures: any[] =
        initialGeoJson.type === "FeatureCollection"
          ? initialGeoJson.features || []
          : initialGeoJson.type === "Feature"
          ? [initialGeoJson]
          : [];

      const validFeatures = rawFeatures
        .filter((f) => f && f.geometry && ["Point", "LineString", "Polygon"].includes(f.geometry.type))
        .slice(0, 500)
        .map((f, idx) => ({
          type: "Feature" as const,
          id: f.id || `feat_${Date.now()}_${idx}`,
          geometry: f.geometry,
          properties: f.properties || {},
        }));

      if (validFeatures.length > 0) {
        try {
          this.draw.addFeatures(validFeatures as any);
        } catch (e) {
          console.warn("加载图层要素至 TerraDraw 失败:", e);
        }
      }
    }

    this.setMode("select");
  }

  setMode(mode: VectorEditorMode) {
    this.currentMode = mode;
    this.draw.setMode(mode);
  }

  getMode(): VectorEditorMode {
    return this.currentMode;
  }

  getSnapshot(): any {
    const features = this.draw.getSnapshot();
    return {
      type: "FeatureCollection",
      features: features.map((f: any) => ({
        type: "Feature",
        id: f.id,
        geometry: f.geometry,
        properties: f.properties || {},
      })),
    };
  }

  stop() {
    try {
      this.draw.stop();
    } catch (e) {
      console.warn("停止 TerraDraw 异常:", e);
    }
  }
}
