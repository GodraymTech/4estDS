import { useState } from "react";
import {
  Button,
  Checkbox,
  Empty,
  Input,
  Modal,
  Popover,
  Radio,
  Space,
  Spin,
  Tag,
  Tooltip,
  Typography,
  Upload,
  message,
} from "antd";
import {
  AimOutlined,
  ClearOutlined,
  CloseOutlined,
  FolderOpenOutlined,
  InboxOutlined,
  PlusOutlined,
  DeleteOutlined,
  UploadOutlined,
} from "@ant-design/icons";
import type { CSSProperties } from "react";
import { endpoints, type ParsedVectorLayerOut, type TempMapLayer } from "../../shared/api";
import { ServerFileBrowserModal } from "../../shared/ui/ServerFileBrowserModal";
import { normalizeUserPath } from "../../shared/lib/platform";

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

export const GIS_PALETTE = [
  { hex: "#00f5d4", name: "荧光青" },
  { hex: "#fee440", name: "明亮黄" },
  { hex: "#ff006e", name: "洋红色" },
  { hex: "#8338ec", name: "电光紫" },
  { hex: "#3a86ff", name: "皇家蓝" },
  { hex: "#fb5607", name: "耀眼橙" },
  { hex: "#70e000", name: "荧光绿" },
  { hex: "#f15bb5", name: "樱花粉" },
  { hex: "#00bbf9", name: "天空蓝" },
  { hex: "#ffbe0b", name: "琥珀金" },
  { hex: "#ffffff", name: "纯白色" },
  { hex: "#e2e8f0", name: "银灰色" },
];

interface TemporaryLayersPanelProps {
  layers: TempMapLayer[];
  onToggleVisibility: (id: string, visible: boolean) => void;
  onChangeColor: (id: string, color: string) => void;
  onRemoveLayer: (id: string) => void;
  onClearAll: () => void;
  onZoomToLayer: (layer: TempMapLayer) => void;
  onAddLayer: (layer: TempMapLayer) => void;
  onClose: () => void;
}

export function TemporaryLayersPanel({
  layers,
  onToggleVisibility,
  onChangeColor,
  onRemoveLayer,
  onClearAll,
  onZoomToLayer,
  onAddLayer,
  onClose,
}: TemporaryLayersPanelProps) {
  const [importModalOpen, setImportModalOpen] = useState(false);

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
          <Tooltip title="收起(不删除)" placement="bottom">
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
          layers.map((layer) => (
            <LayerItemRow
              key={layer.id}
              layer={layer}
              onToggleVisibility={onToggleVisibility}
              onChangeColor={onChangeColor}
              onRemoveLayer={onRemoveLayer}
              onZoomToLayer={onZoomToLayer}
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
          block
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
          existingColors={layers.map((l) => l.color)}
          onClose={() => setImportModalOpen(false)}
          onSuccess={(newLayer) => {
            onAddLayer(newLayer);
            setImportModalOpen(false);
          }}
        />
      )}
    </div>
  );
}

function LayerItemRow({
  layer,
  onToggleVisibility,
  onChangeColor,
  onRemoveLayer,
  onZoomToLayer,
}: {
  layer: TempMapLayer;
  onToggleVisibility: (id: string, visible: boolean) => void;
  onChangeColor: (id: string, color: string) => void;
  onRemoveLayer: (id: string) => void;
  onZoomToLayer: (layer: TempMapLayer) => void;
}) {
  const [popoverOpen, setPopoverOpen] = useState(false);

  const geomLabel = (layer.geometryTypes || []).map((t) => {
    if (t.includes("Point")) return "点";
    if (t.includes("Line")) return "线";
    if (t.includes("Polygon")) return "面";
    return t;
  }).join("/");

  const colorPickerContent = (
    <div style={PALETTE_GRID}>
      {GIS_PALETTE.map((p) => (
        <Tooltip key={p.hex} title={`${p.name} (${p.hex})`} placement="top">
          <button
            type="button"
            style={{
              ...COLOR_SWATCH,
              backgroundColor: p.hex,
              boxShadow: layer.color.toLowerCase() === p.hex.toLowerCase()
                ? "0 0 0 2px #fff, 0 0 0 4px #38bdf8"
                : "none",
            }}
            onClick={() => {
              onChangeColor(layer.id, p.hex);
              setPopoverOpen(false);
            }}
          />
        </Tooltip>
      ))}
    </div>
  );

  return (
    <div style={LAYER_ROW_BOX}>
      <Checkbox
        checked={layer.visible}
        onChange={(e) => onToggleVisibility(layer.id, e.target.checked)}
        style={{ marginRight: 6 }}
      />

      <Popover
        content={colorPickerContent}
        title={<span style={{ fontSize: 12 }}>选择图层颜色</span>}
        trigger="click"
        open={popoverOpen}
        onOpenChange={setPopoverOpen}
        placement="bottomLeft"
      >
        <button
          type="button"
          title="点击改色"
          style={{
            ...COLOR_PREVIEW_BTN,
            backgroundColor: layer.color,
          }}
        />
      </Popover>

      <div style={LAYER_INFO_BOX}>
        <div style={LAYER_NAME_LINE} title={layer.name}>
          {layer.name}
        </div>
        <div style={LAYER_META_LINE}>
          <span style={META_BADGE}>{geomLabel || "要素"}</span>
          <span>{layer.featureCount} 项</span>
        </div>
      </div>

      <Space size={2}>
        <Tooltip title="聚焦" placement="bottom">
          <Button
            type="text"
            size="small"
            icon={<AimOutlined />}
            style={SMALL_ICON_BTN}
            onClick={() => onZoomToLayer(layer)}
          />
        </Tooltip>
        <Tooltip title="删除" placement="bottom">
          <Button
            type="text"
            size="small"
            icon={<DeleteOutlined />}
            style={{ ...SMALL_ICON_BTN, color: "#f43f5e" }}
            onClick={() => onRemoveLayer(layer.id)}
          />
        </Tooltip>
      </Space>
    </div>
  );
}

function ImportLayerModal({
  open,
  existingColors,
  onClose,
  onSuccess,
}: {
  open: boolean;
  existingColors: string[];
  onClose: () => void;
  onSuccess: (layer: TempMapLayer) => void;
}) {
  const [mode, setMode] = useState<"server" | "upload">("server");
  const [serverPath, setServerPath] = useState("");
  const [browserOpen, setBrowserOpen] = useState(false);
  const [loading, setLoading] = useState(false);

  // 轮转选取下一个推荐的对比色
  const pickNextColor = (): string => {
    for (const p of GIS_PALETTE) {
      if (!existingColors.some((c) => c.toLowerCase() === p.hex.toLowerCase())) {
        return p.hex;
      }
    }
    return GIS_PALETTE[existingColors.length % GIS_PALETTE.length].hex;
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

  return (
    <Modal
      open={open}
      title="导入临时图层"
      onCancel={onClose}
      footer={null}
      destroyOnClose
      width={400}
    >
      <div style={{ marginBottom: 16 }}>
        <Text type="secondary" style={{ fontSize: 13 }}>
          数据仅临时渲染，不存入数据库。
        </Text>
      </div>

      <Radio.Group
        value={mode}
        onChange={(e) => setMode(e.target.value)}
        buttonStyle="solid"
        style={{ marginBottom: 16, width: "100%", display: "flex" }}
      >
        <Radio.Button value="server" style={{ flex: 1, textAlign: "center" }}>
          <FolderOpenOutlined /> 服务器端
        </Radio.Button>
        <Radio.Button value="upload" style={{ flex: 1, textAlign: "center" }}>
          <UploadOutlined /> 本地
        </Radio.Button>
      </Radio.Group>

      {mode === "server" ? (
        <Space direction="vertical" style={{ width: "100%" }} size={12}>
          <Input.Group compact style={{ display: "flex" }}>
            <Input
              style={{ flex: 1 }}
              placeholder="输入或粘贴"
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
      ) : (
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

const COLOR_PREVIEW_BTN: CSSProperties = {
  width: 14,
  height: 14,
  borderRadius: 4,
  border: "1px solid rgba(255, 255, 255, 0.6)",
  cursor: "pointer",
  padding: 0,
  flexShrink: 0,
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
  paddingTop: 4,
};

const ADD_BUTTON: CSSProperties = {
  borderRadius: 8,
  fontWeight: 500,
  height: 28,
  fontSize: 12,
  background: "linear-gradient(135deg, #0284c7 0%, #0369a1 100%)",
  border: "none",
};

const PALETTE_GRID: CSSProperties = {
  display: "grid",
  gridTemplateColumns: "repeat(4, 1fr)",
  gap: 8,
  padding: 4,
};

const COLOR_SWATCH: CSSProperties = {
  width: 24,
  height: 24,
  borderRadius: 6,
  border: "none",
  cursor: "pointer",
  outline: "none",
  transition: "transform 0.15s ease",
};
