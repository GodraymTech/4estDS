<template>
  <div class="map-panel eco-card">
    <div class="map-toolbar">
      <div class="tool-group">
        <el-checkbox v-model="showOverlay" :disabled="!overlayUrl">影像底图</el-checkbox>
        <el-slider
          v-if="showOverlay && overlayUrl"
          v-model="overlayOpacity"
          :min="0.2"
          :max="1"
          :step="0.05"
          style="width: 82px"
        />
        <el-checkbox v-model="showTrees" :disabled="!treesGeoJson">单木冠幅</el-checkbox>
        <el-checkbox v-model="showInvasion" :disabled="!invasionGeoJson">互花米草</el-checkbox>
        <el-checkbox v-model="showExtent" :disabled="!extentGeoJson">分析范围</el-checkbox>
      </div>

      <div class="tool-group">
        <el-radio-group v-if="treesGeoJson" v-model="colorMode" size="small">
          <el-radio-button value="height">按株高着色</el-radio-button>
          <el-radio-button value="crown">按冠幅着色</el-radio-button>
        </el-radio-group>
        <el-button size="small" @click="resetBounds">重置视野</el-button>
      </div>
    </div>

    <div ref="mapContainer" class="map-canvas"></div>

    <div class="map-legend">
      <div class="legend-title">{{ colorMode === "height" && hasHeight ? "株高分级 (m)" : "冠幅 / 入侵图例" }}</div>
      <template v-if="treesGeoJson && colorMode === 'height' && hasHeight">
        <div class="legend-item"><span class="swatch" style="background:#84c38e" /> &lt; 1.0 m</div>
        <div class="legend-item"><span class="swatch" style="background:#3e9d68" /> 1.0 – 2.0 m</div>
        <div class="legend-item"><span class="swatch" style="background:#1e5c42" /> 2.0 – 3.5 m</div>
        <div class="legend-item"><span class="swatch" style="background:#103a28" /> ≥ 3.5 m</div>
      </template>
      <template v-else-if="treesGeoJson">
        <div class="legend-item"><span class="swatch" style="background:#2a7f56" /> 红树林单木冠幅</div>
      </template>
      <div v-if="invasionGeoJson" class="legend-item">
        <span class="swatch" style="background:#d95836" /> 互花米草斑块
      </div>
      <div v-if="extentGeoJson" class="legend-item">
        <span class="swatch outline" /> 有效分析区
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import L from "leaflet";
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";

const props = defineProps<{
  bounds: [[number, number], [number, number]] | null;
  overlayUrl: string | null;
  treesGeoJson: Record<string, any> | null;
  invasionGeoJson: Record<string, any> | null;
  extentGeoJson: Record<string, any> | null;
}>();

const mapContainer = ref<HTMLElement | null>(null);
const showOverlay = ref(true);
const overlayOpacity = ref(0.92);
const showTrees = ref(true);
const showInvasion = ref(true);
const showExtent = ref(true);
const colorMode = ref<"height" | "crown">("height");

let map: L.Map | null = null;
let overlayLayer: L.ImageOverlay | null = null;
let treesLayer: L.GeoJSON | null = null;
let invasionLayer: L.GeoJSON | null = null;
let extentLayer: L.GeoJSON | null = null;
let focusMarker: L.CircleMarker | null = null;

const hasHeight = computed(() => {
  const feats = props.treesGeoJson?.features;
  if (!Array.isArray(feats)) return false;
  return feats.some((f: any) => f?.properties?.height_m !== null && f?.properties?.height_m !== undefined);
});

function treeColor(propsObj: Record<string, any>): string {
  if (colorMode.value === "height" && hasHeight.value) {
    const h = Number(propsObj.height_m);
    if (!Number.isFinite(h)) return "#9ab0a2";
    if (h < 1.0) return "#84c38e";
    if (h < 2.0) return "#3e9d68";
    if (h < 3.5) return "#1e5c42";
    return "#103a28";
  }
  const area = Number(propsObj.crown_area);
  if (!Number.isFinite(area)) return "#2a7f56";
  if (area < 2.0) return "#74bf8a";
  if (area < 6.0) return "#2a7f56";
  return "#164632";
}

function createOfflineGridLayer(): L.GridLayer {
  const Grid = L.GridLayer.extend({
    createTile() {
      const tile = document.createElement("canvas");
      tile.width = 256;
      tile.height = 256;
      const ctx = tile.getContext("2d");
      if (ctx) {
        ctx.fillStyle = "#eff3ee";
        ctx.fillRect(0, 0, 256, 256);
        ctx.strokeStyle = "#e1e8e0";
        ctx.lineWidth = 1;
        for (let p = 0; p < 256; p += 64) {
          ctx.beginPath();
          ctx.moveTo(p, 0);
          ctx.lineTo(p, 256);
          ctx.stroke();
          ctx.beginPath();
          ctx.moveTo(0, p);
          ctx.lineTo(256, p);
          ctx.stroke();
        }
      }
      return tile;
    },
  });
  return new (Grid as any)();
}

function initMap() {
  if (!mapContainer.value || map) return;
  map = L.map(mapContainer.value, {
    center: [20.58, 110.42],
    zoom: 16,
    maxZoom: 23,
    minZoom: 3,
    attributionControl: false,
  });
  createOfflineGridLayer().addTo(map);
  renderAllLayers();
}

function clearLayer(layer: L.Layer | null) {
  if (layer && map) map.removeLayer(layer);
}

function renderOverlay() {
  clearLayer(overlayLayer);
  overlayLayer = null;
  if (!map || !showOverlay.value || !props.overlayUrl || !props.bounds) return;
  overlayLayer = L.imageOverlay(props.overlayUrl, props.bounds, {
    opacity: overlayOpacity.value,
    interactive: false,
  }).addTo(map);
}

function renderExtent() {
  clearLayer(extentLayer);
  extentLayer = null;
  if (!map || !showExtent.value || !props.extentGeoJson) return;
  extentLayer = L.geoJSON(props.extentGeoJson as any, {
    style: {
      color: "#1e5c42",
      weight: 2,
      dashArray: "6 4",
      fillOpacity: 0.03,
    },
  }).addTo(map);
}

function renderInvasion() {
  clearLayer(invasionLayer);
  invasionLayer = null;
  if (!map || !showInvasion.value || !props.invasionGeoJson) return;
  invasionLayer = L.geoJSON(props.invasionGeoJson as any, {
    style: {
      color: "#d95836",
      weight: 2,
      fillColor: "#d95836",
      fillOpacity: 0.36,
    },
    onEachFeature(feature, layer) {
      const p = feature.properties || {};
      const html = `
        <div style="font-size:13px;line-height:1.6">
          <strong>${p.patch_id || "入侵斑块"}</strong><br/>
          物种：${p.species || "互花米草"}<br/>
          面积：${p.area_m2 ?? "-"} m² (${p.area_hm2 ?? "-"} hm²)<br/>
          周长：${p.perim_m ?? "-"} m · 置信度：${p.confidence ?? "-"}
        </div>`;
      layer.bindPopup(html);
    },
  }).addTo(map);
}

function renderTrees() {
  clearLayer(treesLayer);
  treesLayer = null;
  if (!map || !showTrees.value || !props.treesGeoJson) return;
  treesLayer = L.geoJSON(props.treesGeoJson as any, {
    style: (feature) => {
      const c = treeColor((feature?.properties || {}) as Record<string, any>);
      return {
        color: c,
        weight: 1.8,
        fillColor: c,
        fillOpacity: 0.35,
      };
    },
    pointToLayer(feature, latlng) {
      const c = treeColor((feature?.properties || {}) as Record<string, any>);
      return L.circleMarker(latlng, {
        radius: 5,
        color: c,
        fillColor: c,
        fillOpacity: 0.75,
        weight: 1.5,
      });
    },
    onEachFeature(feature, layer) {
      const p = feature.properties || {};
      const hText = p.height_m !== null && p.height_m !== undefined ? `${p.height_m} m` : "未测高";
      const vText = p.volume_m3 !== null && p.volume_m3 !== undefined ? `${p.volume_m3} m³` : "-";
      const html = `
        <div style="font-size:13px;line-height:1.6">
          <strong>单木 ${p.tree_id || ""}</strong><br/>
          类别：${p.species || "-"} · 置信度：${p.confidence ?? "-"}<br/>
          株高：<b>${hText}</b> · 冠幅面积：${p.crown_area ?? "-"} m²<br/>
          冠幅尺寸：${p.crown_w_m ?? "-"} × ${p.crown_l_m ?? "-"} m · 体积：${vText}
        </div>`;
      layer.bindPopup(html);
    },
  }).addTo(map);
}

function resetBounds() {
  if (!map) return;
  if (props.bounds) {
    map.fitBounds(props.bounds, { padding: [20, 20] });
    return;
  }
  const candidates = [invasionLayer, treesLayer, extentLayer].filter(Boolean) as L.GeoJSON[];
  if (candidates.length > 0) {
    const b = candidates[0].getBounds();
    if (b.isValid()) map.fitBounds(b, { padding: [20, 20] });
  }
}

function renderAllLayers() {
  renderOverlay();
  renderExtent();
  renderInvasion();
  renderTrees();
  resetBounds();
}

function focusFeature(lng: number, lat: number) {
  if (!map) return;
  clearLayer(focusMarker);
  focusMarker = L.circleMarker([lat, lng], {
    radius: 13,
    color: "#f59e0b",
    weight: 3,
    fillColor: "#fde68a",
    fillOpacity: 0.35,
  }).addTo(map);
  map.flyTo([lat, lng], Math.max(map.getZoom(), 19), { duration: 0.45 });
}

defineExpose({ focusFeature, resetBounds });

watch(() => [props.bounds, props.overlayUrl, props.treesGeoJson, props.invasionGeoJson, props.extentGeoJson], renderAllLayers);
watch(showOverlay, renderOverlay);
watch(overlayOpacity, (val) => {
  if (overlayLayer) overlayLayer.setOpacity(val);
});
watch([showTrees, colorMode], renderTrees);
watch(showInvasion, renderInvasion);
watch(showExtent, renderExtent);

onMounted(() => {
  initMap();
});

onBeforeUnmount(() => {
  if (map) {
    map.remove();
    map = null;
  }
});
</script>

<style scoped>
.map-panel {
  position: relative;
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 540px;
  overflow: hidden;
}

.map-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 14px;
  border-bottom: 1px solid var(--eco-border);
  background: #fafcf9;
}

.tool-group {
  display: flex;
  align-items: center;
  gap: 12px;
}

.map-canvas {
  flex: 1;
  width: 100%;
  min-height: 460px;
}

.map-legend {
  position: absolute;
  right: 14px;
  bottom: 14px;
  z-index: 500;
  background: rgba(255, 255, 255, 0.94);
  border: 1px solid var(--eco-border);
  border-radius: 10px;
  padding: 10px 12px;
  font-size: 12px;
  color: var(--eco-text);
  box-shadow: 0 4px 14px rgba(0, 0, 0, 0.08);
}

.legend-title {
  font-weight: 600;
  margin-bottom: 6px;
}

.legend-item {
  display: flex;
  align-items: center;
  gap: 7px;
  margin-top: 4px;
}

.swatch {
  width: 12px;
  height: 12px;
  border-radius: 3px;
  display: inline-block;
}

.swatch.outline {
  background: transparent;
  border: 2px dashed #1e5c42;
}
</style>
