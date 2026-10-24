import { create } from "zustand";
import type { TempMapLayer, LayerSymbology } from "../../shared/api/types";

export interface SelectedTempFeature {
  layerId?: string;
  layerName: string;
  color: string;
  featureIndex?: number;
  featureId?: string | number;
  geometry?: any;
  properties: Record<string, any>;
  lngLat?: [number, number];
  x?: number;
  y?: number;
}

interface TempLayersState {
  layers: TempMapLayer[];
  panelOpen: boolean;
  selectedFeature: SelectedTempFeature | null;
  activeTableLayerId: string | null;
  editingLayerId: string | null;
  highlightedFeatureKey: string | null;

  setPanelOpen: (open: boolean) => void;
  togglePanel: () => void;
  addLayer: (layer: TempMapLayer) => void;
  toggleLayerVisibility: (id: string, visible: boolean) => void;
  changeLayerColor: (id: string, color: string) => void;
  updateLayerSymbology: (id: string, symbology: LayerSymbology) => void;
  updateLayerGeojson: (id: string, geojson: any) => void;
  updateFeatureProperties: (
    layerId: string,
    featureIndexOrId: number | string,
    newProperties: Record<string, any>
  ) => void;
  renameLayer: (id: string, newName: string) => void;
  reorderLayers: (fromIndex: number, toIndex: number) => void;
  updateFeatureGeometry: (
    layerId: string,
    featureIndexOrId: number | string,
    newGeometry: any
  ) => void;
  addFeatureToLayer: (layerId: string, feature: any) => void;
  deleteFeatureFromLayer: (
    layerId: string,
    featureIndexOrId: number | string
  ) => void;
  removeLayer: (id: string) => void;
  clearAllLayers: () => void;
  setSelectedFeature: (data: SelectedTempFeature | null) => void;
  setActiveTableLayerId: (id: string | null) => void;
  setEditingLayerId: (id: string | null) => void;
  setHighlightedFeatureKey: (key: string | null) => void;
}

export function extractGeometryTypes(geojson: any): string[] {
  if (!geojson) return [];
  const list = Array.isArray(geojson.features)
    ? geojson.features
    : geojson.type === "Feature"
    ? [geojson]
    : [];
  const types = new Set<string>();
  for (const f of list) {
    if (f?.geometry?.type) {
      types.add(f.geometry.type);
    }
  }
  return Array.from(types).sort();
}

function normalizeGeoJsonFeatures(geojson: any): any {
  if (!geojson) return geojson;
  if (Array.isArray(geojson.features)) {
    const nextFeatures = geojson.features.map((f: any, idx: number) => {
      if (!f) return f;
      const props = f.properties || {};
      return {
        ...f,
        id: idx,
        properties: {
          ...props,
          _fid: idx,
        },
      };
    });
    return { ...geojson, features: nextFeatures };
  } else if (geojson.type === "Feature") {
    const props = geojson.properties || {};
    return {
      ...geojson,
      id: 0,
      properties: { ...props, _fid: 0 },
    };
  }
  return geojson;
}

function normalizeLayerFeatures(layer: TempMapLayer): TempMapLayer {
  if (!layer || !layer.geojson) return layer;
  const normalizedGeo = normalizeGeoJsonFeatures(layer.geojson);
  const featCount =
    normalizedGeo?.features?.length ?? (normalizedGeo?.type === "Feature" ? 1 : 0);
  const computedTypes = extractGeometryTypes(normalizedGeo);
  return {
    ...layer,
    featureCount: featCount,
    geometryTypes: computedTypes.length > 0 ? computedTypes : layer.geometryTypes,
    geojson: normalizedGeo,
  };
}

export const useTempLayersStore = create<TempLayersState>((set) => ({
  layers: [],
  panelOpen: false,
  selectedFeature: null,
  activeTableLayerId: null,
  editingLayerId: null,
  highlightedFeatureKey: null,

  setPanelOpen: (open) => set({ panelOpen: open }),
  togglePanel: () => set((state) => ({ panelOpen: !state.panelOpen })),

  addLayer: (layer) =>
    set((state) => {
      const normalized = normalizeLayerFeatures(layer);
      const exists = state.layers.some((l) => l.id === normalized.id);
      if (exists) {
        return {
          layers: state.layers.map((l) => (l.id === normalized.id ? normalized : l)),
        };
      }
      return { layers: [...state.layers, normalized] };
    }),

  renameLayer: (id, newName) =>
    set((state) => ({
      layers: state.layers.map((l) => (l.id === id ? { ...l, name: newName } : l)),
      selectedFeature:
        state.selectedFeature?.layerId === id
          ? { ...state.selectedFeature, layerName: newName }
          : state.selectedFeature,
    })),

  reorderLayers: (fromIndex, toIndex) =>
    set((state) => {
      const next = [...state.layers];
      const [moved] = next.splice(fromIndex, 1);
      if (!moved) return state;
      next.splice(toIndex, 0, moved);
      return { layers: next };
    }),

  toggleLayerVisibility: (id, visible) =>
    set((state) => ({
      layers: state.layers.map((l) => (l.id === id ? { ...l, visible } : l)),
    })),

  changeLayerColor: (id, color) =>
    set((state) => ({
      layers: state.layers.map((l) => {
        if (l.id !== id) return l;
        const currentSymbology = l.symbology;
        return {
          ...l,
          color,
          symbology: currentSymbology
            ? { ...currentSymbology, defaultColor: color }
            : undefined,
        };
      }),
    })),

  updateLayerSymbology: (id, symbology) =>
    set((state) => ({
      layers: state.layers.map((l) =>
        l.id === id
          ? {
              ...l,
              symbology,
              color: symbology.defaultColor || l.color,
            }
          : l
      ),
    })),

  updateLayerGeojson: (id, geojson) =>
    set((state) => {
      const normalizedGeo = normalizeGeoJsonFeatures(geojson);
      const featCount =
        normalizedGeo?.features?.length ??
        (normalizedGeo?.type === "Feature" ? 1 : 0);
      return {
        layers: state.layers.map((l) =>
          l.id === id
            ? {
                ...l,
                geojson: normalizedGeo,
                featureCount: featCount,
              }
            : l
        ),
      };
    }),

  updateFeatureProperties: (layerId, featureIndexOrId, newProperties) =>
    set((state) => {
      const targetLayer = state.layers.find((l) => l.id === layerId);
      if (!targetLayer || !targetLayer.geojson) return state;

      const raw = targetLayer.geojson;
      let nextFeatures: any[] | null = null;
      let nextSingleFeature: any = null;

      if (Array.isArray(raw.features)) {
        nextFeatures = [...raw.features];
        let targetIdx = -1;
        if (typeof featureIndexOrId === "number" && nextFeatures[featureIndexOrId]) {
          targetIdx = featureIndexOrId;
        } else {
          targetIdx = nextFeatures.findIndex(
            (f, idx) => f.id === featureIndexOrId || idx === Number(featureIndexOrId)
          );
        }
        if (targetIdx !== -1) {
          nextFeatures[targetIdx] = {
            ...nextFeatures[targetIdx],
            properties: { ...newProperties },
          };
        } else {
          return state;
        }
      } else if (raw.type === "Feature") {
        nextSingleFeature = {
          ...raw,
          properties: { ...newProperties },
        };
      } else {
        return state;
      }

      const nextGeo = nextFeatures
        ? { ...raw, features: nextFeatures }
        : nextSingleFeature;

      const nextSelected =
        state.selectedFeature && state.selectedFeature.layerId === layerId
          ? { ...state.selectedFeature, properties: { ...newProperties } }
          : state.selectedFeature;

      return {
        layers: state.layers.map((l) =>
          l.id === layerId ? { ...l, geojson: nextGeo } : l
        ),
        selectedFeature: nextSelected,
      };
    }),

  updateFeatureGeometry: (layerId, featureIndexOrId, newGeometry) =>
    set((state) => {
      const targetLayer = state.layers.find((l) => l.id === layerId);
      if (!targetLayer || !targetLayer.geojson) return state;

      const raw = targetLayer.geojson;
      let nextFeatures: any[] | null = null;
      let nextSingleFeature: any = null;

      if (Array.isArray(raw.features)) {
        nextFeatures = [...raw.features];
        let targetIdx = -1;
        if (typeof featureIndexOrId === "number" && nextFeatures[featureIndexOrId]) {
          targetIdx = featureIndexOrId;
        } else {
          targetIdx = nextFeatures.findIndex(
            (f, idx) => f.id === featureIndexOrId || idx === Number(featureIndexOrId)
          );
        }
        if (targetIdx !== -1) {
          nextFeatures[targetIdx] = {
            ...nextFeatures[targetIdx],
            geometry: newGeometry,
          };
        } else {
          return state;
        }
      } else if (raw.type === "Feature") {
        nextSingleFeature = { ...raw, geometry: newGeometry };
      } else {
        return state;
      }

      const nextGeo = nextFeatures
        ? { ...raw, features: nextFeatures }
        : nextSingleFeature;

      const nextSelected =
        state.selectedFeature && state.selectedFeature.layerId === layerId
          ? { ...state.selectedFeature, geometry: newGeometry }
          : state.selectedFeature;

      return {
        layers: state.layers.map((l) =>
          l.id === layerId ? { ...l, geojson: nextGeo } : l
        ),
        selectedFeature: nextSelected,
      };
    }),

  addFeatureToLayer: (layerId, feature) =>
    set((state) => {
      const targetLayer = state.layers.find((l) => l.id === layerId);
      if (!targetLayer) return state;

      const raw = targetLayer.geojson || { type: "FeatureCollection", features: [] };
      const currentList = Array.isArray(raw.features)
        ? raw.features
        : raw.type === "Feature"
        ? [raw]
        : [];

      const rawNext = [...currentList, feature];
      const reindexedFeatures = rawNext.map((f: any, idx: number) => ({
        ...f,
        id: idx,
        properties: {
          ...(f.properties || {}),
          _fid: idx,
        },
      }));
      const nextGeo = { ...raw, type: "FeatureCollection", features: reindexedFeatures };
      const computedTypes = extractGeometryTypes(nextGeo);

      return {
        layers: state.layers.map((l) =>
          l.id === layerId
            ? {
                ...l,
                geojson: nextGeo,
                featureCount: reindexedFeatures.length,
                geometryTypes: computedTypes.length > 0 ? computedTypes : l.geometryTypes,
              }
            : l
        ),
      };
    }),

  deleteFeatureFromLayer: (layerId, featureIndexOrId) =>
    set((state) => {
      const targetLayer = state.layers.find((l) => l.id === layerId);
      if (!targetLayer || !targetLayer.geojson) return state;

      const raw = targetLayer.geojson;
      const currentList = Array.isArray(raw.features)
        ? raw.features
        : raw.type === "Feature"
        ? [raw]
        : [];

      let targetIdx = -1;
      if (typeof featureIndexOrId === "number" && currentList[featureIndexOrId]) {
        targetIdx = featureIndexOrId;
      } else {
        targetIdx = currentList.findIndex(
          (f: any, idx: number) => f.id === featureIndexOrId || idx === Number(featureIndexOrId) || f.properties?._fid === featureIndexOrId
        );
      }

      if (targetIdx === -1) return state;

      const filtered = currentList.filter((_: any, idx: number) => idx !== targetIdx);
      const reindexedFeatures = filtered.map((f: any, idx: number) => ({
        ...f,
        id: idx,
        properties: {
          ...(f.properties || {}),
          _fid: idx,
        },
      }));
      const nextGeo = { ...raw, type: "FeatureCollection", features: reindexedFeatures };
      const computedTypes = extractGeometryTypes(nextGeo);

      const isCurrentSelected =
        state.selectedFeature?.layerId === layerId &&
        (state.selectedFeature.featureIndex === targetIdx ||
          state.selectedFeature.featureId === featureIndexOrId);

      return {
        layers: state.layers.map((l) =>
          l.id === layerId
            ? {
                ...l,
                geojson: nextGeo,
                featureCount: reindexedFeatures.length,
                geometryTypes: computedTypes.length > 0 ? computedTypes : l.geometryTypes,
              }
            : l
        ),
        selectedFeature: isCurrentSelected ? null : state.selectedFeature,
      };
    }),

  removeLayer: (id) =>
    set((state) => ({
      layers: state.layers.filter((l) => l.id !== id),
      activeTableLayerId:
        state.activeTableLayerId === id ? null : state.activeTableLayerId,
      editingLayerId:
        state.editingLayerId === id ? null : state.editingLayerId,
      selectedFeature:
        state.selectedFeature?.layerId === id ? null : state.selectedFeature,
    })),

  clearAllLayers: () =>
    set({
      layers: [],
      selectedFeature: null,
      activeTableLayerId: null,
      editingLayerId: null,
      highlightedFeatureKey: null,
    }),

  setSelectedFeature: (data) => set({ selectedFeature: data }),
  setActiveTableLayerId: (id) => set({ activeTableLayerId: id }),
  setEditingLayerId: (id) =>
    set((state) => ({
      editingLayerId: id,
      selectedFeature: id ? null : state.selectedFeature,
      highlightedFeatureKey: id ? null : state.highlightedFeatureKey,
    })),
  setHighlightedFeatureKey: (key) => set({ highlightedFeatureKey: key }),
}));
