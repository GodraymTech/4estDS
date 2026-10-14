import { create } from "zustand";
import type { TempMapLayer, LayerSymbology } from "../../shared/api/types";

export interface SelectedTempFeature {
  layerName: string;
  color: string;
  properties: Record<string, any>;
  lngLat: [number, number];
  x: number;
  y: number;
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
  removeLayer: (id: string) => void;
  clearAllLayers: () => void;
  setSelectedFeature: (data: SelectedTempFeature | null) => void;
  setActiveTableLayerId: (id: string | null) => void;
  setEditingLayerId: (id: string | null) => void;
  setHighlightedFeatureKey: (key: string | null) => void;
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
      const exists = state.layers.some((l) => l.id === layer.id);
      if (exists) {
        return {
          layers: state.layers.map((l) => (l.id === layer.id ? layer : l)),
        };
      }
      return { layers: [...state.layers, layer] };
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
      const featCount =
        geojson?.features?.length ??
        (geojson?.type === "Feature" ? 1 : 0);
      return {
        layers: state.layers.map((l) =>
          l.id === id
            ? {
                ...l,
                geojson,
                featureCount: featCount,
              }
            : l
        ),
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
        state.selectedFeature?.layerName ===
        state.layers.find((l) => l.id === id)?.name
          ? null
          : state.selectedFeature,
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
  setEditingLayerId: (id) => set({ editingLayerId: id }),
  setHighlightedFeatureKey: (key) => set({ highlightedFeatureKey: key }),
}));
