import {
  TerraDraw,
  TerraDrawPointMode,
  TerraDrawLineStringMode,
  TerraDrawPolygonMode,
  TerraDrawRectangleMode,
  TerraDrawSelectMode,
  type GeoJSONStoreFeatures,
} from "terra-draw";
import { TerraDrawMapLibreGLAdapter } from "terra-draw-maplibre-gl-adapter";

export type VectorEditorMode = "select" | "polygon" | "linestring" | "point" | "rectangle";

export interface VectorLayerEditorCallbacks {
  onFeatureCreated?: (feature: any) => void;
  onFeatureUpdated?: (feature: any) => void;
  onFeatureDeleted?: (id: string | number) => void;
  onSelectionChange?: (activeFeatureId: string | number | null, feature?: any) => void;
  onFeatureDoubleClicked?: (feature: any) => void;
}

export class VectorLayerEditorAdapter {
  private readonly draw: TerraDraw;
  private currentMode: VectorEditorMode = "select";
  public activeFeatureId: string | number | null = null;
  public loadedFeature: any = null;
  private isInternalClearing = false;
  private isDrawingFinishing = false;
  private callbacks: VectorLayerEditorCallbacks;
  private map: any;
  private unbindDblClick?: () => void;

  constructor(map: any, callbacks: VectorLayerEditorCallbacks = {}) {
    this.map = map;
    this.callbacks = callbacks;

    const nativeMap = this.map?.getNativeMap ? this.map.getNativeMap() : this.map;
    if (nativeMap?.doubleClickZoom) {
      nativeMap.doubleClickZoom.disable();
    }

    // 自定义宽松的 ID 生成策略，兼容各类 GeoJSON 与外部数据
    const idStrategy = {
      isValidId: (id: any) =>
        (typeof id === "string" && id.length > 0) || typeof id === "number",
      getId: () => `fid_${Date.now()}_${Math.random().toString(36).slice(2, 9)}`,
    };

    this.draw = new TerraDraw({
      adapter: new TerraDrawMapLibreGLAdapter({ map }),
      idStrategy,
      modes: [
        new TerraDrawSelectMode({
          flags: {
            polygon: {
              feature: {
                draggable: true,
                coordinates: { draggable: true, midpoints: true, deletable: true },
              },
            },
            rectangle: {
              feature: {
                draggable: true,
                coordinates: {
                  midpoints: false,
                  draggable: true,
                  resizable: "opposite",
                  deletable: true,
                },
              },
            },
            linestring: {
              feature: {
                draggable: true,
                coordinates: { draggable: true, midpoints: true, deletable: true },
              },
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
            selectedPolygonFillOpacity: 0.18,
            selectedPolygonOutlineColor: "#0284c7",
            selectedPolygonOutlineWidth: 2.5,
            selectedLineStringColor: "#0284c7",
            selectedLineStringWidth: 2.5,
            // 真实角顶点：白色内圆 + 科技蓝细描边，小巧精致且易抓取
            selectionPointColor: "#ffffff",
            selectionPointOutlineColor: "#0284c7",
            selectionPointWidth: 6.0,
            selectionPointOutlineWidth: 2.0,
            // 线段中点手柄：醒目琥珀色圆点
            midPointColor: "#f59e0b",
            midPointOutlineColor: "#ffffff",
            midPointWidth: 4.8,
            midPointOutlineWidth: 1.5,
            // 单独点要素选中样式
            selectedPointColor: "#38bdf8",
            selectedPointOutlineColor: "#ffffff",
            selectedPointWidth: 7.0,
            selectedPointOutlineWidth: 2.0,
          } as never,
        }),
        new TerraDrawPolygonMode({
          styles: {
            fillColor: "#38bdf8",
            fillOpacity: 0.16,
            outlineColor: "#0284c7",
            outlineWidth: 2,
          } as never,
        }),
        new TerraDrawLineStringMode({
          styles: {
            lineColor: "#0284c7",
            lineWidth: 2,
          } as never,
        }),
        new TerraDrawPointMode({
          styles: {
            pointColor: "#0284c7",
            pointOutlineColor: "#ffffff",
            pointWidth: 6.0,
            pointOutlineWidth: 1.5,
          } as never,
        }),
        new TerraDrawRectangleMode({
          styles: {
            fillColor: "#38bdf8",
            fillOpacity: 0.16,
            outlineColor: "#0284c7",
            outlineWidth: 2,
          } as never,
        }),
      ],
    });

    this.draw.start();

    // 绑定绘制完成事件
    this.draw.on("finish", (id) => {
      this.isDrawingFinishing = true;
      const snap = this.draw.getSnapshot();
      const created = snap.find((f: any) => f.id === id);
      if (created) {
        const cleanProps = { ...(created.properties || {}) };
        delete cleanProps.mode;
        delete cleanProps.selected;
        if (this.currentMode === "rectangle") {
          cleanProps._shapeType = "rectangle";
        }
        const normalized = {
          type: "Feature",
          id: created.id,
          geometry: created.geometry,
          properties: cleanProps,
        };
        this.callbacks.onFeatureCreated?.(normalized);
        // 自动切回 select 模式并清空绘制临时要素，交由底图图层统一渲染
        setTimeout(() => {
          this.clear();
          this.setMode("select");
          this.isDrawingFinishing = false;
        }, 50);
      } else {
        this.isDrawingFinishing = false;
      }
    });

    // 绑定要素变化事件（调点、拖拽完成）
    this.draw.on("change", (ids, type) => {
      if (type === "update" && ids.length > 0) {
        const snap = this.draw.getSnapshot();
        const updated = snap.find(
          (f: any) => ids.includes(f.id) || String(f.id) === String(this.activeFeatureId)
        );
        if (updated) {
          const cleanProps = { ...(updated.properties || {}) };
          const isRect =
            this.loadedFeature?.properties?._shapeType === "rectangle" ||
            updated.properties?._shapeType === "rectangle" ||
            isStandardRectangle(updated.geometry);
          delete cleanProps.mode;
          delete cleanProps.selected;
          if (isRect) {
            cleanProps._shapeType = "rectangle";
          }
          const updatedFeature = {
            type: "Feature",
            id: this.activeFeatureId ?? updated.id,
            geometry: updated.geometry,
            properties: cleanProps,
          };
          this.loadedFeature = updatedFeature;
          this.callbacks.onFeatureUpdated?.(updatedFeature);
        }
      } else if (type === "delete" && ids.length > 0) {
        // 关键防护：绘制完成时的内部中间引导点清理绝不能触发 onFeatureDeleted
        if (this.isInternalClearing || this.isDrawingFinishing) {
          return;
        }
        // 仅当处于 select 模式且删除的 ID 与当前正在编辑的要素一致时才触发删除
        if (
          this.currentMode === "select" &&
          this.activeFeatureId != null &&
          (ids.includes(this.activeFeatureId) ||
            ids.some((id) => String(id) === String(this.activeFeatureId)))
        ) {
          const idToDelete = this.activeFeatureId;
          this.activeFeatureId = null;
          this.loadedFeature = null;
          this.callbacks.onSelectionChange?.(null);
          this.callbacks.onFeatureDeleted?.(idToDelete);
        }
      }
    });

    // 监听原生双击事件（双击要素呼出属性编辑）
    if (nativeMap && typeof nativeMap.on === "function") {
      const handleDblClick = (e: any) => {
        if (this.currentMode === "select" && this.loadedFeature) {
          e?.preventDefault?.();
          this.callbacks.onFeatureDoubleClicked?.(this.loadedFeature);
        }
      };
      nativeMap.on("dblclick", handleDblClick);
      this.unbindDblClick = () => {
        try {
          nativeMap.off("dblclick", handleDblClick);
        } catch {
          // 容错
        }
      };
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

  /**
   * 将选中的单个要素加载到编辑交互器中，并激活顶点编辑手柄
   */
  loadFeatureForEditing(feature: any): boolean {
    if (!feature || !feature.geometry) return false;

    const featId = feature.properties?._fid ?? feature.id ?? `fid_${Date.now()}`;
    // 如果当前要素已在编辑状态，无需重复重置
    if (this.activeFeatureId != null && String(this.activeFeatureId) === String(featId)) {
      return true;
    }

    this.clear();

    let geom = feature.geometry;
    let geomType = geom.type;

    // 兼容处理 MultiPolygon / MultiLineString（解包以适配调点手柄）
    if (geomType === "MultiPolygon" && Array.isArray(geom.coordinates) && geom.coordinates.length > 0) {
      geom = {
        type: "Polygon",
        coordinates: geom.coordinates[0],
      };
      geomType = "Polygon";
    } else if (geomType === "MultiLineString" && Array.isArray(geom.coordinates) && geom.coordinates.length > 0) {
      geom = {
        type: "LineString",
        coordinates: geom.coordinates[0],
      };
      geomType = "LineString";
    }

    // 多边形闭合环修复 (Polygon 坐标首尾必须完全重合)
    if (geomType === "Polygon" && Array.isArray(geom.coordinates)) {
      const fixedRings = geom.coordinates.map((ring: any[]) => {
        if (!Array.isArray(ring) || ring.length < 3) return ring;
        const first = ring[0];
        const last = ring[ring.length - 1];
        if (first[0] !== last[0] || first[1] !== last[1]) {
          return [...ring, [first[0], first[1]]];
        }
        return ring;
      });
      geom = { type: "Polygon", coordinates: fixedRings };
    }

    const isRectangle =
      feature.properties?._shapeType === "rectangle" ||
      (geomType === "Polygon" && isStandardRectangle(geom));

    let mode = "polygon";
    if (geomType === "Point" || geomType === "MultiPoint") mode = "point";
    else if (geomType === "LineString") mode = "linestring";
    else if (isRectangle) mode = "rectangle";
    else if (geomType === "Polygon") mode = "polygon";

    this.activeFeatureId = featId;
    this.loadedFeature = {
      ...feature,
      id: featId,
      geometry: geom,
      properties: {
        ...(feature.properties || {}),
        ...(isRectangle ? { _shapeType: "rectangle" } : {}),
      },
    };

    const featToLoad: GeoJSONStoreFeatures = {
      type: "Feature",
      id: featId,
      geometry: geom,
      properties: {
        ...(feature.properties || {}),
        ...(isRectangle ? { _shapeType: "rectangle" } : {}),
        mode,
      },
    } as any;

    try {
      this.draw.setMode("select");
      const res = this.draw.addFeatures([featToLoad]);
      if (res && res.length > 0 && !res[0].valid) {
        console.warn("加载要素至调点器校验失败:", res);
        return false;
      }
      this.draw.selectFeature(featId);
      this.callbacks.onSelectionChange?.(featId, this.loadedFeature);
      return true;
    } catch (e) {
      console.warn("加载要素至调点器异常:", e);
      return false;
    }
  }

  undo(): boolean {
    try {
      return this.draw.undo();
    } catch {
      return false;
    }
  }

  redo(): boolean {
    try {
      return this.draw.redo();
    } catch {
      return false;
    }
  }

  deleteActiveFeature() {
    if (this.activeFeatureId == null) return;
    const idToDelete = this.activeFeatureId;
    this.clear();
    this.callbacks.onFeatureDeleted?.(idToDelete);
  }

  clear() {
    this.activeFeatureId = null;
    this.loadedFeature = null;
    this.callbacks.onSelectionChange?.(null);
    this.isInternalClearing = true;
    try {
      this.draw.clear();
    } catch {
      // 容错
    } finally {
      this.isInternalClearing = false;
    }
  }

  getSnapshot(): any {
    return {
      type: "FeatureCollection",
      features: this.draw.getSnapshot(),
    };
  }

  stop() {
    try {
      const nativeMap = this.map?.getNativeMap ? this.map.getNativeMap() : this.map;
      if (nativeMap?.doubleClickZoom) {
        nativeMap.doubleClickZoom.enable();
      }
      this.unbindDblClick?.();
      this.clear();
      this.draw.stop();
    } catch (e) {
      console.warn("停止 TerraDraw 异常:", e);
    }
  }
}

/**
 * 判断几何图形是否为正交/标准矩形（4个顶点，闭合5个坐标点，对边垂直且相邻边夹角为直角）
 */
export function isStandardRectangle(geom: any): boolean {
  if (!geom || geom.type !== "Polygon" || !Array.isArray(geom.coordinates)) return false;
  const ring = geom.coordinates[0];
  if (!Array.isArray(ring) || ring.length !== 5) return false;
  const [p0, p1, p2, p3, p4] = ring;
  if (!p0 || !p1 || !p2 || !p3 || !p4) return false;
  if (p0[0] !== p4[0] || p0[1] !== p4[1]) return false;

  const v0 = [p1[0] - p0[0], p1[1] - p0[1]];
  const v1 = [p2[0] - p1[0], p2[1] - p1[1]];
  const v2 = [p3[0] - p2[0], p3[1] - p2[1]];
  const v3 = [p0[0] - p3[0], p0[1] - p3[1]];

  const dot01 = v0[0] * v1[0] + v0[1] * v1[1];
  const dot12 = v1[0] * v2[0] + v1[1] * v2[1];
  const dot23 = v2[0] * v3[0] + v2[1] * v3[1];
  const dot30 = v3[0] * v0[0] + v3[1] * v0[1];

  const eps = 1e-4;
  return Math.abs(dot01) < eps && Math.abs(dot12) < eps && Math.abs(dot23) < eps && Math.abs(dot30) < eps;
}

