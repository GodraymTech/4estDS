import { Button, Space, Tag, Tooltip } from "antd";
import {
  AimOutlined,
  BorderOutlined,
  SaveOutlined,
  CloseOutlined,
  EnvironmentOutlined,
  GatewayOutlined,
  BlockOutlined,
} from "@ant-design/icons";
import type { CSSProperties } from "react";
import type { VectorEditorMode } from "./VectorLayerEditorAdapter";

interface VectorLayerEditorBarProps {
  layerName: string;
  activeMode: VectorEditorMode;
  onModeChange: (mode: VectorEditorMode) => void;
  onSave: () => void;
  onCancel: () => void;
  saving?: boolean;
}

export function VectorLayerEditorBar({
  layerName,
  activeMode,
  onModeChange,
  onSave,
  onCancel,
  saving,
}: VectorLayerEditorBarProps) {
  return (
    <div style={CONTAINER}>
      {/* 状态与图层信息 */}
      <Space size={8} style={{ marginRight: 8 }}>
        <Tag color="cyan" style={{ margin: 0, fontWeight: 600 }}>
          正在编辑
        </Tag>
        <span
          style={{
            fontSize: 13,
            fontWeight: 600,
            maxWidth: 160,
            overflow: "hidden",
            textOverflow: "ellipsis",
            whiteSpace: "nowrap",
          }}
          title={layerName}
        >
          {layerName}
        </span>
      </Space>

      <div style={DIVIDER} />

      {/* 绘制与交互模式按钮组 */}
      <Space size={4}>
        <Tooltip title="选择与顶点调整 (可抓取、拖动、删除顶点)" placement="bottom">
          <Button
            size="small"
            type={activeMode === "select" ? "primary" : "text"}
            icon={<AimOutlined />}
            style={activeMode === "select" ? ACTIVE_BTN : TOOL_BTN}
            onClick={() => onModeChange("select")}
          >
            选择/调点
          </Button>
        </Tooltip>

        <Tooltip title="绘制面" placement="bottom">
          <Button
            size="small"
            type={activeMode === "polygon" ? "primary" : "text"}
            icon={<BorderOutlined />}
            style={activeMode === "polygon" ? ACTIVE_BTN : TOOL_BTN}
            onClick={() => onModeChange("polygon")}
          >
            面
          </Button>
        </Tooltip>

        <Tooltip title="绘制矩形" placement="bottom">
          <Button
            size="small"
            type={activeMode === "rectangle" ? "primary" : "text"}
            icon={<BlockOutlined />}
            style={activeMode === "rectangle" ? ACTIVE_BTN : TOOL_BTN}
            onClick={() => onModeChange("rectangle")}
          >
            矩形
          </Button>
        </Tooltip>

        <Tooltip title="绘制折线" placement="bottom">
          <Button
            size="small"
            type={activeMode === "linestring" ? "primary" : "text"}
            icon={<GatewayOutlined />}
            style={activeMode === "linestring" ? ACTIVE_BTN : TOOL_BTN}
            onClick={() => onModeChange("linestring")}
          >
            线
          </Button>
        </Tooltip>

        <Tooltip title="绘制点" placement="bottom">
          <Button
            size="small"
            type={activeMode === "point" ? "primary" : "text"}
            icon={<EnvironmentOutlined />}
            style={activeMode === "point" ? ACTIVE_BTN : TOOL_BTN}
            onClick={() => onModeChange("point")}
          >
            点
          </Button>
        </Tooltip>
      </Space>

      <div style={DIVIDER} />

      {/* 操作按钮 */}
      <Space size={6}>
        <Button
          type="primary"
          size="small"
          icon={<SaveOutlined />}
          loading={saving}
          onClick={onSave}
          style={SAVE_BTN}
        >
          保存修改
        </Button>
        <Button
          type="text"
          size="small"
          icon={<CloseOutlined />}
          onClick={onCancel}
          style={CANCEL_BTN}
        >
          退出
        </Button>
      </Space>
    </div>
  );
}

const CONTAINER: CSSProperties = {
  position: "absolute",
  top: 14,
  left: "50%",
  transform: "translateX(-50%)",
  zIndex: 10,
  display: "flex",
  alignItems: "center",
  padding: "6px 12px",
  borderRadius: 24,
  background: "var(--glass-bg, rgba(15, 23, 42, 0.88))",
  backdropFilter: "blur(20px)",
  WebkitBackdropFilter: "blur(20px)",
  border: "1px solid var(--glass-border, rgba(255, 255, 255, 0.15))",
  boxShadow: "0 10px 30px rgba(0, 0, 0, 0.35)",
  color: "var(--glass-text, #f8fafc)",
};

const DIVIDER: CSSProperties = {
  width: 1,
  height: 18,
  background: "var(--glass-border, rgba(255, 255, 255, 0.12))",
  margin: "0 6px",
};

const TOOL_BTN: CSSProperties = {
  color: "var(--glass-text, #f8fafc)",
  fontSize: 12,
  borderRadius: 6,
};

const ACTIVE_BTN: CSSProperties = {
  fontSize: 12,
  borderRadius: 6,
  background: "#0284c7",
  fontWeight: 500,
};

const SAVE_BTN: CSSProperties = {
  background: "linear-gradient(135deg, #10b981 0%, #059669 100%)",
  border: "none",
  borderRadius: 6,
  fontSize: 12,
  fontWeight: 500,
};

const CANCEL_BTN: CSSProperties = {
  color: "var(--glass-muted, #94a3b8)",
  fontSize: 12,
  borderRadius: 6,
};
