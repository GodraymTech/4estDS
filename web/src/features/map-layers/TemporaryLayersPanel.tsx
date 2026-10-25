import { useState, useEffect } from "react";
import {
  Button,
  Checkbox,
  Empty,
  Input,
  Modal,
  Radio,
  Select,
  Space,
  Spin,
  Tag,
  Tooltip,
  Typography,
  Upload,
  Dropdown,
  ColorPicker,
  Popconfirm,
  message,
} from "antd";
import type { MenuProps } from "antd";
import {
  AimOutlined,
  ClearOutlined,
  CloseOutlined,
  CheckOutlined,
  FolderOpenOutlined,
  InboxOutlined,
  PlusOutlined,
  DeleteOutlined,
  UploadOutlined,
  BgColorsOutlined,
  TableOutlined,
  EditOutlined,
  DownloadOutlined,
  CloudUploadOutlined,
  MoreOutlined,
  DownOutlined,
  UpOutlined,
  DatabaseOutlined,
} from "@ant-design/icons";
import type { CSSProperties } from "react";
import {
  endpoints,
  type ParsedVectorLayerOut,
  type TempMapLayer,
  type LayerSymbology,
  type CustomVectorLayerItem,
} from "../../shared/api";
import { ServerFileBrowserModal } from "../../shared/ui/ServerFileBrowserModal";
import { normalizeUserPath } from "../../shared/lib/platform";
import { GIS_PALETTE } from "./symbologyHelper";
import { LayerSymbologyModal } from "./LayerSymbologyModal";
import { exportGeoJsonFile, exportShapefileZipFile } from "./exportHelper";
import { VectorIngestModal } from "./VectorIngestModal";

export const LayersIcon = ({ size = 15, color = "#38bdf8" }: { size?: number; color?: string }) => (
  <span role="img" aria-label="layers" className="anticon" style={{ display: "inline-flex", alignItems: "center" }}>
    <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke={color} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <polygon points="12 2 2 7 12 12 22 7 12 2" />
      <polyline points="2 17 12 22 22 17" />
      <polyline points="2 12 12 17 22 12" />
    </svg>
  </span>
);

const { Text } = Typography;

export { GIS_PALETTE };

interface TemporaryLayersPanelProps {
  layers: TempMapLayer[];
  onToggleVisibility: (id: string, visible: boolean) => void;
  onChangeColor: (id: string, color: string) => void;
  onUpdateSymbology?: (id: string, symbology: LayerSymbology) => void;
  onOpenAttributeTable?: (id: string) => void;
  onToggleEdit?: (id: string) => void;
  editingLayerId?: string | null;
  onRenameLayer?: (id: string, newName: string) => void;
  onReorderLayers?: (fromIndex: number, toIndex: number) => void;
  onRemoveLayer: (id: string) => void;
  onClearAll: () => void;
  onZoomToLayer: (layer: TempMapLayer) => void;
  onAddLayer: (layer: TempMapLayer) => void;
  onExportShapefile?: (layer: TempMapLayer) => void;
  onIngestLayer?: (layer: TempMapLayer) => void;
  onClose: () => void;
}

export function TemporaryLayersPanel({
  layers,
  onToggleVisibility,
  onChangeColor,
  onUpdateSymbology,
  onOpenAttributeTable,
  onToggleEdit,
  editingLayerId,
  onRenameLayer,
  onReorderLayers,
  onRemoveLayer,
  onClearAll,
  onZoomToLayer,
  onAddLayer,
  onExportShapefile,
  onIngestLayer,
  onClose,
}: TemporaryLayersPanelProps) {
  const [importModalOpen, setImportModalOpen] = useState(false);
  const [symbologyTargetLayer, setSymbologyTargetLayer] = useState<TempMapLayer | null>(null);
  const [ingestTargetLayer, setIngestTargetLayer] = useState<TempMapLayer | null>(null);

  return (
    <div style={PANEL_CONTAINER}>
      {/* 顶部标题栏 */}
      <div style={HEADER_ROW}>
        <Space size={6} style={{ display: "flex", alignItems: "center" }}>
          <LayersIcon size={15} color="#38bdf8" />
          <span style={HEADER_TITLE}>图层</span>
          <Tag
            color="processing"
            style={{
              margin: 0,
              padding: "0 5px",
              height: 18,
              lineHeight: "18px",
              fontSize: 11,
              borderRadius: 9,
            }}
          >
            {layers.length}
          </Tag>
        </Space>
        <Space size={2}>
          {layers.length > 0 && (
            <Tooltip title="删除所有图层" placement="bottom">
              <Button
                type="text"
                size="small"
                icon={<ClearOutlined />}
                style={ICON_BTN}
                onClick={onClearAll}
              />
            </Tooltip>
          )}
          <Tooltip title="收起面板" placement="bottom">
            <Button
              type="text"
              size="small"
              icon={<CloseOutlined />}
              style={ICON_BTN}
              onClick={onClose}
            />
          </Tooltip>
        </Space>
      </div>

      {/* 图层列表区域 */}
      <div style={LAYER_LIST}>
        {layers.length === 0 ? (
          <div style={EMPTY_CONTAINER}>
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={
                <span style={{ fontSize: 12, color: "var(--glass-muted, #94a3b8)" }}>
                  支持 Shapefile .zip、.geojson、.gpkg、.kml、.kmz、.fgb ...
                </span>
              }
            />
          </div>
        ) : (
          layers.map((layer, index) => (
            <LayerItemRow
              key={layer.id}
              layer={layer}
              index={index}
              totalLayers={layers.length}
              onToggleVisibility={onToggleVisibility}
              onChangeColor={onChangeColor}
              onRenameLayer={onRenameLayer}
              onMoveUp={
                index > 0 && onReorderLayers
                  ? () => onReorderLayers(index, index - 1)
                  : undefined
              }
              onMoveDown={
                index < layers.length - 1 && onReorderLayers
                  ? () => onReorderLayers(index, index + 1)
                  : undefined
              }
              onOpenSymbology={() => setSymbologyTargetLayer(layer)}
              onOpenAttributeTable={onOpenAttributeTable}
              onToggleEdit={onToggleEdit}
              isEditing={editingLayerId === layer.id}
              onRemoveLayer={onRemoveLayer}
              onZoomToLayer={onZoomToLayer}
              onExportGeoJson={() => {
                exportGeoJsonFile(layer);
                message.success(`已导出 ${layer.name}.geojson`);
              }}
              onExportShapefile={async () => {
                if (onExportShapefile) {
                  onExportShapefile(layer);
                  return;
                }
                try {
                  message.loading({ content: `正在服务端打包 Shapefile (${layer.name})...`, key: `shp_${layer.id}` });
                  await exportShapefileZipFile(layer);
                  message.success({ content: `已成功导出 ${layer.name}.zip`, key: `shp_${layer.id}` });
                } catch (err: any) {
                  message.error({ content: err.message || "导出 Shapefile 失败", key: `shp_${layer.id}` });
                }
              }}
              onIngestLayer={() => {
                if (onIngestLayer) {
                  onIngestLayer(layer);
                } else {
                  setIngestTargetLayer(layer);
                }
              }}
            />
          ))
        )}
      </div>

      {/* 底部按钮栏 */}
      <div style={FOOTER_ROW}>
        <Button
          type="primary"
          icon={<PlusOutlined />}
          size="small"
          style={ADD_BUTTON}
          onClick={() => setImportModalOpen(true)}
        >
          导入矢量文件
        </Button>
      </div>

      {/* 导入模态框 */}
      {importModalOpen && (
        <ImportLayerModal
          open={importModalOpen}
          currentLayers={layers}
          onFocusLayer={onZoomToLayer}
          onToggleVisible={(id) => onToggleVisibility(id, true)}
          existingColors={layers.map((l) => l.color)}
          onClose={() => setImportModalOpen(false)}
          onSuccess={(newLayer) => {
            onAddLayer(newLayer);
            setImportModalOpen(false);
          }}
        />
      )}

      {/* 符号化配置弹窗 */}
      {symbologyTargetLayer && (
        <LayerSymbologyModal
          open={Boolean(symbologyTargetLayer)}
          layer={symbologyTargetLayer}
          onClose={() => setSymbologyTargetLayer(null)}
          onApply={(newSym) => {
            onUpdateSymbology?.(symbologyTargetLayer.id, newSym);
            setSymbologyTargetLayer(null);
            message.success("已更新图层符号化样式");
          }}
        />
      )}

      {/* 业务沉淀向导弹窗 */}
      {ingestTargetLayer && (
        <VectorIngestModal
          open={Boolean(ingestTargetLayer)}
          layer={ingestTargetLayer}
          onClose={() => setIngestTargetLayer(null)}
          onSuccess={() => {
            setIngestTargetLayer(null);
          }}
        />
      )}
    </div>
  );
}

function LayerItemRow({
  layer,
  index: _index,
  totalLayers: _totalLayers,
  onToggleVisibility,
  onChangeColor,
  onRenameLayer,
  onMoveUp,
  onMoveDown,
  onOpenSymbology,
  onOpenAttributeTable,
  onToggleEdit,
  isEditing,
  onRemoveLayer,
  onZoomToLayer,
  onExportGeoJson,
  onExportShapefile,
  onIngestLayer,
}: {
  layer: TempMapLayer;
  index: number;
  totalLayers: number;
  onToggleVisibility: (id: string, visible: boolean) => void;
  onChangeColor: (id: string, color: string) => void;
  onRenameLayer?: (id: string, newName: string) => void;
  onMoveUp?: () => void;
  onMoveDown?: () => void;
  onOpenSymbology: () => void;
  onOpenAttributeTable?: (id: string) => void;
  onToggleEdit?: (id: string) => void;
  isEditing?: boolean;
  onRemoveLayer: (id: string) => void;
  onZoomToLayer: (layer: TempMapLayer) => void;
  onExportGeoJson: () => void;
  onExportShapefile: () => void;
  onIngestLayer: () => void;
}) {
  const [legendOpen, setLegendOpen] = useState(false);
  const [isRenaming, setIsRenaming] = useState(false);
  const [editingName, setEditingName] = useState(layer.name);

  const handleSaveRename = () => {
    const trimmed = editingName.trim();
    if (!trimmed) {
      message.warning("图层名称不能为空");
      return;
    }
    onRenameLayer?.(layer.id, trimmed);
    setIsRenaming(false);
    message.success(`图层已重命名为 [${trimmed}]`);
  };

  const geomLabel = (layer.geometryTypes || []).map((t) => {
    if (t.includes("Point")) return "点";
    if (t.includes("Line")) return "线";
    if (t.includes("Polygon")) return "面";
    return t;
  }).join("/");

  const isCategorized =
    layer.symbology?.mode === "categorized" &&
    layer.symbology.categories &&
    layer.symbology.categories.length > 0;

  const presetColors = [{ label: "GIS 推荐色", colors: GIS_PALETTE.map((p) => p.hex) }];

  const moreMenuItems: MenuProps["items"] = [
    {
      key: "rename",
      icon: <EditOutlined />,
      label: "重命名",
      onClick: () => {
        setEditingName(layer.name);
        setIsRenaming(true);
      },
    },
    ...(onMoveUp
      ? [
          {
            key: "move_up",
            icon: <UpOutlined />,
            label: "上移一层",
            onClick: onMoveUp,
          },
        ]
      : []),
    ...(onMoveDown
      ? [
          {
            key: "move_down",
            icon: <DownOutlined />,
            label: "下移一层",
            onClick: onMoveDown,
          },
        ]
      : []),
    {
      type: "divider" as const,
    },
    {
      key: "symbology",
      icon: <BgColorsOutlined />,
      label: "样式配置",
      onClick: onOpenSymbology,
    },
    {
      key: "attribute_table",
      icon: <TableOutlined />,
      label: "属性表",
      onClick: () => onOpenAttributeTable?.(layer.id),
    },
    {
      type: "divider" as const,
    },
    {
      key: "export_geojson",
      icon: <DownloadOutlined />,
      label: "导出为 GeoJSON",
      onClick: onExportGeoJson,
    },
    {
      key: "export_shp",
      icon: <DownloadOutlined />,
      label: "导出为 shp(.zip)",
      onClick: onExportShapefile,
    },
    {
      type: "divider" as const,
    },
    {
      key: "ingest",
      icon: <CloudUploadOutlined style={{ color: "#38bdf8" }} />,
      label: "导出到服务器",
      onClick: onIngestLayer,
    },
    {
      type: "divider" as const,
    },
    {
      key: "delete",
      icon: <DeleteOutlined style={{ color: "#f43f5e" }} />,
      danger: true,
      label: "删除图层",
      onClick: () => onRemoveLayer(layer.id),
    },
  ];

  return (
    <div style={{ ...LAYER_ROW_BOX, flexDirection: "column", alignItems: "stretch", gap: 4 }}>
      <div style={{ display: "flex", alignItems: "center", width: "100%" }}>
        <Checkbox
          checked={layer.visible}
          onChange={(e) => onToggleVisibility(layer.id, e.target.checked)}
          style={{ marginRight: 6 }}
        />

        {/* 现代圆形取色盘 */}
        <ColorPicker
          size="small"
          value={layer.color}
          presets={presetColors}
          onChangeComplete={(c) => onChangeColor(layer.id, c.toHexString())}
          style={{ marginRight: 6 }}
        />

        <div style={LAYER_INFO_BOX}>
          {isRenaming ? (
            <div style={{ display: "flex", alignItems: "center", gap: 4, width: "100%" }}>
              <Input
                size="small"
                value={editingName}
                onChange={(e) => setEditingName(e.target.value)}
                onPressEnter={handleSaveRename}
                autoFocus
                style={{ height: 22, fontSize: 11, padding: "0 4px", flex: 1 }}
              />
              <Button
                type="text"
                size="small"
                icon={<CheckOutlined style={{ fontSize: 11, color: "#10b981" }} />}
                style={{ width: 20, height: 20, padding: 0 }}
                onClick={handleSaveRename}
              />
              <Button
                type="text"
                size="small"
                icon={<CloseOutlined style={{ fontSize: 11, color: "#94a3b8" }} />}
                style={{ width: 20, height: 20, padding: 0 }}
                onClick={() => setIsRenaming(false)}
              />
            </div>
          ) : (
            <div
              style={LAYER_NAME_LINE}
              title={`${layer.name} (双击重命名)`}
              onDoubleClick={() => {
                setEditingName(layer.name);
                setIsRenaming(true);
              }}
            >
              {layer.name}
            </div>
          )}
          <div style={LAYER_META_LINE}>
            <span style={META_BADGE}>{geomLabel || "要素"}</span>
            <span>{layer.featureCount} 项</span>
            {isCategorized && (
              <Tag
                color="blue"
                style={{
                  fontSize: 10,
                  height: 16,
                  lineHeight: "14px",
                  padding: "0 4px",
                  margin: 0,
                  cursor: "pointer",
                }}
                onClick={() => setLegendOpen((v) => !v)}
              >
                分类: {layer.symbology?.field} {legendOpen ? <UpOutlined /> : <DownOutlined />}
              </Tag>
            )}
          </div>
        </div>

        {/* 工具操作栏: 仅保留 绘制、聚焦、三点 */}
        <Space size={2}>
          <Tooltip title={isEditing ? "退出绘制" : "绘制"} placement="bottom">
            <Button
              type="text"
              size="small"
              icon={<EditOutlined style={{ color: isEditing ? "#38bdf8" : undefined }} />}
              style={{
                ...SMALL_ICON_BTN,
                background: isEditing ? "rgba(56, 189, 248, 0.2)" : undefined,
              }}
              onClick={() => onToggleEdit?.(layer.id)}
            />
          </Tooltip>

          <Tooltip title="聚焦" placement="bottom">
            <Button
              type="text"
              size="small"
              icon={<AimOutlined />}
              style={SMALL_ICON_BTN}
              onClick={() => onZoomToLayer(layer)}
            />
          </Tooltip>

          <Dropdown menu={{ items: moreMenuItems }} trigger={["click"]} placement="bottomRight">
            <Button
              type="text"
              size="small"
              icon={<MoreOutlined />}
              style={SMALL_ICON_BTN}
            />
          </Dropdown>
        </Space>
      </div>

      {/* 分类图例折叠块 */}
      {isCategorized && legendOpen && (
        <div
          style={{
            marginTop: 4,
            padding: "4px 8px",
            background: "rgba(0, 0, 0, 0.2)",
            borderRadius: 4,
            display: "flex",
            flexDirection: "column",
            gap: 3,
            maxHeight: 120,
            overflowY: "auto",
          }}
        >
          {layer.symbology?.categories?.map((cat) => (
            <div
              key={cat.value}
              style={{ display: "flex", alignItems: "center", justifyContent: "space-between", fontSize: 11 }}
            >
              <Space size={4} style={{ overflow: "hidden", minWidth: 0 }}>
                <span
                  style={{
                    width: 8,
                    height: 8,
                    borderRadius: "50%",
                    backgroundColor: cat.color,
                    flexShrink: 0,
                    display: "inline-block",
                  }}
                />
                <span
                  style={{
                    overflow: "hidden",
                    textOverflow: "ellipsis",
                    whiteSpace: "nowrap",
                    color: "var(--glass-muted, #94a3b8)",
                  }}
                  title={cat.label || cat.value}
                >
                  {cat.label || cat.value}
                </span>
              </Space>
              <span style={{ color: "var(--glass-muted, #64748b)", fontSize: 10 }}>{cat.count}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function ImportLayerModal({
  open,
  currentLayers = [],
  onFocusLayer,
  onToggleVisible,
  existingColors,
  onClose,
  onSuccess,
}: {
  open: boolean;
  currentLayers?: TempMapLayer[];
  onFocusLayer?: (layer: TempMapLayer) => void;
  onToggleVisible?: (layerId: string) => void;
  existingColors: string[];
  onClose: () => void;
  onSuccess: (layer: TempMapLayer) => void;
}) {
  const [mode, setMode] = useState<"server" | "upload" | "library">("server");
  const [serverPath, setServerPath] = useState("");
  const [browserOpen, setBrowserOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [libraryItems, setLibraryItems] = useState<CustomVectorLayerItem[]>([]);
  const [libraryLoading, setLibraryLoading] = useState(false);

  // 资产库编辑状态 (名称与地块)
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState("");
  const [editTractId, setEditTractId] = useState<string | null>(null);
  const [renamingLoading, setRenamingLoading] = useState(false);

  // 地块列表与映射
  const [tractMap, setTractMap] = useState<Map<string, string>>(new Map());
  const [tractList, setTractList] = useState<Array<{ id: string; name: string }>>([]);

  useEffect(() => {
    if (open) {
      endpoints.listTracts()
        .then((res: any[]) => {
          const map = new Map<string, string>();
          const list: Array<{ id: string; name: string }> = [];
          const seen = new Set<string>();
          for (const t of res || []) {
            const id = t.tract_pk || t.tract_id;
            if (!id || seen.has(id)) continue;
            seen.add(id);
            const regionParts = [t.city, t.county, t.town].filter(Boolean);
            const regionStr = regionParts.length > 0 ? regionParts.join("-") : "";
            const displayName = regionStr ? `${regionStr}-${t.tract_id}` : t.tract_id;
            map.set(id, displayName);
            map.set(t.tract_id, displayName);
            if (t.tract_pk) map.set(t.tract_pk, displayName);
            list.push({ id, name: displayName });
          }
          setTractMap(map);
          setTractList(list);
        })
        .catch(() => {});
    }
  }, [open]);

  // 轮转选取下一个推荐的对比色
  const pickNextColor = (): string => {
    for (const p of GIS_PALETTE) {
      if (!existingColors.some((c) => c.toLowerCase() === p.hex.toLowerCase())) {
        return p.hex;
      }
    }
    return GIS_PALETTE[existingColors.length % GIS_PALETTE.length].hex;
  };

  const fetchLibrary = async () => {
    setLibraryLoading(true);
    try {
      const items = await endpoints.listCustomVectorLayers();
      setLibraryItems(items || []);
    } catch {
      // 资产库为空或请求失败
    } finally {
      setLibraryLoading(false);
    }
  };

  const handleStartRename = (item: CustomVectorLayerItem) => {
    setRenamingId(item.layer_id);
    setRenameValue(item.name);
    setEditTractId(item.tract_id || null);
  };

  const handleSaveRename = async (layerId: string) => {
    const trimmed = renameValue.trim();
    if (!trimmed) {
      message.warning("图层名称不能为空");
      return;
    }
    setRenamingLoading(true);
    try {
      await endpoints.updateCustomVectorLayer(layerId, {
        name: trimmed,
        tract_id: editTractId || "",
      });
      message.success("已更新资产信息");
      setRenamingId(null);
      fetchLibrary();
    } catch (err: any) {
      message.error(err.message || "更新资产失败");
    } finally {
      setRenamingLoading(false);
    }
  };

  const handleParseServer = async () => {
    const trimmed = serverPath.trim();
    if (!trimmed) {
      message.warning("请输入或选择服务端矢量文件路径");
      return;
    }
    const normalized = normalizeUserPath(trimmed);
    setServerPath(normalized);
    setLoading(true);
    try {
      const res: ParsedVectorLayerOut = await endpoints.parseVector(normalized);

      // 防重复导入检查
      const existing = currentLayers.find(
        (l) => l.name === res.layer_name && l.featureCount === res.feature_count
      );
      if (existing) {
        message.info(`图层 [${existing.name}] 已在工作区中，已为您定位`);
        if (!existing.visible && onToggleVisible) {
          onToggleVisible(existing.id);
        }
        onFocusLayer?.(existing);
        onClose();
        return;
      }

      const chosenColor = pickNextColor();
      const newLayer: TempMapLayer = {
        id: `temp_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
        name: res.layer_name,
        visible: true,
        color: chosenColor,
        featureCount: res.feature_count,
        geometryTypes: res.geometry_types,
        sourceCrs: res.source_crs,
        bbox: res.bbox,
        geojson: res.geojson,
      };
      message.success(`成功导入图层 [${res.layer_name}]，包含 ${res.feature_count} 个要素`);
      onSuccess(newLayer);
    } catch (err: any) {
      message.error(err.message || "解析服务端矢量文件失败");
    } finally {
      setLoading(false);
    }
  };

  const handleUploadFile = async (file: File) => {
    setLoading(true);
    try {
      const res: ParsedVectorLayerOut = await endpoints.uploadAndParseVector(file);
      const chosenColor = pickNextColor();
      const newLayer: TempMapLayer = {
        id: `temp_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
        name: res.layer_name || file.name,
        visible: true,
        color: chosenColor,
        featureCount: res.feature_count,
        geometryTypes: res.geometry_types,
        sourceCrs: res.source_crs,
        bbox: res.bbox,
        geojson: res.geojson,
      };
      message.success(`成功上传并导入 [${newLayer.name}]，包含 ${res.feature_count} 个要素`);
      onSuccess(newLayer);
    } catch (err: any) {
      message.error(err.message || "上传解析失败");
    } finally {
      setLoading(false);
    }
  };

  const handleLoadFromLibrary = async (item: CustomVectorLayerItem) => {
    // 稳定 ID 防重复导入
    const stableId = `asset_${item.layer_id}`;
    const existing = currentLayers.find(
      (l) => l.id === stableId || (l.name === item.name && l.featureCount === item.feature_count)
    );
    if (existing) {
      message.info(`图层 [${existing.name}] 已在工作区中，已为您定位`);
      if (!existing.visible && onToggleVisible) {
        onToggleVisible(existing.id);
      }
      onFocusLayer?.(existing);
      onClose();
      return;
    }

    setLoading(true);
    try {
      const detail = await endpoints.getCustomVectorLayer(item.layer_id);
      const chosenColor = pickNextColor();
      const newLayer: TempMapLayer = {
        id: stableId,
        name: detail.name,
        visible: true,
        color: chosenColor,
        featureCount: detail.feature_count,
        geometryTypes: detail.geometry_types,
        sourceCrs: detail.source_crs,
        bbox: detail.bbox,
        geojson: detail.geojson,
        symbology: detail.style_config as LayerSymbology,
      };
      message.success(`已从资产库载入 [${detail.name}]`);
      onSuccess(newLayer);
    } catch (err: any) {
      message.error(err.message || "从资产库载入图层失败");
    } finally {
      setLoading(false);
    }
  };

  const handleDeleteFromLibrary = async (id: string) => {
    try {
      await endpoints.deleteCustomVectorLayer(id);
      message.success("已从资产库删除该图层");
      fetchLibrary();
    } catch (err: any) {
      message.error(err.message || "删除资产失败");
    }
  };

  return (
    <Modal
      open={open}
      title="导入图层"
      onCancel={onClose}
      footer={null}
      destroyOnClose
      width={mode === "library" ? 480 : 420}
    >
      <div style={{ marginBottom: 12 }}>
        <Text type="secondary" style={{ fontSize: 11 }}>
          {mode === "library"
            ? "从服务器数据库历史存档中快速调取图层。"
            : "从「服务端主机」、「本地主机」或「服务端数据库」导入。"}
        </Text>
      </div>

      <Radio.Group
        value={mode}
        onChange={(e) => {
          const next = e.target.value;
          setMode(next);
          if (next === "library") {
            fetchLibrary();
          }
        }}
        buttonStyle="solid"
        style={{ marginBottom: 16, width: "100%", display: "flex" }}
      >
        <Radio.Button value="server" style={{ flex: 1, textAlign: "center" }}>
          <FolderOpenOutlined /> 服务端
        </Radio.Button>
        <Radio.Button value="upload" style={{ flex: 1, textAlign: "center" }}>
          <UploadOutlined /> 本地
        </Radio.Button>
        <Radio.Button value="library" style={{ flex: 1, textAlign: "center" }}>
          <DatabaseOutlined /> 数据库
        </Radio.Button>
      </Radio.Group>

      {mode === "server" ? (
        <Space direction="vertical" style={{ width: "100%" }} size={12}>
          <Input.Group compact style={{ display: "flex" }}>
            <Input
              style={{ flex: 1 }}
              placeholder="输入/粘贴 .shp .gpkg .geojson .kml .kmz ..."
              value={serverPath}
              onChange={(e) => {
                const val = e.target.value;
                if (/^[a-zA-Z]:[/\\]/.test(val.trim()) || val.trim().startsWith('"') || val.trim().startsWith("'")) {
                  setServerPath(normalizeUserPath(val));
                } else {
                  setServerPath(val);
                }
              }}
              onBlur={() => {
                if (serverPath.trim()) {
                  setServerPath(normalizeUserPath(serverPath));
                }
              }}
              onPressEnter={handleParseServer}
            />
            <Button icon={<FolderOpenOutlined />} onClick={() => setBrowserOpen(true)}>
              浏览
            </Button>
          </Input.Group>

          <Button
            type="primary"
            block
            loading={loading}
            onClick={handleParseServer}
          >
            加载
          </Button>
        </Space>
      ) : mode === "upload" ? (
        <div>
          <Upload.Dragger
            name="file"
            multiple={false}
            accept=".zip,.shp,.geojson,.json,.gpkg,.kml,.kmz,.fgb"
            showUploadList={false}
            beforeUpload={(file) => {
              handleUploadFile(file);
              return false;
            }}
            disabled={loading}
            style={{ padding: "20px 0" }}
          >
            {loading ? (
              <Spin tip="正在解析矢量投影与要素..." />
            ) : (
              <>
                <p className="ant-upload-drag-icon">
                  <InboxOutlined style={{ color: "#38bdf8", fontSize: 36 }} />
                </p>
                <p style={{ margin: "4px 0", fontSize: 13, fontWeight: 500 }}>
                  点击或拖拽文件至此处
                </p>
                <p style={{ margin: 0, fontSize: 12, color: "#8c8c8c" }}>
                  Shapefile 请打包为 .zip 上传
                </p>
              </>
            )}
          </Upload.Dragger>
        </div>
      ) : (
        <div style={{ maxHeight: 320, overflowY: "auto" }}>
          {libraryLoading ? (
            <div style={{ textAlign: "center", padding: 24 }}>
              <Spin tip="正在拉取通用矢量资产库..." />
            </div>
          ) : libraryItems.length === 0 ? (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={<span style={{ fontSize: 12 }}>暂无存储</span>}
            />
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {libraryItems.map((item) => (
                <div
                  key={item.layer_id}
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    padding: "8px 12px",
                    borderRadius: 8,
                    background: "rgba(255, 255, 255, 0.04)",
                    border: "1px solid rgba(255, 255, 255, 0.08)",
                  }}
                >
                  <div style={{ flex: 1, minWidth: 0 }}>
                    {renamingId === item.layer_id ? (
                      <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap", marginBottom: 4 }}>
                        <Input
                          size="small"
                          value={renameValue}
                          onChange={(e) => setRenameValue(e.target.value)}
                          onPressEnter={() => handleSaveRename(item.layer_id)}
                          placeholder="资产名称"
                          style={{ width: 130, height: 24, fontSize: 12 }}
                          autoFocus
                        />
                        <Select
                          size="small"
                          allowClear
                          placeholder="归属地块 (可选)"
                          value={editTractId || undefined}
                          onChange={(val) => setEditTractId(val || null)}
                          style={{ width: 140, fontSize: 11 }}
                          options={tractList.map((t) => ({ label: t.name, value: t.id }))}
                        />
                        <Button
                          type="primary"
                          size="small"
                          icon={<CheckOutlined />}
                          loading={renamingLoading}
                          onClick={() => handleSaveRename(item.layer_id)}
                          style={{ height: 24, padding: "0 6px" }}
                        />
                        <Button
                          size="small"
                          icon={<CloseOutlined />}
                          onClick={() => setRenamingId(null)}
                          style={{ height: 24, padding: "0 6px" }}
                        />
                      </div>
                    ) : (
                      <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                        <span style={{ fontWeight: 600, fontSize: 13 }}>{item.name}</span>
                        {!item.layer_id.startsWith("inv__") && (
                          <Tooltip title="编辑图层名称与归属地块">
                            <Button
                              type="text"
                              size="small"
                              icon={<EditOutlined style={{ fontSize: 11, color: "var(--glass-muted, #94a3b8)" }} />}
                              style={{ width: 20, height: 20, padding: 0 }}
                              onClick={() => handleStartRename(item)}
                            />
                          </Tooltip>
                        )}
                        <Tag
                          color={item.category === "入侵种检测库" ? "magenta" : "cyan"}
                          style={{ fontSize: 10, margin: 0 }}
                        >
                          {item.category || "通用"}
                        </Tag>
                      </div>
                    )}
                    <div
                      style={{
                        fontSize: 11,
                        marginTop: 2,
                        display: "flex",
                        alignItems: "center",
                        gap: 6,
                        overflow: "hidden",
                      }}
                    >
                      <span
                        style={{
                          color: "#38bdf8",
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                          whiteSpace: "nowrap",
                          flexShrink: 1,
                          minWidth: 0,
                          maxWidth: 140,
                        }}
                        title={item.tract_id ? (tractMap.get(item.tract_id) || item.tract_id) : "全域通用"}
                      >
                        {item.tract_id ? (tractMap.get(item.tract_id) || item.tract_id) : "全域通用"}
                      </span>
                      <span style={{ color: "rgba(255, 255, 255, 0.25)", flexShrink: 0 }}>|</span>
                      <span style={{ color: "var(--glass-muted, #94a3b8)", flexShrink: 0, whiteSpace: "nowrap" }}>
                        {item.geometry_types?.join("/") || "要素"} {item.feature_count} 要素 {item.created_at?.slice(0, 10)}
                      </span>
                    </div>
                  </div>
                  <Space size={4}>
                    <Button
                      type="primary"
                      size="small"
                      loading={loading}
                      onClick={() => handleLoadFromLibrary(item)}
                    >
                      载入
                    </Button>
                    <Popconfirm
                      title="确定从资产库删除该图层？"
                      onConfirm={() => handleDeleteFromLibrary(item.layer_id)}
                      okText="删除"
                      cancelText="取消"
                      okButtonProps={{ danger: true }}
                    >
                      <Button
                        type="text"
                        size="small"
                        danger
                        icon={<DeleteOutlined />}
                      />
                    </Popconfirm>
                  </Space>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {browserOpen && (
        <ServerFileBrowserModal
          open={browserOpen}
          onClose={() => setBrowserOpen(false)}
          onSelect={(p) => {
            setServerPath(p);
            setBrowserOpen(false);
          }}
          title="选择服务端矢量文件"
          defaultPath={serverPath}
          allowedExtensions={[".zip", ".shp", ".geojson", ".json", ".gpkg", ".kml", ".kmz", ".fgb"]}
        />
      )}
    </Modal>
  );
}

// 样式定义
const PANEL_CONTAINER: CSSProperties = {
  position: "absolute",
  top: 60,
  right: 12,
  width: 270,
  zIndex: 9,
  borderRadius: 14,
  background: "var(--glass-bg, rgba(15, 23, 42, 0.78))",
  backdropFilter: "blur(16px)",
  WebkitBackdropFilter: "blur(16px)",
  border: "1px solid var(--glass-border, rgba(255, 255, 255, 0.12))",
  boxShadow: "0 8px 32px rgba(0, 0, 0, 0.28)",
  color: "var(--glass-text, #f8fafc)",
  padding: "10px 12px",
  display: "flex",
  flexDirection: "column",
  gap: 8,
};

const HEADER_ROW: CSSProperties = {
  display: "flex",
  alignItems: "center",
  justifyContent: "space-between",
  paddingBottom: 4,
  borderBottom: "1px solid var(--glass-border, rgba(255, 255, 255, 0.08))",
};

const HEADER_TITLE: CSSProperties = {
  fontSize: 13,
  fontWeight: 600,
  letterSpacing: "0.2px",
};

const ICON_BTN: CSSProperties = {
  color: "var(--glass-muted, #94a3b8)",
  width: 24,
  height: 24,
  display: "flex",
  alignItems: "center",
  justifyContent: "center",
};

const LAYER_LIST: CSSProperties = {
  maxHeight: 300,
  overflowY: "auto",
  display: "flex",
  flexDirection: "column",
  gap: 6,
  paddingRight: 2,
};

const EMPTY_CONTAINER: CSSProperties = {
  padding: "12px 6px",
  textAlign: "center",
};

const LAYER_ROW_BOX: CSSProperties = {
  display: "flex",
  alignItems: "center",
  padding: "6px 8px",
  borderRadius: 8,
  background: "rgba(255, 255, 255, 0.04)",
  border: "1px solid rgba(255, 255, 255, 0.06)",
  gap: 6,
};

const LAYER_INFO_BOX: CSSProperties = {
  flex: 1,
  minWidth: 0,
  display: "flex",
  flexDirection: "column",
  gap: 2,
};

const LAYER_NAME_LINE: CSSProperties = {
  fontSize: 12,
  fontWeight: 500,
  whiteSpace: "nowrap",
  overflow: "hidden",
  textOverflow: "ellipsis",
  color: "var(--glass-text, #f1f5f9)",
};

const LAYER_META_LINE: CSSProperties = {
  fontSize: 11,
  color: "var(--glass-muted, #94a3b8)",
  display: "flex",
  alignItems: "center",
  gap: 6,
};

const META_BADGE: CSSProperties = {
  background: "rgba(255, 255, 255, 0.08)",
  padding: "0 4px",
  borderRadius: 3,
  fontSize: 10,
};

const SMALL_ICON_BTN: CSSProperties = {
  color: "var(--glass-muted, #94a3b8)",
  width: 22,
  height: 22,
  padding: 0,
};

const FOOTER_ROW: CSSProperties = {
  paddingTop: 6,
  display: "flex",
  justifyContent: "center",
};

const ADD_BUTTON: CSSProperties = {
  borderRadius: 14,
  fontWeight: 500,
  height: 26,
  padding: "0 18px",
  fontSize: 12,
  background: "linear-gradient(135deg, #0284c7 0%, #0369a1 100%)",
  border: "none",
};
