import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { CSSProperties } from "react";
import {
    Button,
    Checkbox,
    Empty,
    Input,
    Modal,
    Select,
    Space,
    Spin,
    Tag,
    Tooltip,
    Typography,
    message,
} from "antd";
import {
    AimOutlined,
    BorderOutlined,
    DownOutlined,
    LineChartOutlined,
    MenuFoldOutlined,
    MenuUnfoldOutlined,
    PlusOutlined,
    RadarChartOutlined,
    ReloadOutlined,
    RightOutlined,
    SearchOutlined,
    TableOutlined,
    ThunderboltOutlined,
} from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import turfBbox from "@turf/bbox";
import { DockProvider, DraggableDockPanel } from "../shared/ui/DraggableDockPanel";
import { MapFloatingToolbar } from "../shared/ui/MapFloatingToolbar";
import { MapGlassPanel } from "../shared/ui/MapGlassPanel";
import { MapStage } from "../shared/ui/MapStage";
import { TemporaryLayersPanel, LayersIcon } from "../features/map-layers/TemporaryLayersPanel";
import { useTempLayersStore } from "../features/map-layers/tempLayersStore";
import { buildMapLibreColorExpression } from "../features/map-layers/symbologyHelper";
import { AttributeTableDrawer } from "../features/map-layers/AttributeTableDrawer";
import { SelectedFeaturePopup } from "../features/map-layers/SelectedFeaturePopup";
import { VectorLayerEditorBar } from "../features/map-layers/VectorLayerEditorBar";
import { VectorLayerEditorAdapter, type VectorEditorMode } from "../features/map-layers/VectorLayerEditorAdapter";
import { ImportTiffModal, isInvasionRow } from "../features/ledger";
import {
    buildAreaGeoJson,
    buildLineGeoJson,
    buildPointsGeoJson,
    computeMeasure,
    formatArea,
    formatLength,
    type MeasureMode,
} from "../features/measure/measureModel";
import {
    basemapById,
    boundsOf,
    provinceBoundaryByName,
    provinceBounds,
    provinceMask,
    rasterBasemap,
    type BBox,
    type GeoJson,
    type LngLat,
    type MapController,
} from "../shared/map-core";
import {
    endpoints,
    queryKeys,
    type AssetRow,
    type InvasionPatchFeature,
    type InvasionRiskLevel,
} from "../shared/api";
import { env } from "../shared/config/env";

const { Text } = Typography;

const MASK_LAYER = "invasion-overview-mask";
const BOUNDARY_LAYER = "invasion-overview-boundary";
const PATCH_FILL_PREFIX = "invasion-patches-fill-";
const PATCH_LINE_PREFIX = "invasion-patches-line-";
const PATCH_HOVER_FILL = "invasion-patch-hover-fill";
const PATCH_HOVER_LINE = "invasion-patch-hover-line";
const PATCH_SELECTED_LINE = "invasion-patch-selected-line";
const MEASURE_PTS = "invasion-measure-pts";
const MEASURE_LINE = "invasion-measure-line";
const MEASURE_FILL = "invasion-measure-fill";
const IMAGERY_PREFIX = "invasion-imagery-";
const BUSINESS_EDIT_LAYER_ID = "__invasion_business_patches__";

const RISK_META: Record<InvasionRiskLevel, { label: string; desc: string; color: string; tagColor: string }> = {
    high: { label: "重度", desc: "≥ 1000 m²", color: "#ef4444", tagColor: "error" },
    medium: { label: "中度", desc: "100 ~ 1000 m²", color: "#f97316", tagColor: "warning" },
    low: { label: "轻度", desc: "< 100 m²", color: "#eab308", tagColor: "gold" },
};

const OVERVIEW_FIT = {
    padding: { top: 84, right: 44, bottom: 96, left: 44 },
    maxZoom: env.overviewZoom,
    duration: 420,
};

function tiffTileUrl(phaseId: string, tiffId: string): string {
    return `/api/v1/tiles/tiffs/${encodeURIComponent(phaseId)}/${encodeURIComponent(tiffId)}/{z}/{x}/{y}`;
}

function safeLayerId(raw: string): string {
    return raw.replace(/[^a-zA-Z0-9_-]/g, "_");
}

function metersPerScreenPixel(camera: { center: LngLat; zoom: number }): number {
    const lat = Math.max(-85.05112878, Math.min(85.05112878, camera.center[1]));
    return (156543.03392804097 * Math.cos((lat * Math.PI) / 180)) / 2 ** camera.zoom;
}

function formatPixelSize(value: number): string {
    if (!Number.isFinite(value) || value <= 0) return "-";
    const displayVal = Math.max(0.001, value);
    if (displayVal >= 100) return displayVal.toLocaleString(undefined, { maximumFractionDigits: 0 });
    if (displayVal >= 1) return displayVal.toLocaleString(undefined, { maximumFractionDigits: 2 });
    return displayVal.toLocaleString(undefined, { minimumFractionDigits: 3, maximumFractionDigits: 3 });
}

function centerOfBounds(bounds: BBox): LngLat {
    return [(bounds[0][0] + bounds[1][0]) / 2, (bounds[0][1] + bounds[1][1]) / 2];
}

function expandBounds(bounds: BBox, ratio: number): BBox {
    const dx = (bounds[1][0] - bounds[0][0]) * ratio;
    const dy = (bounds[1][1] - bounds[0][1]) * ratio;
    return [
        [bounds[0][0] - dx, bounds[0][1] - dy],
        [bounds[1][0] + dx, bounds[1][1] + dy],
    ];
}

function tiffKey(row: Pick<AssetRow, "phase_id" | "tiff_id">): string {
    return `${row.phase_id || ""}|${row.tiff_id || ""}`;
}

export function InvasionPage() {
    const navigate = useNavigate();
    const queryClient = useQueryClient();
    const [searchParams] = useSearchParams();

    const urlTractId = searchParams.get("tract_id") || undefined;
    const urlPhaseId = searchParams.get("phase_id") || undefined;
    const urlTiffId = searchParams.get("tiff_id") || undefined;

    // 地图与工具状态
    const [map, setMap] = useState<MapController | null>(null);
    const [ready, setReady] = useState(false);
    const [basemapId, setBasemapId] = useState(env.defaultBasemapId);
    const [zoom, setZoom] = useState(env.overviewZoom);
    const [metersPerPixel, setMetersPerPixel] = useState(0);
    const [chromeHidden, setChromeHidden] = useState(false);
    const [measureMode, setMeasureMode] = useState<MeasureMode>("idle");
    const [measureCoords, setMeasureCoords] = useState<LngLat[]>([]);

    // 浮框折叠与弹窗状态
    const [tiffListCollapsed, setTiffListCollapsed] = useState(false);
    const [profileCollapsed, setProfileCollapsed] = useState(false);
    const [importTiffOpen, setImportTiffOpen] = useState(false);

    // 影像复选与斑块显示状态
    const [checkedKeys, setCheckedKeys] = useState<string[]>([]);
    const [activeTiffKey, setActiveTiffKey] = useState<string | null>(null);
    const [showPatches, setShowPatches] = useState(true);

    // 斑块过滤与排序状态
    const [riskFilter, setRiskFilter] = useState<InvasionRiskLevel | "all">("all");
    const [patchSearch, setPatchSearch] = useState("");
    const [sortField, setSortField] = useState<"area_desc" | "area_asc" | "lsi_desc" | "conf_desc">("area_desc");
    const [selectedPatchUid, setSelectedPatchUid] = useState<string | null>(null);
    const [hoveredPatch, setHoveredPatch] = useState<{ feature: InvasionPatchFeature; x: number; y: number } | null>(null);

    // 图层系统 Store 与矢量交互编辑
    const {
        layers: tempLayers,
        panelOpen: tempLayersOpen,
        selectedFeature: selectedTempFeature,
        togglePanel,
        setPanelOpen: setTempLayersOpen,
        addLayer,
        toggleLayerVisibility,
        changeLayerColor,
        updateLayerSymbology,
        activeTableLayerId,
        setActiveTableLayerId,
        editingLayerId,
        setEditingLayerId,
        updateLayerGeojson,
        updateFeatureProperties,
        renameLayer,
        reorderLayers,
        removeLayer,
        clearAllLayers,
        setSelectedFeature: setSelectedTempFeature,
        addFeatureToLayer,
        updateFeatureGeometry,
        deleteFeatureFromLayer,
    } = useTempLayersStore();

    const activeTempLayerIds = useRef<string[]>([]);
    const imageryLayerIds = useRef<string[]>([]);
    const patchLayerIds = useRef<string[]>([]);
    const initializedSelectionRef = useRef(false);

    const [editorMode, setEditorMode] = useState<VectorEditorMode>("select");
    const [editorSelectedFeature, setEditorSelectedFeature] = useState<any | null>(null);
    const [editorMultiSelectedIds, setEditorMultiSelectedIds] = useState<(string | number)[]>([]);
    const editSessionSnapshotRef = useRef<any | null>(null);
    const [hasUnsavedEdits, setHasUnsavedEdits] = useState(false);
    const [, setTableSelectedFeatureIndexes] = useState<number[]>([]);
    const editorAdapterRef = useRef<VectorLayerEditorAdapter | null>(null);

    const activeTableLayer = tempLayers.find((l) => l.id === activeTableLayerId) || null;
    const editingLayer = tempLayers.find((l) => l.id === editingLayerId) || null;
    const isEditingBusinessLayer = editingLayerId === BUSINESS_EDIT_LAYER_ID;

    const overviewBoundary = useMemo(() => provinceBoundaryByName(env.overviewRegion), []);
    const overviewBounds = useMemo<BBox>(
        () => provinceBounds(overviewBoundary) ?? env.overviewBounds,
        [overviewBoundary],
    );
    const overviewMaxBounds = useMemo<BBox>(
        () => expandBounds(overviewBounds, 0.38),
        [overviewBounds],
    );

    // 查询资产列表并筛选入侵种相关影像
    const assetsQuery = useQuery({
        queryKey: queryKeys.assets,
        queryFn: endpoints.listAssets,
    });

    const tiffsQuery = useQuery({
        queryKey: queryKeys.tiffs,
        queryFn: () => endpoints.listTiffs(),
    });

    const tiffCenterMap = useMemo(() => {
        const m = new Map<string, { lng: number; lat: number }>();
        for (const t of tiffsQuery.data || []) {
            if (typeof t.center_lng === "number" && typeof t.center_lat === "number") {
                m.set(`${t.phase_id}|${t.tiff_id}`, { lng: t.center_lng, lat: t.center_lat });
            }
        }
        return m;
    }, [tiffsQuery.data]);

    const invasionTiffs = useMemo(() => {
        const all = assetsQuery.data || [];
        return all.filter((r) => {
            if (!r.tiff_id || !r.phase_id) return false;
            if (urlTiffId && r.tiff_id === urlTiffId) return true;
            if (urlTractId && r.tract_id === urlTractId) return true;
            return isInvasionRow(r);
        });
    }, [assetsQuery.data, urlTiffId, urlTractId]);

    // 初始化默认勾选影像
    useEffect(() => {
        if (invasionTiffs.length === 0) return;
        if (urlTiffId) {
            const matched = invasionTiffs.find(
                (r) => r.tiff_id === urlTiffId && (!urlPhaseId || r.phase_id === urlPhaseId),
            );
            if (matched) {
                const k = tiffKey(matched);
                setCheckedKeys((prev) => (prev.includes(k) ? prev : [k, ...prev]));
                setActiveTiffKey(k);
                initializedSelectionRef.current = true;
                return;
            }
        }
        if (urlTractId) {
            const matchedList = invasionTiffs.filter(
                (r) => r.tract_id === urlTractId && (!urlPhaseId || r.phase_id === urlPhaseId),
            );
            if (matchedList.length > 0) {
                const keys = matchedList.map(tiffKey);
                setCheckedKeys(keys);
                setActiveTiffKey(keys[0]);
                initializedSelectionRef.current = true;
                return;
            }
        }
        if (!initializedSelectionRef.current) {
            const allKeys = invasionTiffs.map(tiffKey);
            setCheckedKeys(allKeys);
            setActiveTiffKey(allKeys[0] || null);
            initializedSelectionRef.current = true;
        }
    }, [invasionTiffs, urlTiffId, urlTractId, urlPhaseId]);

    const activeTiffRow = useMemo(() => {
        if (activeTiffKey) {
            const found = invasionTiffs.find((r) => tiffKey(r) === activeTiffKey);
            if (found) return found;
        }
        if (checkedKeys.length > 0) {
            const found = invasionTiffs.find((r) => checkedKeys.includes(tiffKey(r)));
            if (found) return found;
        }
        return invasionTiffs[0] || null;
    }, [invasionTiffs, activeTiffKey, checkedKeys]);

    // 查询全部入侵斑块并在前端按勾选影像过滤
    const patchesQuery = useQuery({
        queryKey: ["invasionPatches", "all"],
        queryFn: () => endpoints.getInvasionPatches({}),
    });

    const checkedTiffIdSet = useMemo(() => {
        const s = new Set<string>();
        for (const r of invasionTiffs) {
            if (checkedKeys.includes(tiffKey(r)) && r.tiff_id) {
                s.add(r.tiff_id);
            }
        }
        return s;
    }, [invasionTiffs, checkedKeys]);

    const rawFeatures = useMemo(() => {
        const feats = patchesQuery.data?.features || [];
        if (checkedKeys.length === 0) return [];
        return feats.filter((f) => {
            const tid = f.properties.tiff_id;
            return !tid || checkedTiffIdSet.has(tid);
        });
    }, [patchesQuery.data?.features, checkedKeys.length, checkedTiffIdSet]);

    // 同步当前斑块至图层系统，使「图层」面板可直接支持符号化、属性表、几何编辑与导出
    useEffect(() => {
        if (isEditingBusinessLayer) return;
        const cloneFeatures = rawFeatures.map((f, idx) => ({
            type: "Feature" as const,
            id: idx,
            geometry: f.geometry,
            properties: {
                ...f.properties,
                _fid: idx,
            },
        }));
        const geojson = {
            type: "FeatureCollection" as const,
            features: cloneFeatures,
        };
        const existing = useTempLayersStore.getState().layers.find((l) => l.id === BUSINESS_EDIT_LAYER_ID);
        if (existing) {
            updateLayerGeojson(BUSINESS_EDIT_LAYER_ID, geojson);
        } else if (cloneFeatures.length > 0) {
            addLayer({
                id: BUSINESS_EDIT_LAYER_ID,
                name: "入侵种斑块",
                visible: true,
                color: "#ef4444",
                featureCount: cloneFeatures.length,
                geometryTypes: ["Polygon"],
                bbox: turfBbox(geojson as any) as [number, number, number, number],
                geojson,
            });
        }
    }, [rawFeatures, isEditingBusinessLayer, addLayer, updateLayerGeojson]);

    // 保存编辑后的入侵斑块集合到数据库
    const savePatchesMutation = useMutation({
        mutationFn: endpoints.saveInvasionPatches,
        onSuccess: (res) => {
            message.success(`已保存 ${res.saved_count} 个斑块 (${res.total_area_hm2.toFixed(4)} hm²)`);
            queryClient.invalidateQueries({ queryKey: ["invasionPatches"] });
            queryClient.invalidateQueries({ queryKey: ["invasion-tracts"] });
            queryClient.invalidateQueries({ queryKey: queryKeys.assets });
            queryClient.invalidateQueries({ queryKey: queryKeys.tiffs });
        },
        onError: (err) => {
            message.error(err instanceof Error ? err.message : "保存失败");
        },
    });

    // 统计汇总（基于当前勾选影像的斑块）
    const summary = useMemo(() => {
        let totalAreaM2 = 0;
        let highCount = 0;
        let mediumCount = 0;
        let lowCount = 0;
        let highAreaM2 = 0;
        let mediumAreaM2 = 0;
        let lowAreaM2 = 0;

        for (const f of rawFeatures) {
            const area = Number(f.properties.area_m2 || 0);
            const lvl = f.properties.risk_level;
            totalAreaM2 += area;
            if (lvl === "high") {
                highCount += 1;
                highAreaM2 += area;
            } else if (lvl === "medium") {
                mediumCount += 1;
                mediumAreaM2 += area;
            } else {
                lowCount += 1;
                lowAreaM2 += area;
            }
        }
        return {
            patchCount: rawFeatures.length,
            totalAreaM2,
            totalAreaHm2: totalAreaM2 / 10000,
            highCount,
            mediumCount,
            lowCount,
            highAreaM2,
            mediumAreaM2,
            lowAreaM2,
        };
    }, [rawFeatures]);

    // 过滤与排序后的斑块列表
    const filteredFeatures = useMemo(() => {
        const kw = patchSearch.trim().toLowerCase();
        const filtered = rawFeatures.filter((f) => {
            const p = f.properties;
            if (riskFilter !== "all" && p.risk_level !== riskFilter) return false;
            if (kw) {
                const hay = `#${p.patch_id} ${p.patch_uid} ${p.species}`.toLowerCase();
                if (!hay.includes(kw)) return false;
            }
            return true;
        });

        return [...filtered].sort((a, b) => {
            const pa = a.properties;
            const pb = b.properties;
            if (sortField === "area_asc") return (pa.area_m2 || 0) - (pb.area_m2 || 0);
            if (sortField === "lsi_desc") return (pb.shape_index || 0) - (pa.shape_index || 0);
            if (sortField === "conf_desc") return (pb.confidence || 0) - (pa.confidence || 0);
            return (pb.area_m2 || 0) - (pa.area_m2 || 0);
        });
    }, [rawFeatures, riskFilter, patchSearch, sortField]);

    // 地图初始化与底图控制
    const syncMask = useCallback(
        (ctl: MapController) => {
            ctl.removeLayer(MASK_LAYER);
            ctl.removeLayer(BOUNDARY_LAYER);
            ctl.setGeoJsonLayer({
                id: MASK_LAYER,
                kind: "polygon",
                data: provinceMask(overviewBoundary, overviewBounds),
                color: "#030504",
                opacity: 0.82,
            });
            if (overviewBoundary) {
                ctl.setGeoJsonLayer({
                    id: BOUNDARY_LAYER,
                    kind: "line",
                    data: overviewBoundary,
                    color: "#e8fff9",
                    opacity: 0.78,
                    lineWidth: 1.4,
                });
            }
        },
        [overviewBoundary, overviewBounds],
    );

    const onReady = useCallback(
        (ctl: MapController) => {
            setMap(ctl);
            setReady(true);
            ctl.setMaxBounds(overviewMaxBounds);
            ctl.setMinZoom(env.overviewMinZoom);
            ctl.fitBounds(overviewBounds, OVERVIEW_FIT);
            syncMask(ctl);
            setZoom(ctl.getZoom());
            setMetersPerPixel(metersPerScreenPixel(ctl.getCamera()));
        },
        [overviewBounds, overviewMaxBounds, syncMask],
    );

    useEffect(() => {
        if (!map || !ready) return;
        const off = map.on("move", () => {
            setZoom(map.getZoom());
            setMetersPerPixel(metersPerScreenPixel(map.getCamera()));
        });
        return off;
    }, [map, ready]);

    useEffect(() => {
        if (!map || !ready) return;
        map.setBasemap(basemapById(basemapId));
        syncMask(map);
    }, [basemapId, map, ready, syncMask]);

    // 渲染勾选的 TIFF 正射影像图层
    useEffect(() => {
        if (!map || !ready) return;
        for (const id of imageryLayerIds.current) {
            map.removeRasterOverlay(id);
        }
        imageryLayerIds.current = [];

        const visibleRows = invasionTiffs.filter(
            (r) => r.phase_id && r.tiff_id && checkedKeys.includes(tiffKey(r)),
        );

        const nextIds = visibleRows.map((row) => {
            const id = IMAGERY_PREFIX + safeLayerId(`${row.phase_id}_${row.tiff_id}`);
            map.setRasterOverlay(
                id,
                rasterBasemap([tiffTileUrl(row.phase_id!, row.tiff_id!)], {
                    tileSize: 256,
                    minZoom: 11,
                    maxZoom: 24,
                }),
            );
            return id;
        });
        imageryLayerIds.current = nextIds;
    }, [map, ready, invasionTiffs, checkedKeys]);

    // 渲染入侵斑块矢量多边形图层
    useEffect(() => {
        if (!map || !ready) return;
        for (const id of patchLayerIds.current) {
            map.removeLayer(id);
        }
        patchLayerIds.current = [];

        const businessLayer = tempLayers.find((l) => l.id === BUSINESS_EDIT_LAYER_ID);
        const businessVisible = businessLayer ? businessLayer.visible : true;

        if (!showPatches || !businessVisible || isEditingBusinessLayer || !filteredFeatures.length) return;

        // 若用户在「图层」中为入侵种斑块设置了自定义符号化配色，则优先使用
        if (businessLayer?.symbology) {
            const fillId = `${PATCH_FILL_PREFIX}custom`;
            const lineId = `${PATCH_LINE_PREFIX}custom`;
            const fc: GeoJson = {
                type: "FeatureCollection",
                features: filteredFeatures as any,
            };
            const colorExpr = buildMapLibreColorExpression(businessLayer.symbology, businessLayer.color);
            const opacityVal = businessLayer.symbology.opacity ?? 0.45;
            const lineWidthVal = businessLayer.symbology.lineWidth ?? 2.0;
            map.setGeoJsonLayer({
                id: fillId,
                kind: "polygon",
                data: fc,
                color: colorExpr,
                opacity: opacityVal,
            });
            map.setGeoJsonLayer({
                id: lineId,
                kind: "line",
                data: fc,
                color: colorExpr,
                opacity: Math.min(1, opacityVal + 0.4),
                lineWidth: lineWidthVal,
            });
            patchLayerIds.current = [fillId, lineId];
            return;
        }

        const buckets = new Map<string, InvasionPatchFeature[]>();
        for (const feat of filteredFeatures) {
            const color = RISK_META[feat.properties.risk_level]?.color || RISK_META.low.color;
            const list = buckets.get(color) || [];
            list.push(feat);
            buckets.set(color, list);
        }

        const nextIds: string[] = [];
        let idx = 0;
        for (const [color, feats] of buckets.entries()) {
            const fillId = `${PATCH_FILL_PREFIX}${idx}`;
            const lineId = `${PATCH_LINE_PREFIX}${idx}`;
            const fc: GeoJson = {
                type: "FeatureCollection",
                features: feats as any,
            };
            map.setGeoJsonLayer({
                id: fillId,
                kind: "polygon",
                data: fc,
                color,
                opacity: 0.45,
            });
            map.setGeoJsonLayer({
                id: lineId,
                kind: "line",
                data: fc,
                color,
                opacity: 0.85,
                lineWidth: 2.0,
            });
            nextIds.push(fillId, lineId);
            idx += 1;
        }
        patchLayerIds.current = nextIds;
    }, [map, ready, showPatches, isEditingBusinessLayer, filteredFeatures, tempLayers]);

    // 斑块悬停与选中高亮
    useEffect(() => {
        if (!map || !ready) return;
        map.removeLayer(PATCH_HOVER_FILL);
        map.removeLayer(PATCH_HOVER_LINE);
        if (!hoveredPatch?.feature || isEditingBusinessLayer) return;

        const color = RISK_META[hoveredPatch.feature.properties.risk_level]?.color || RISK_META.low.color;
        const fc: GeoJson = {
            type: "FeatureCollection",
            features: [hoveredPatch.feature as any],
        };
        map.setGeoJsonLayer({
            id: PATCH_HOVER_FILL,
            kind: "polygon",
            data: fc,
            color,
            opacity: 0.7,
        });
        map.setGeoJsonLayer({
            id: PATCH_HOVER_LINE,
            kind: "line",
            data: fc,
            color: "#ffffff",
            opacity: 1,
            lineWidth: 2.8,
        });
    }, [map, ready, hoveredPatch, isEditingBusinessLayer]);

    useEffect(() => {
        if (!map || !ready) return;
        map.removeLayer(PATCH_SELECTED_LINE);
        if (!selectedPatchUid || isEditingBusinessLayer) return;
        const target = rawFeatures.find((f) => f.properties.patch_uid === selectedPatchUid);
        if (!target) return;
        map.setGeoJsonLayer({
            id: PATCH_SELECTED_LINE,
            kind: "line",
            data: { type: "FeatureCollection", features: [target as any] },
            color: "#00f5d4",
            opacity: 1,
            lineWidth: 3.2,
        });
    }, [map, ready, selectedPatchUid, rawFeatures, isEditingBusinessLayer]);

    // 地图鼠标悬停与点击斑块拾取
    useEffect(() => {
        if (!map || !ready || isEditingBusinessLayer || measureMode !== "idle") return;
        const nativeMap = map.getNativeMap?.() as any;
        if (!nativeMap) return;

        const handleMouseMove = (e: any) => {
            const layers = patchLayerIds.current.filter((id) => nativeMap.getLayer(id));
            if (!layers.length) {
                setHoveredPatch(null);
                return;
            }
            const hits = nativeMap.queryRenderedFeatures(e.point, { layers });
            if (hits && hits.length > 0) {
                nativeMap.getCanvas().style.cursor = "pointer";
                const rawUid = hits[0].properties?.patch_uid;
                const matched = rawFeatures.find((f) => f.properties.patch_uid === rawUid) || (hits[0] as any);
                setHoveredPatch({
                    feature: matched,
                    x: e.point.x,
                    y: e.point.y,
                });
            } else {
                nativeMap.getCanvas().style.cursor = "";
                setHoveredPatch(null);
            }
        };

        const handleClick = (e: any) => {
            const layers = patchLayerIds.current.filter((id) => nativeMap.getLayer(id));
            if (!layers.length) return;
            const hits = nativeMap.queryRenderedFeatures(e.point, { layers });
            if (hits && hits.length > 0) {
                const rawUid = hits[0].properties?.patch_uid;
                if (rawUid) {
                    setSelectedPatchUid(String(rawUid));
                }
            }
        };

        nativeMap.on("mousemove", handleMouseMove);
        nativeMap.on("click", handleClick);
        return () => {
            nativeMap.off("mousemove", handleMouseMove);
            nativeMap.off("click", handleClick);
        };
    }, [map, ready, isEditingBusinessLayer, measureMode, rawFeatures]);

    // 定位到指定 TIFF 影像
    const focusTiff = useCallback(
        (row: AssetRow) => {
            if (!map) return;
            setActiveTiffKey(tiffKey(row));
            const tiffFeats = (patchesQuery.data?.features || []).filter(
                (f) => f.properties.tiff_id === row.tiff_id,
            );
            if (tiffFeats.length > 0) {
                const b = boundsOf({ type: "FeatureCollection", features: tiffFeats as any });
                if (b) {
                    map.fitBounds(b, { padding: 88, maxZoom: 18, duration: 450 });
                    return;
                }
            }
            const center = tiffCenterMap.get(tiffKey(row));
            if (center) {
                map.flyTo([center.lng, center.lat], 16);
                return;
            }
            message.info("该影像暂无空间边界或斑块坐标");
        },
        [map, patchesQuery.data?.features, tiffCenterMap],
    );

    // 首次进入或 URL 参数变化时自动定位
    const initialFocusedRef = useRef(false);
    useEffect(() => {
        initialFocusedRef.current = false;
    }, [urlTiffId, urlTractId, urlPhaseId]);

    useEffect(() => {
        if (!map || !ready || initialFocusedRef.current || patchesQuery.isLoading) return;
        if (rawFeatures.length > 0) {
            const b = boundsOf({ type: "FeatureCollection", features: rawFeatures as any });
            if (b) {
                initialFocusedRef.current = true;
                map.fitBounds(b, { padding: 96, maxZoom: 18, duration: 480 });
                return;
            }
        }
        if (activeTiffRow) {
            const center = tiffCenterMap.get(tiffKey(activeTiffRow));
            if (center) {
                initialFocusedRef.current = true;
                map.flyTo([center.lng, center.lat], 16);
            }
        }
    }, [map, ready, patchesQuery.isLoading, rawFeatures, activeTiffRow, tiffCenterMap]);

    // 量算工具渲染
    useEffect(() => {
        if (!map || !ready || measureMode === "idle") return;
        map.setCursor("crosshair");
        const off = map.on("mapClick", (p) => setMeasureCoords((prev) => [...prev, p as LngLat]));
        return () => {
            off();
            map.setCursor(null);
        };
    }, [map, measureMode, ready]);

    useEffect(() => {
        if (!map || !ready) return;
        if (measureMode === "idle") {
            map.removeLayer(MEASURE_FILL);
            map.removeLayer(MEASURE_LINE);
            map.removeLayer(MEASURE_PTS);
            return;
        }
        if (measureMode === "area") {
            map.setGeoJsonLayer({
                id: MEASURE_FILL,
                kind: "polygon",
                data: buildAreaGeoJson(measureCoords),
                color: "#f4a261",
                opacity: 0.24,
            });
        } else {
            map.removeLayer(MEASURE_FILL);
        }
        map.setGeoJsonLayer({
            id: MEASURE_LINE,
            kind: "line",
            data: buildLineGeoJson(measureCoords),
            color: "#ef476f",
            dashArray: [2, 1],
        });
        map.setGeoJsonLayer({
            id: MEASURE_PTS,
            kind: "point",
            data: buildPointsGeoJson(measureCoords),
            color: "#10302b",
        });
    }, [map, measureCoords, measureMode, ready]);

    // 渲染外部图层与编辑态业务图层
    useEffect(() => {
        if (!map || !ready) return;
        const currentIds: string[] = [];

        tempLayers.forEach((layer) => {
            if (layer.id === BUSINESS_EDIT_LAYER_ID && !isEditingBusinessLayer) {
                return;
            }
            const fillId = `${layer.id}_fill`;
            const lineId = `${layer.id}_line`;
            const circleId = `${layer.id}_circle`;

            if (layer.visible) {
                const isCurrentEditingLayer = editingLayerId === layer.id;
                const activeEditFid =
                    editorSelectedFeature?.properties?._fid ??
                    editorSelectedFeature?.id ??
                    editorAdapterRef.current?.activeFeatureId;

                const rawFeaturesList = Array.isArray(layer.geojson?.features)
                    ? layer.geojson.features
                    : layer.geojson?.type === "Feature"
                      ? [layer.geojson]
                      : [];

                const displayGeojson =
                    isCurrentEditingLayer && activeEditFid !== undefined && activeEditFid !== null
                        ? {
                              ...layer.geojson,
                              type: "FeatureCollection",
                              features: rawFeaturesList.filter((f: any, idx: number) => {
                                  const fid = f.properties?._fid ?? f.id ?? idx;
                                  return String(fid) !== String(activeEditFid);
                              }),
                          }
                        : layer.geojson;

                const colorExpr = buildMapLibreColorExpression(layer.symbology, layer.color);
                const opacityVal = layer.symbology?.opacity ?? 0.35;
                const lineWidthVal = layer.symbology?.lineWidth ?? 2.2;

                map.setGeoJsonLayer({
                    id: fillId,
                    kind: "polygon",
                    data: displayGeojson,
                    color: colorExpr,
                    opacity: opacityVal,
                });
                map.setGeoJsonLayer({
                    id: lineId,
                    kind: "line",
                    data: displayGeojson,
                    color: colorExpr,
                    opacity: Math.min(1, opacityVal + 0.45),
                    lineWidth: lineWidthVal,
                });
                map.setGeoJsonLayer({
                    id: circleId,
                    kind: "point",
                    data: displayGeojson,
                    color: colorExpr,
                    opacity: Math.min(1, opacityVal + 0.5),
                });
                currentIds.push(fillId, lineId, circleId);
            } else {
                map.removeLayer(fillId);
                map.removeLayer(lineId);
                map.removeLayer(circleId);
            }
        });

        activeTempLayerIds.current.forEach((oldId) => {
            if (!currentIds.includes(oldId)) {
                map.removeLayer(oldId);
            }
        });
        activeTempLayerIds.current = currentIds;
    }, [map, ready, tempLayers, editingLayerId, isEditingBusinessLayer, editorSelectedFeature]);

    // 矢量交互编辑生命周期
    useEffect(() => {
        if (!map || !ready) return;
        const nativeMap = map.getNativeMap?.();
        if (!nativeMap) return;

        if (editingLayerId) {
            editorAdapterRef.current?.stop();
            const currentLayer = useTempLayersStore.getState().layers.find((l) => l.id === editingLayerId);
            if (currentLayer?.geojson) {
                editSessionSnapshotRef.current = JSON.parse(JSON.stringify(currentLayer.geojson));
            }
            setHasUnsavedEdits(false);
            setEditorMultiSelectedIds([]);
            try {
                const adapter = new VectorLayerEditorAdapter(nativeMap, {
                    onFeatureCreated: (feat) => {
                        const currentLId = useTempLayersStore.getState().editingLayerId;
                        if (!currentLId) return;
                        addFeatureToLayer(currentLId, feat);
                        setHasUnsavedEdits(true);
                    },
                    onFeatureUpdated: (feat) => {
                        const currentLId = useTempLayersStore.getState().editingLayerId;
                        if (!currentLId) return;
                        updateFeatureGeometry(currentLId, feat.id, feat.geometry);
                        setHasUnsavedEdits(true);
                    },
                    onFeatureDeleted: (featId) => {
                        const currentLId = useTempLayersStore.getState().editingLayerId;
                        if (!currentLId) return;
                        deleteFeatureFromLayer(currentLId, featId);
                        setEditorSelectedFeature(null);
                        setHasUnsavedEdits(true);
                    },
                    onSelectionChange: (_activeId, feat) => {
                        setEditorSelectedFeature(feat || null);
                    },
                    onFeatureDoubleClicked: (feat) => {
                        const currentLayerObj = useTempLayersStore
                            .getState()
                            .layers.find((l) => l.id === useTempLayersStore.getState().editingLayerId);
                        if (!feat || !currentLayerObj) return;
                        const rawFid = feat.properties?._fid ?? feat.id;
                        const fidNum = rawFid !== undefined && !isNaN(Number(rawFid)) ? Number(rawFid) : undefined;
                        setSelectedTempFeature({
                            layerId: currentLayerObj.id,
                            layerName: currentLayerObj.name,
                            color: currentLayerObj.color || "#ef4444",
                            featureIndex: fidNum,
                            featureId: feat.id,
                            geometry: feat.geometry,
                            properties: feat.properties || {},
                        });
                    },
                });
                editorAdapterRef.current = adapter;
                setEditorMode("select");
            } catch (e) {
                console.warn("启动矢量编辑异常:", e);
            }
        } else {
            setEditorSelectedFeature(null);
            setEditorMultiSelectedIds([]);
            setHasUnsavedEdits(false);
            editSessionSnapshotRef.current = null;
            if (editorAdapterRef.current) {
                editorAdapterRef.current.stop();
                editorAdapterRef.current = null;
            }
        }

        return () => {
            if (editorAdapterRef.current) {
                editorAdapterRef.current.stop();
                editorAdapterRef.current = null;
            }
        };
    }, [editingLayerId, map, ready, addFeatureToLayer, updateFeatureGeometry, deleteFeatureFromLayer, setSelectedTempFeature]);

    // 在编辑模式下点击地图要素加载顶点编辑手柄
    useEffect(() => {
        if (!map || !ready || !editingLayerId) return;
        const nativeMap = map.getNativeMap?.() as any;
        if (!nativeMap) return;

        const handleClick = (e: any) => {
            if (editorMode !== "select" || !editorAdapterRef.current) return;
            const targetLayerIds = [`${editingLayerId}_fill`, `${editingLayerId}_line`, `${editingLayerId}_circle`].filter(
                (id) => nativeMap.getLayer(id),
            );
            if (!targetLayerIds.length) return;

            const hits = nativeMap.queryRenderedFeatures(e.point, { layers: targetLayerIds });
            if (hits && hits.length > 0) {
                const feat = hits[0];
                const currentLayer = useTempLayersStore.getState().layers.find((l) => l.id === editingLayerId);
                const rawList = Array.isArray(currentLayer?.geojson?.features) ? currentLayer.geojson.features : [];
                const targetFid = feat.properties?._fid ?? feat.id;
                const matchedIdx = rawList.findIndex(
                    (rf: any, idx: number) =>
                        String(rf.properties?._fid ?? rf.id ?? idx) === String(targetFid),
                );
                const matchedRaw = matchedIdx >= 0 ? rawList[matchedIdx] : feat;
                const featureId = matchedRaw?.properties?._fid ?? matchedRaw?.id ?? matchedIdx ?? 0;
                editorAdapterRef.current.loadFeatureForEditing({
                    ...matchedRaw,
                    id: featureId,
                });
            } else {
                editorAdapterRef.current.clear();
                setEditorSelectedFeature(null);
            }
        };

        nativeMap.on("click", handleClick);
        return () => {
            nativeMap.off("click", handleClick);
        };
    }, [map, ready, editingLayerId, editorMode]);

    const handleSaveEditedLayer = async () => {
        if (!editingLayerId) return;
        const targetLayer = useTempLayersStore.getState().layers.find((l) => l.id === editingLayerId);
        editorAdapterRef.current?.clear();
        setEditorSelectedFeature(null);
        setEditorMultiSelectedIds([]);

        if (editingLayerId === BUSINESS_EDIT_LAYER_ID && activeTiffRow?.tract_phase_pk) {
            const featuresToSave = Array.isArray(targetLayer?.geojson?.features)
                ? targetLayer.geojson.features
                : [];
            await savePatchesMutation.mutateAsync({
                tract_phase_pk: activeTiffRow.tract_phase_pk,
                tiff_id: activeTiffRow.tiff_id || null,
                default_species: "spartina_alterniflora",
                mode: "replace",
                geojson: {
                    type: "FeatureCollection",
                    features: featuresToSave,
                },
            });
            setHasUnsavedEdits(false);
            setEditingLayerId(null);
            return;
        }

        if (targetLayer?.geojson) {
            editSessionSnapshotRef.current = JSON.parse(JSON.stringify(targetLayer.geojson));
        }
        setHasUnsavedEdits(false);
        message.success(`已保存图层 [${targetLayer?.name || ""}]`);
        setEditingLayerId(null);
    };

    const handleCancelEditedLayer = () => {
        if (!editingLayerId) return;
        const exitClean = () => {
            if (editSessionSnapshotRef.current) {
                updateLayerGeojson(editingLayerId, JSON.parse(JSON.stringify(editSessionSnapshotRef.current)));
            }
            editorAdapterRef.current?.clear();
            setEditorSelectedFeature(null);
            setEditorMultiSelectedIds([]);
            setHasUnsavedEdits(false);
            setEditingLayerId(null);
        };

        if (hasUnsavedEdits) {
            Modal.confirm({
                title: "放弃未保存的修改？",
                content: "当前图层有未保存的几何或属性编辑，确认放弃并退出编辑模式？",
                okText: "放弃",
                okButtonProps: { danger: true },
                cancelText: "继续编辑",
                onOk: exitClean,
            });
        } else {
            exitClean();
        }
    };

    const handleDeleteEditorFeature = () => {
        if (!editingLayerId) return;
        if (editorMultiSelectedIds.length > 0) {
            editorMultiSelectedIds.forEach((fid) => deleteFeatureFromLayer(editingLayerId, fid));
            setEditorMultiSelectedIds([]);
            setEditorSelectedFeature(null);
            setHasUnsavedEdits(true);
            return;
        }
        if (editorSelectedFeature) {
            editorAdapterRef.current?.deleteActiveFeature();
            setHasUnsavedEdits(true);
        }
    };

    const handleResetEditedLayer = () => {
        if (!editingLayerId || !editSessionSnapshotRef.current) return;
        updateLayerGeojson(editingLayerId, JSON.parse(JSON.stringify(editSessionSnapshotRef.current)));
        editorAdapterRef.current?.clear();
        setEditorSelectedFeature(null);
        setEditorMultiSelectedIds([]);
        setHasUnsavedEdits(false);
    };

    const handleClearEditedLayer = () => {
        if (!editingLayerId) return;
        updateLayerGeojson(editingLayerId, { type: "FeatureCollection", features: [] });
        editorAdapterRef.current?.clear();
        setEditorSelectedFeature(null);
        setEditorMultiSelectedIds([]);
        setHasUnsavedEdits(true);
    };

    const handleOpenEditorProperties = () => {
        if (!editorSelectedFeature || !editingLayer) return;
        const rawFid = editorSelectedFeature.properties?._fid ?? editorSelectedFeature.id;
        const fidNum = rawFid !== undefined && !isNaN(Number(rawFid)) ? Number(rawFid) : undefined;
        setSelectedTempFeature({
            layerId: editingLayer.id,
            layerName: editingLayer.name,
            color: editingLayer.color || "#ef4444",
            featureIndex: fidNum,
            featureId: editorSelectedFeature.id,
            geometry: editorSelectedFeature.geometry,
            properties: editorSelectedFeature.properties || {},
        });
    };

    // 定位到指定入侵斑块
    const flyToPatch = (feat: InvasionPatchFeature) => {
        setSelectedPatchUid(feat.properties.patch_uid);
        if (!map) return;
        try {
            const b = turfBbox(feat as any);
            if (b && b.length === 4) {
                map.fitBounds(
                    [
                        [b[0], b[1]],
                        [b[2], b[3]],
                    ],
                    { padding: 140, maxZoom: 20, duration: 450 },
                );
                return;
            }
        } catch {
            // fallback
        }
        map.flyTo([feat.properties.center_lng, feat.properties.center_lat], 19);
    };

    const returnOverview = useCallback(() => {
        setSelectedPatchUid(null);
        if (map) {
            map.fitBounds(overviewBounds, OVERVIEW_FIT);
        }
    }, [map, overviewBounds]);

    const inferTiff = (row: AssetRow) => {
        const sp = new URLSearchParams({ task_type: "invasion" });
        if (row.source_path) sp.set("input_path", row.source_path);
        if (row.tract_id) sp.set("tract_id", row.tract_id);
        if (row.phase_id) sp.set("phase_id", row.phase_id);
        if (row.tiff_id) sp.set("tiff_id", row.tiff_id);
        navigate(`/tasks?${sp.toString()}`);
    };

    const measure = useMemo(() => computeMeasure(measureMode, measureCoords), [measureCoords, measureMode]);

    return (
        <DockProvider initialDocks={{ tiffTree: "top-left", profile: "bottom-left", measure: "top-right" }}>
            <div style={ROOT}>
                <MapStage center={centerOfBounds(overviewBounds)} zoom={env.overviewZoom} onReady={onReady} />

                {chromeHidden ? (
                    <button
                        type="button"
                        style={RESTORE_TRIGGER}
                        aria-label="恢复面板"
                        onClick={() => setChromeHidden(false)}
                    >
                        <MenuUnfoldOutlined />
                        <span>恢复</span>
                    </button>
                ) : (
                    <div style={HEADER_TITLE_PANEL}>
                        <RadarChartOutlined style={{ fontSize: 16, color: "#f43f5e" }} />
                        <span style={PAGE_HEADER_TITLE}>入侵种监测工作台</span>
                        <Tag color="magenta" style={{ margin: 0, fontSize: 11, lineHeight: "18px", borderRadius: 4 }}>
                            互花米草
                        </Tag>
                    </div>
                )}

                {/* 右上角原生地图工具条 */}
                {!chromeHidden ? (
                    <MapFloatingToolbar
                        basemapId={basemapId}
                        onBasemapChange={setBasemapId}
                        pixelSizeLabel={formatPixelSize(metersPerPixel)}
                        zoomLabel={zoom.toFixed(1)}
                        homeTitle="返回总览"
                        onZoomIn={() => map?.zoomIn()}
                        onZoomOut={() => map?.zoomOut()}
                        onHome={returnOverview}
                        onResetNorth={() => {
                            if (!map) return;
                            map.jumpTo({ ...map.getCamera(), bearing: 0, pitch: 0 });
                        }}
                        extraActions={
                            <>
                                <Tooltip
                                    title={
                                        tempLayersOpen
                                            ? "收起图层"
                                            : tempLayers.length > 0
                                              ? `图层 (${tempLayers.length})`
                                              : "图层"
                                    }
                                >
                                    <Button
                                        type="text"
                                        size="small"
                                        style={tempLayersOpen ? ACTIVE_TOOL_BUTTON : TOOL_BUTTON}
                                        icon={<LayersIcon size={16} color={tempLayersOpen ? "#ffffff" : "currentColor"} />}
                                        onClick={togglePanel}
                                    />
                                </Tooltip>
                                <Tooltip title="测距">
                                    <Button
                                        type="text"
                                        size="small"
                                        style={measureMode === "distance" ? ACTIVE_TOOL_BUTTON : TOOL_BUTTON}
                                        icon={<LineChartOutlined />}
                                        onClick={() => {
                                            setMeasureMode((m) => (m === "distance" ? "idle" : "distance"));
                                            setMeasureCoords([]);
                                        }}
                                    />
                                </Tooltip>
                                <Tooltip title="测面">
                                    <Button
                                        type="text"
                                        size="small"
                                        style={measureMode === "area" ? ACTIVE_TOOL_BUTTON : TOOL_BUTTON}
                                        icon={<BorderOutlined />}
                                        onClick={() => {
                                            setMeasureMode((m) => (m === "area" ? "idle" : "area"));
                                            setMeasureCoords([]);
                                        }}
                                    />
                                </Tooltip>
                                <Tooltip title="隐藏面板">
                                    <Button
                                        type="text"
                                        size="small"
                                        style={TOOL_BUTTON}
                                        icon={<MenuFoldOutlined />}
                                        onClick={() => setChromeHidden(true)}
                                    />
                                </Tooltip>
                            </>
                        }
                    />
                ) : null}

                {/* 浮框 1：影像列表（可拖拽、可折叠、可隐藏） */}
                {!chromeHidden ? (
                    <DraggableDockPanel id="tiffTree">
                        <div style={DOCK_PANEL_CARD}>
                            <div style={PANEL_HEADER_ROW}>
                                <Space size={6}>
                                    <Button
                                        type="text"
                                        size="small"
                                        icon={tiffListCollapsed ? <RightOutlined style={{ fontSize: 11 }} /> : <DownOutlined style={{ fontSize: 11 }} />}
                                        style={ICON_BTN}
                                        onClick={() => setTiffListCollapsed((v) => !v)}
                                    />
                                    <span style={PANEL_TITLE}>影像列表</span>
                                    <Tag style={{ margin: 0, fontSize: 10, lineHeight: "16px", paddingInline: 5 }}>
                                        {invasionTiffs.length}
                                    </Tag>
                                </Space>
                                <Space size={4}>
                                    <Tooltip title="导入TIFF影像">
                                        <Button
                                            size="small"
                                            type="primary"
                                            icon={<PlusOutlined />}
                                            style={{ fontSize: 11, height: 22, paddingInline: 8, borderRadius: 6 }}
                                            onClick={() => setImportTiffOpen(true)}
                                        >
                                        </Button>
                                    </Tooltip>
                                    <Tooltip title="跳转台账">
                                        <Button
                                            size="small"
                                            icon={<TableOutlined />}
                                            style={HEADER_SUB_BTN}
                                            onClick={() => navigate("/ledger?q=入侵种")}
                                        >
                                        </Button>
                                    </Tooltip>
                                    <Tooltip title="刷新">
                                        <Button
                                            type="text"
                                            size="small"
                                            icon={<ReloadOutlined style={{ fontSize: 12 }} />}
                                            style={ICON_BTN}
                                            onClick={() => {
                                                assetsQuery.refetch();
                                                patchesQuery.refetch();
                                            }}
                                        />
                                    </Tooltip>
                                </Space>
                            </div>

                            {!tiffListCollapsed ? (
                                <div style={{ marginTop: 8 }}>
                                    {assetsQuery.isLoading ? (
                                        <div style={{ padding: 16, textAlign: "center" }}>
                                            <Spin size="small" />
                                        </div>
                                    ) : invasionTiffs.length === 0 ? (
                                        <Empty
                                            image={Empty.PRESENTED_IMAGE_SIMPLE}
                                            style={{ margin: "12px 0" }}
                                            description={
                                                <span style={{ fontSize: 11, color: "var(--glass-muted)" }}>
                                                    暂无入侵监测影像，点击「添加」导入
                                                </span>
                                            }
                                        />
                                    ) : (
                                        <div style={TIFF_LIST_SCROLL} className="custom-glass-scroll">
                                            {invasionTiffs.map((row) => {
                                                const k = tiffKey(row);
                                                const checked = checkedKeys.includes(k);
                                                const isCurrent = activeTiffRow && tiffKey(activeTiffRow) === k;
                                                const patchCount = row.invasion_patch_count ?? 0;
                                                return (
                                                    <div
                                                        key={k}
                                                        style={{
                                                            ...TIFF_ROW_CARD,
                                                            borderColor: isCurrent ? "#f43f5e" : "var(--glass-border)",
                                                            background: isCurrent
                                                                ? "rgba(244, 63, 94, 0.12)"
                                                                : "rgba(255, 255, 255, 0.03)",
                                                        }}
                                                    >
                                                        <Checkbox
                                                            checked={checked}
                                                            onChange={(e) => {
                                                                const nextChecked = e.target.checked;
                                                                setCheckedKeys((prev) =>
                                                                    nextChecked
                                                                        ? [...prev, k]
                                                                        : prev.filter((item) => item !== k),
                                                                );
                                                            }}
                                                        />
                                                        <div
                                                            style={TIFF_ROW_MAIN}
                                                            onClick={() => focusTiff(row)}
                                                            title={`${row.city || ""}${row.county || ""} · ${row.tract_id || ""} · ${row.phase_id || ""} · ${row.image_name || row.tiff_id}`}
                                                        >
                                                            <div style={TIFF_NAME_TEXT}>
                                                                {row.image_name || row.tiff_id}
                                                            </div>
                                                            <div style={TIFF_SUB_TEXT}>
                                                                <span style={TIFF_SUB_LEFT}>
                                                                    {[`${row.city || ""}${row.county || ""}`, row.tract_id, row.phase_id]
                                                                        .filter(Boolean)
                                                                        .join(" · ")}
                                                                </span>
                                                                {patchCount > 0 ? (
                                                                    <span style={{ color: "#fda4af", flexShrink: 0 }}>{patchCount} 斑块</span>
                                                                ) : (
                                                                    <span style={{ flexShrink: 0 }}>未检出</span>
                                                                )}
                                                            </div>
                                                        </div>
                                                        <Space size={2}>
                                                            <Tooltip title="推理">
                                                                <Button
                                                                    type="text"
                                                                    size="small"
                                                                    icon={<ThunderboltOutlined style={{ fontSize: 12, color: "#38bdf8" }} />}
                                                                    style={ROW_ACTION_BTN}
                                                                    onClick={() => inferTiff(row)}
                                                                />
                                                            </Tooltip>
                                                            <Tooltip title="定位">
                                                                <Button
                                                                    type="text"
                                                                    size="small"
                                                                    icon={<AimOutlined style={{ fontSize: 12 }} />}
                                                                    style={ROW_ACTION_BTN}
                                                                    onClick={() => focusTiff(row)}
                                                                />
                                                            </Tooltip>
                                                        </Space>
                                                    </div>
                                                );
                                            })}
                                        </div>
                                    )}
                                </div>
                            ) : null}
                        </div>
                    </DraggableDockPanel>
                ) : null}

                {/* 浮框 2：监测概况与斑块明细（可拖拽、可折叠、可隐藏） */}
                {!chromeHidden ? (
                    <DraggableDockPanel id="profile">
                        <div style={DOCK_PANEL_CARD}>
                            <div style={PANEL_HEADER_ROW}>
                                <Space size={6}>
                                    <Button
                                        type="text"
                                        size="small"
                                        icon={profileCollapsed ? <RightOutlined style={{ fontSize: 11 }} /> : <DownOutlined style={{ fontSize: 11 }} />}
                                        style={ICON_BTN}
                                        onClick={() => setProfileCollapsed((v) => !v)}
                                    />
                                    <span style={PANEL_TITLE}>监测概况</span>
                                </Space>
                                <Checkbox
                                    checked={showPatches}
                                    onChange={(e) => {
                                        setShowPatches(e.target.checked);
                                        toggleLayerVisibility(BUSINESS_EDIT_LAYER_ID, e.target.checked);
                                    }}
                                    style={{ fontSize: 11, color: "var(--glass-muted)" }}
                                >
                                    <span style={{ fontSize: 11, color: "var(--glass-text)" }}>斑块图层</span>
                                </Checkbox>
                            </div>

                            {!profileCollapsed ? (
                                <div style={{ marginTop: 8, display: "flex", flexDirection: "column", gap: 8 }}>
                                    {/* 核心面积与斑块数 */}
                                    <div style={KPI_GRID}>
                                        <div style={KPI_CARD}>
                                            <span style={KPI_LABEL}>斑块面积 (hm²)</span>
                                            <strong style={{ ...KPI_VALUE, color: "#f43f5e" }}>
                                                {summary.totalAreaHm2.toFixed(4)}
                                            </strong>
                                            <span style={KPI_SUB}>{summary.totalAreaM2.toFixed(1)} m²</span>
                                        </div>
                                        <div style={KPI_CARD}>
                                            <span style={KPI_LABEL}>斑块数量</span>
                                            <strong style={KPI_VALUE}>{summary.patchCount}</strong>
                                            <span style={KPI_SUB}>当前筛选 {filteredFeatures.length} 块</span>
                                        </div>
                                    </div>

                                    {/* 风险等级筛选 */}
                                    <div style={RISK_GRID}>
                                        {(["high", "medium", "low"] as InvasionRiskLevel[]).map((lvl) => {
                                            const meta = RISK_META[lvl];
                                            const count =
                                                lvl === "high"
                                                    ? summary.highCount
                                                    : lvl === "medium"
                                                      ? summary.mediumCount
                                                      : summary.lowCount;
                                            const areaM2 =
                                                lvl === "high"
                                                    ? summary.highAreaM2
                                                    : lvl === "medium"
                                                      ? summary.mediumAreaM2
                                                      : summary.lowAreaM2;
                                            const active = riskFilter === lvl;
                                            return (
                                                <div
                                                    key={lvl}
                                                    onClick={() => setRiskFilter((prev) => (prev === lvl ? "all" : lvl))}
                                                    style={{
                                                        ...RISK_CARD,
                                                        borderColor: active ? meta.color : "var(--glass-border)",
                                                        background: active ? `${meta.color}28` : "rgba(255,255,255,0.03)",
                                                    }}
                                                    title={meta.desc}
                                                >
                                                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                                                        <span style={{ fontSize: 11, fontWeight: 700, color: meta.color }}>
                                                            {meta.label}
                                                        </span>
                                                        <span style={{ fontSize: 12, fontWeight: 800, color: "var(--glass-text)" }}>
                                                            {count}
                                                        </span>
                                                    </div>
                                                    <div style={{ fontSize: 10, color: "var(--glass-muted)", marginTop: 2 }}>
                                                        {(areaM2 / 10000).toFixed(3)} hm²
                                                    </div>
                                                </div>
                                            );
                                        })}
                                    </div>

                                    {/* 斑块明细搜索与列表 */}
                                    <div style={{ display: "flex", gap: 6 }}>
                                        <Input
                                            size="small"
                                            allowClear
                                            prefix={<SearchOutlined style={{ color: "var(--glass-muted)" }} />}
                                            placeholder="搜索 #ID..."
                                            value={patchSearch}
                                            onChange={(e) => setPatchSearch(e.target.value)}
                                            style={{ flex: 1 }}
                                        />
                                        <Select
                                            size="small"
                                            value={sortField}
                                            onChange={setSortField}
                                            style={{ width: 108 }}
                                            options={[
                                                { value: "area_desc", label: "面积降序" },
                                                { value: "area_asc", label: "面积升序" },
                                                { value: "lsi_desc", label: "LSI降序" },
                                                { value: "conf_desc", label: "置信度" },
                                            ]}
                                        />
                                    </div>

                                    {patchesQuery.isLoading ? (
                                        <div style={{ padding: 16, textAlign: "center" }}>
                                            <Spin size="small" />
                                        </div>
                                    ) : filteredFeatures.length === 0 ? (
                                        <Empty
                                            image={Empty.PRESENTED_IMAGE_SIMPLE}
                                            style={{ margin: "8px 0" }}
                                            description={
                                                <span style={{ fontSize: 11, color: "var(--glass-muted)" }}>
                                                    暂无斑块
                                                </span>
                                            }
                                        />
                                    ) : (
                                        <div style={PATCH_LIST_SCROLL} className="custom-glass-scroll">
                                            {filteredFeatures.map((feat) => {
                                                const p = feat.properties;
                                                const risk = RISK_META[p.risk_level] || RISK_META.low;
                                                const isSelected = selectedPatchUid === p.patch_uid;
                                                return (
                                                    <div
                                                        key={p.patch_uid}
                                                        onClick={() => flyToPatch(feat)}
                                                        style={{
                                                            ...PATCH_ITEM_CARD,
                                                            borderColor: isSelected ? "#00f5d4" : "var(--glass-border)",
                                                            background: isSelected
                                                                ? "rgba(0, 245, 212, 0.12)"
                                                                : "rgba(255, 255, 255, 0.03)",
                                                        }}
                                                    >
                                                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                                                            <Space size={6}>
                                                                <span style={{ fontWeight: 700, fontSize: 12, color: "var(--glass-text)" }}>
                                                                    #{p.patch_id}
                                                                </span>
                                                                <Tag color={risk.tagColor} style={{ margin: 0, fontSize: 10, lineHeight: "16px" }}>
                                                                    {risk.label}
                                                                </Tag>
                                                            </Space>
                                                            <span style={{ fontSize: 11, fontWeight: 600, color: "var(--glass-text)" }}>
                                                                {p.area_m2.toFixed(1)} m²
                                                            </span>
                                                        </div>
                                                        <div style={PATCH_METRICS_ROW}>
                                                            <span>{p.area_hm2.toFixed(4)} hm²</span>
                                                            <span>LSI {p.shape_index.toFixed(2)}</span>
                                                            <span>{(p.confidence * 100).toFixed(0)}%</span>
                                                        </div>
                                                    </div>
                                                );
                                            })}
                                        </div>
                                    )}
                                </div>
                            ) : null}
                        </div>
                    </DraggableDockPanel>
                ) : null}

                {/* 地图悬停斑块浮窗 */}
                {!chromeHidden && hoveredPatch ? (
                    <MapGlassPanel
                        blur={20}
                        style={{
                            position: "fixed",
                            left: Math.min(hoveredPatch.x + 16, window.innerWidth - 210),
                            top: Math.max(16, hoveredPatch.y - 90),
                            pointerEvents: "none",
                            zIndex: 2000,
                            width: 195,
                            background: "var(--glass-bg-strong)",
                            border: "1px solid var(--glass-border)",
                            borderRadius: 12,
                        }}
                        bodyStyle={{ padding: "8px 12px" }}
                    >
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 4 }}>
                            <strong style={{ color: "#f43f5e", fontSize: 12 }}>
                                #{hoveredPatch.feature.properties.patch_id}
                            </strong>
                            <Tag
                                color={RISK_META[hoveredPatch.feature.properties.risk_level]?.tagColor || "gold"}
                                style={{ margin: 0, fontSize: 10 }}
                            >
                                {RISK_META[hoveredPatch.feature.properties.risk_level]?.label || "轻度"}
                            </Tag>
                        </div>
                        <div style={{ fontSize: 11, color: "var(--glass-text)", display: "grid", gap: 2 }}>
                            <div>
                                面积: <strong>{hoveredPatch.feature.properties.area_m2.toFixed(1)} m²</strong> ({hoveredPatch.feature.properties.area_hm2.toFixed(4)} hm²)
                            </div>
                            <div>
                                周长: {hoveredPatch.feature.properties.perimeter_m.toFixed(1)} m · LSI: {hoveredPatch.feature.properties.shape_index.toFixed(2)}
                            </div>
                        </div>
                    </MapGlassPanel>
                ) : null}

                {/* 右上角「图层」面板（统一承载矢量导入导出、符号化、属性表与几何编辑） */}
                {!chromeHidden && tempLayersOpen ? (
                    <TemporaryLayersPanel
                        layers={tempLayers}
                        onToggleVisibility={(id, vis) => {
                            toggleLayerVisibility(id, vis);
                            if (id === BUSINESS_EDIT_LAYER_ID) {
                                setShowPatches(vis);
                            }
                        }}
                        onChangeColor={changeLayerColor}
                        onUpdateSymbology={updateLayerSymbology}
                        onRenameLayer={renameLayer}
                        onReorderLayers={reorderLayers}
                        onOpenAttributeTable={(id) => setActiveTableLayerId(id)}
                        onToggleEdit={(id) => setEditingLayerId(editingLayerId === id ? null : id)}
                        editingLayerId={editingLayerId}
                        onRemoveLayer={removeLayer}
                        onClearAll={clearAllLayers}
                        onZoomToLayer={(layer) => {
                            if (layer.bbox && layer.bbox.length === 4) {
                                map?.fitBounds(
                                    [
                                        [layer.bbox[0], layer.bbox[1]],
                                        [layer.bbox[2], layer.bbox[3]],
                                    ],
                                    40,
                                );
                            }
                        }}
                        onAddLayer={(newLayer) => {
                            addLayer(newLayer);
                            if (newLayer.bbox && newLayer.bbox.length === 4) {
                                map?.fitBounds(
                                    [
                                        [newLayer.bbox[0], newLayer.bbox[1]],
                                        [newLayer.bbox[2], newLayer.bbox[3]],
                                    ],
                                    40,
                                );
                            }
                        }}
                        onClose={() => setTempLayersOpen(false)}
                    />
                ) : null}

                {/* 选中要素属性气泡 */}
                {!chromeHidden && selectedTempFeature ? (
                    <SelectedFeaturePopup
                        feature={selectedTempFeature}
                        map={map}
                        onClose={() => setSelectedTempFeature(null)}
                        onEnterEdit={(layerId) => {
                            setSelectedTempFeature(null);
                            setEditingLayerId(layerId);
                        }}
                        onOpenAttributeTable={(layerId) => {
                            setActiveTableLayerId(layerId);
                        }}
                        onUpdateProperties={(newProps) => {
                            if (selectedTempFeature.layerId) {
                                updateFeatureProperties(
                                    selectedTempFeature.layerId,
                                    selectedTempFeature.featureIndex ?? selectedTempFeature.featureId ?? 0,
                                    newProps,
                                );
                            }
                        }}
                    />
                ) : null}

                {/* 矢量图斑几何编辑顶部工具条 */}
                {editingLayerId && editingLayer ? (
                    <VectorLayerEditorBar
                        layerName={editingLayer.name}
                        activeMode={editorMode}
                        selectedCount={
                            editorMultiSelectedIds.length > 0
                                ? editorMultiSelectedIds.length
                                : editorSelectedFeature
                                  ? 1
                                  : 0
                        }
                        hasSelectedFeature={Boolean(editorSelectedFeature) || editorMultiSelectedIds.length > 0}
                        onEditProperties={handleOpenEditorProperties}
                        onDeleteSelectedFeature={handleDeleteEditorFeature}
                        onModeChange={(m) => {
                            setEditorMode(m);
                            editorAdapterRef.current?.setMode(m);
                        }}
                        onUndo={() => editorAdapterRef.current?.undo()}
                        onRedo={() => editorAdapterRef.current?.redo()}
                        onReset={handleResetEditedLayer}
                        onClear={handleClearEditedLayer}
                        onSave={handleSaveEditedLayer}
                        onCancel={handleCancelEditedLayer}
                        style={{ left: chromeHidden ? 20 : 330, top: 16 }}
                    />
                ) : null}

                {/* 底部 GIS 属性表抽屉 */}
                {activeTableLayerId ? (
                    <AttributeTableDrawer
                        open={Boolean(activeTableLayerId)}
                        layer={activeTableLayer}
                        onClose={() => {
                            setActiveTableLayerId(null);
                            setTableSelectedFeatureIndexes([]);
                            map?.removeLayer("temp_feature_highlight");
                        }}
                        onZoomToFeature={(feat) => {
                            if (!map || !feat) return;
                            try {
                                const b = turfBbox(feat);
                                if (b && b.length === 4) {
                                    map.fitBounds(
                                        [
                                            [b[0], b[1]],
                                            [b[2], b[3]],
                                        ],
                                        80,
                                    );
                                }
                            } catch {
                                // ignore
                            }
                        }}
                        onMultiSelectionChange={setTableSelectedFeatureIndexes}
                        selectedFeatureIndex={
                            selectedTempFeature?.layerId === activeTableLayerId
                                ? selectedTempFeature.featureIndex ?? null
                                : null
                        }
                        onSelectFeatureIndex={(idx) => {
                            if (idx == null || !activeTableLayer?.geojson) {
                                setSelectedTempFeature(null);
                                return;
                            }
                            const rawList = Array.isArray(activeTableLayer.geojson.features)
                                ? activeTableLayer.geojson.features
                                : [];
                            const feat = rawList[idx];
                            if (!feat) return;
                            setSelectedTempFeature({
                                layerId: activeTableLayer.id,
                                layerName: activeTableLayer.name,
                                color: activeTableLayer.color,
                                featureIndex: idx,
                                featureId: feat.id,
                                geometry: feat.geometry,
                                properties: feat.properties || {},
                                lngLat: [0, 0],
                                x: window.innerWidth / 2,
                                y: window.innerHeight / 2,
                            });
                        }}
                        onUpdateFeatureProperties={(featIdx, newProps) => {
                            if (activeTableLayerId) {
                                updateFeatureProperties(activeTableLayerId, featIdx, newProps);
                                if (activeTableLayerId === BUSINESS_EDIT_LAYER_ID && activeTiffRow?.tract_phase_pk) {
                                    const updatedLayer = useTempLayersStore
                                        .getState()
                                        .layers.find((l) => l.id === BUSINESS_EDIT_LAYER_ID);
                                    if (updatedLayer?.geojson?.features) {
                                        savePatchesMutation.mutate({
                                            tract_phase_pk: activeTiffRow.tract_phase_pk,
                                            tiff_id: activeTiffRow.tiff_id || null,
                                            mode: "replace",
                                            geojson: {
                                                type: "FeatureCollection",
                                                features: updatedLayer.geojson.features,
                                            },
                                        });
                                    }
                                }
                            }
                        }}
                        onDeleteFeatures={(indexes) => {
                            if (!activeTableLayerId || !activeTableLayer?.geojson) return;
                            const currentList = Array.isArray(activeTableLayer.geojson.features)
                                ? activeTableLayer.geojson.features
                                : [];
                            const indexSet = new Set(indexes);
                            const remaining = currentList
                                .filter((_: any, idx: number) => !indexSet.has(idx))
                                .map((f: any, idx: number) => ({
                                    ...f,
                                    id: idx,
                                    properties: { ...(f.properties || {}), _fid: idx },
                                }));
                            const nextGeo = { ...activeTableLayer.geojson, features: remaining };
                            updateLayerGeojson(activeTableLayerId, nextGeo);
                            if (activeTableLayerId === BUSINESS_EDIT_LAYER_ID && activeTiffRow?.tract_phase_pk) {
                                savePatchesMutation.mutate({
                                    tract_phase_pk: activeTiffRow.tract_phase_pk,
                                    tiff_id: activeTiffRow.tiff_id || null,
                                    mode: "replace",
                                    geojson: {
                                        type: "FeatureCollection",
                                        features: remaining,
                                    },
                                });
                            }
                        }}
                    />
                ) : null}

                {/* 量算读数面板 */}
                {!chromeHidden && measureMode !== "idle" ? (
                    <DraggableDockPanel id="measure">
                        <div style={MEASURE_READOUT}>
                            <Text style={{ fontWeight: 700, color: "var(--glass-text)" }}>
                                {measureMode === "distance" ? formatLength(measure.length) : formatArea(measure.area)}
                            </Text>
                            <Text style={{ fontSize: 11, color: "var(--glass-muted)" }}>
                                {measure.points} 点{measureMode === "area" ? " · 周长 " + formatLength(measure.length) : ""}
                            </Text>
                            <Button size="small" onClick={() => setMeasureCoords([])} disabled={measure.points === 0}>
                                清除
                            </Button>
                        </div>
                    </DraggableDockPanel>
                ) : null}

                {/* 复用台账页的「导入TIFF」弹窗，默认附带「入侵种」标签，确认后留在当前工作台并刷新列表 */}
                <ImportTiffModal
                    open={importTiffOpen}
                    onClose={() => setImportTiffOpen(false)}
                    defaultTags={["入侵种"]}
                    onSuccess={(newRows) => {
                        assetsQuery.refetch();
                        tiffsQuery.refetch();
                        const added = (newRows || []).filter((r) => r.tiff_id && r.phase_id && isInvasionRow(r));
                        if (added.length > 0) {
                            setCheckedKeys((prev) => Array.from(new Set([...prev, ...added.map(tiffKey)])));
                        }
                    }}
                />
            </div>
        </DockProvider>
    );
}

const ROOT: CSSProperties = { position: "relative", flex: 1, minHeight: 0, overflow: "hidden" };

const GLASS: CSSProperties = {
    background: "var(--glass-bg)",
    border: "1px solid var(--glass-border)",
    boxShadow: "var(--glass-shadow), var(--glass-inner)",
    backdropFilter: "blur(22px) saturate(185%) contrast(102%)",
    WebkitBackdropFilter: "blur(22px) saturate(185%) contrast(102%)",
};

const DOCK_PANEL_CARD: CSSProperties = {
    ...GLASS,
    width: 300,
    borderRadius: 16,
    padding: "10px 12px",
    color: "var(--glass-text)",
};

const HEADER_TITLE_PANEL: CSSProperties = {
    ...GLASS,
    position: "absolute",
    top: 12,
    left: 16,
    zIndex: 8,
    height: 42,
    borderRadius: 15,
    padding: "0 14px",
    display: "flex",
    alignItems: "center",
    gap: 8,
    pointerEvents: "auto",
};

const PAGE_HEADER_TITLE: CSSProperties = {
    fontSize: 24,
    fontWeight: 700,
    color: "var(--glass-text)",
    letterSpacing: "0.2px",
};

const PANEL_HEADER_ROW: CSSProperties = {
    display: "flex",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 6,
};

const PANEL_TITLE: CSSProperties = {
    fontSize: 13,
    fontWeight: 700,
    color: "var(--glass-text)",
};

const ICON_BTN: CSSProperties = {
    color: "var(--glass-muted)",
    width: 22,
    height: 22,
    padding: 0,
};

const HEADER_SUB_BTN: CSSProperties = {
    fontSize: 11,
    height: 22,
    paddingInline: 8,
    borderRadius: 6,
    background: "var(--glass-chip)",
    borderColor: "var(--glass-border)",
    color: "var(--glass-text)",
};

const TIFF_LIST_SCROLL: CSSProperties = {
    display: "flex",
    flexDirection: "column",
    gap: 6,
    maxHeight: 240,
    overflowY: "auto",
    paddingRight: 2,
};

const TIFF_ROW_CARD: CSSProperties = {
    border: "1px solid var(--glass-border)",
    borderRadius: 10,
    padding: "6px 8px",
    display: "flex",
    alignItems: "center",
    gap: 8,
    transition: "all 0.15s ease",
};

const TIFF_ROW_MAIN: CSSProperties = {
    flex: 1,
    minWidth: 0,
    cursor: "pointer",
};

const TIFF_NAME_TEXT: CSSProperties = {
    fontSize: 12,
    fontWeight: 600,
    color: "var(--glass-text)",
    overflow: "hidden",
    textOverflow: "ellipsis",
    whiteSpace: "nowrap",
};

const TIFF_SUB_TEXT: CSSProperties = {
    display: "flex",
    justifyContent: "space-between",
    fontSize: 10,
    color: "var(--glass-muted)",
    marginTop: 1,
};

const TIFF_SUB_LEFT: CSSProperties = {
    flex: 1,
    minWidth: 0,
    marginRight: 6,
    overflow: "hidden",
    textOverflow: "ellipsis",
    whiteSpace: "nowrap",
};

const ROW_ACTION_BTN: CSSProperties = {
    width: 22,
    height: 22,
    padding: 0,
    color: "var(--glass-text)",
};

const KPI_GRID: CSSProperties = {
    display: "grid",
    gridTemplateColumns: "1fr 1fr",
    gap: 8,
};

const KPI_CARD: CSSProperties = {
    border: "1px solid var(--glass-border)",
    borderRadius: 10,
    padding: "6px 10px",
    background: "rgba(255, 255, 255, 0.03)",
    display: "flex",
    flexDirection: "column",
    gap: 1,
};

const KPI_LABEL: CSSProperties = {
    fontSize: 11,
    color: "var(--glass-muted)",
};

const KPI_VALUE: CSSProperties = {
    fontSize: 17,
    fontWeight: 800,
    fontVariantNumeric: "tabular-nums",
    lineHeight: 1.2,
    color: "var(--glass-text)",
};

const KPI_SUB: CSSProperties = {
    fontSize: 10,
    color: "var(--glass-muted)",
    fontVariantNumeric: "tabular-nums",
};

const RISK_GRID: CSSProperties = {
    display: "grid",
    gridTemplateColumns: "repeat(3, 1fr)",
    gap: 6,
};

const RISK_CARD: CSSProperties = {
    border: "1px solid var(--glass-border)",
    borderRadius: 8,
    padding: "5px 7px",
    cursor: "pointer",
    transition: "all 0.15s ease",
};

const PATCH_LIST_SCROLL: CSSProperties = {
    maxHeight: 210,
    overflowY: "auto",
    display: "flex",
    flexDirection: "column",
    gap: 5,
    paddingRight: 2,
};

const PATCH_ITEM_CARD: CSSProperties = {
    border: "1px solid var(--glass-border)",
    borderRadius: 8,
    padding: "6px 8px",
    cursor: "pointer",
    transition: "all 0.15s ease",
};

const PATCH_METRICS_ROW: CSSProperties = {
    display: "flex",
    justifyContent: "space-between",
    fontSize: 10,
    color: "var(--glass-muted)",
    marginTop: 2,
    fontVariantNumeric: "tabular-nums",
};

const TOOL_BUTTON: CSSProperties = {
    width: 30,
    height: 30,
    borderRadius: 15,
    color: "var(--glass-text)",
    display: "inline-flex",
    alignItems: "center",
    justifyContent: "center",
};

const ACTIVE_TOOL_BUTTON: CSSProperties = {
    ...TOOL_BUTTON,
    background: "#f43f5e",
    color: "#ffffff",
};

const RESTORE_TRIGGER: CSSProperties = {
    ...GLASS,
    position: "absolute",
    top: 16,
    right: 16,
    zIndex: 10,
    height: 36,
    padding: "0 14px",
    borderRadius: 18,
    color: "var(--glass-text)",
    display: "inline-flex",
    alignItems: "center",
    gap: 6,
    cursor: "pointer",
    fontSize: 12,
    fontWeight: 600,
};

const MEASURE_READOUT: CSSProperties = {
    ...GLASS,
    borderRadius: 16,
    padding: "8px 14px",
    display: "flex",
    alignItems: "center",
    gap: 10,
};
