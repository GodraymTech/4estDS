import { create } from "zustand";
import type { TempMapLayer } from "../../shared/api/types";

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

  setPanelOpen: (open: boolean) => void;
  togglePanel: () => void;
  addLayer: (layer: TempMapLayer) => void;
  toggleLayerVisibility: (id: string, visible: boolean) => void;
  changeLayerColor: (id: string, color: string) => void;
  removeLayer: (id: string) => void;
  clearAllLayers: () => void;
  setSelectedFeature: (data: SelectedTempFeature | null) => void;
}

export const useTempLayersStore = create<TempLayersState>((set) => ({
  layers: [],
  panelOpen: false,
  selectedFeature: null,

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
      layers: state.layers.map((l) => (l.id === id ? { ...l, color } : l)),
    })),

  removeLayer: (id) =>
    set((state) => ({
      layers: state.layers.filter((l) => l.id !== id),
      selectedFeature:
        state.selectedFeature?.layerName ===
        state.layers.find((l) => l.id === id)?.name
          ? null
          : state.selectedFeature,
    })),

  clearAllLayers: () => set({ layers: [], selectedFeature: null }),

  setSelectedFeature: (data) => set({ selectedFeature: data }),
}));
