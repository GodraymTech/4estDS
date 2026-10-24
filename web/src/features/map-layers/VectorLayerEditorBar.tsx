import React, { useState } from "react";
import { Button, Space, Tag, Tooltip, Popconfirm, Popover } from "antd";
import {
  AimOutlined,
  BorderOutlined,
  BlockOutlined,
  GatewayOutlined,
  EnvironmentOutlined,
  UndoOutlined,
  RedoOutlined,
  ReloadOutlined,
  ClearOutlined,
  EditOutlined,
  DeleteOutlined,
  SaveOutlined,
  CloseOutlined,
  QuestionCircleOutlined,
} from "@ant-design/icons";
import type { CSSProperties } from "react";
import type { VectorEditorMode } from "./VectorLayerEditorAdapter";

export interface VectorLayerEditorBarProps {
  layerName: string;
  activeMode: VectorEditorMode;
  onModeChange: (mode: VectorEditorMode) => void;
  onUndo?: () => void;
  onRedo?: () => void;
  onReset?: () => void;
  onClear?: () => void;
  onSave: () => void;
  onCancel: () => void;
  saving?: boolean;
  selectedCount?: number;
  hasSelectedFeature?: boolean;
  onEditProperties?: () => void;
  onDeleteSelectedFeature?: () => void;
  style?: CSSProperties;
}

export const VectorLayerEditorBar: React.FC<VectorLayerEditorBarProps> = ({
  layerName,
  activeMode,
  onModeChange,
  onUndo,
  onRedo,
  onReset,
  onClear,
  onSave,
  onCancel,
  saving,
  selectedCount = 0,
  hasSelectedFeature,
  onEditProperties,
  onDeleteSelectedFeature,
  style,
}) => {
  const [helpOpen, setHelpOpen] = useState(false);
  const activeCount = selectedCount > 0 ? selectedCount : hasSelectedFeature ? 1 : 0;

  const shortcutContent = (
    <div style={{ padding: "4px 6px", minWidth: 230, fontSize: 12 }}>
      <div style={{ fontWeight: 600, marginBottom: 8, fontSize: 13, color: "var(--glass-text, #f8fafc)" }}>
        矢量编辑快捷键
      </div>
      <div style={SHORTCUT_ROW}>
        <span>选择 / 调点</span>
        <kbd style={KBD}>V</kbd>
      </div>
      <div style={SHORTCUT_ROW}>
        <span>绘制面 (多边形)</span>
        <kbd style={KBD}>P</kbd>
      </div>
      <div style={SHORTCUT_ROW}>
        <span>绘制矩形</span>
        <kbd style={KBD}>R</kbd>
      </div>
      <div style={SHORTCUT_ROW}>
        <span>绘制折线</span>
        <kbd style={KBD}>L</kbd>
      </div>
      <div style={SHORTCUT_ROW}>
        <span>绘制点</span>
        <kbd style={KBD}>.</kbd>
      </div>
      <div style={SHORTCUT_ROW}>
        <span>撤销 / 重做</span>
        <span>
          <kbd style={KBD}>Ctrl+Z</kbd> / <kbd style={KBD}>Ctrl+Y</kbd>
        </span>
      </div>
      <div style={SHORTCUT_ROW}>
        <span>要素属性 (选中单要素时)</span>
        <kbd style={KBD}>I</kbd>
      </div>
      <div style={SHORTCUT_ROW}>
        <span>删除要素</span>
        <span>
          <kbd style={KBD}>Del</kbd> / <kbd style={KBD}>⌫</kbd>
        </span>
      </div>
      <div style={SHORTCUT_ROW}>
        <span>地图多选</span>
        <kbd style={KBD}>Ctrl + 单击</kbd>
      </div>
      <div style={SHORTCUT_ROW}>
        <span>保存当前修改</span>
        <kbd style={KBD}>Ctrl+S</kbd>
      </div>
      <div style={SHORTCUT_ROW}>
        <span>退出编辑</span>
        <kbd style={KBD}>Esc</kbd>
      </div>
    </div>
  );

  return (
    <div style={{ ...CONTAINER, ...style }}>
      {/* 状态与固定宽度图层名 */}
      <Space size={6} style={{ marginRight: 6, flexShrink: 0 }}>
        <Tag color="cyan" style={{ margin: 0, fontWeight: 600, fontSize: 11, padding: "0 6px" }}>
          编辑中
        </Tag>
        <Tooltip title={layerName} placement="bottom">
          <span
            style={{
              fontSize: 12,
              fontWeight: 600,
              maxWidth: 110,
              overflow: "hidden",
              textOverflow: "ellipsis",
              whiteSpace: "nowrap",
              display: "inline-block",
              verticalAlign: "middle",
            }}
          >
            {layerName}
          </span>
        </Tooltip>
      </Space>

      <div style={DIVIDER} />

      {/* 几何编辑模式按钮组 */}
      <Space size={2} style={{ flexShrink: 0 }}>
        <Tooltip title="选择与顶点调整 (V)" placement="bottom">
          <Button
            size="small"
            type={activeMode === "select" ? "primary" : "text"}
            icon={<AimOutlined />}
            style={activeMode === "select" ? ACTIVE_ICON_BTN : ICON_BTN}
            onClick={() => onModeChange("select")}
          />
        </Tooltip>

        <Tooltip title="绘制面 (P)" placement="bottom">
          <Button
            size="small"
            type={activeMode === "polygon" ? "primary" : "text"}
            icon={<BorderOutlined />}
            style={activeMode === "polygon" ? ACTIVE_ICON_BTN : ICON_BTN}
            onClick={() => onModeChange("polygon")}
          />
        </Tooltip>

        <Tooltip title="绘制矩形 (R)" placement="bottom">
          <Button
            size="small"
            type={activeMode === "rectangle" ? "primary" : "text"}
            icon={<BlockOutlined />}
            style={activeMode === "rectangle" ? ACTIVE_ICON_BTN : ICON_BTN}
            onClick={() => onModeChange("rectangle")}
          />
        </Tooltip>

        <Tooltip title="绘制折线 (L)" placement="bottom">
          <Button
            size="small"
            type={activeMode === "linestring" ? "primary" : "text"}
            icon={<GatewayOutlined />}
            style={activeMode === "linestring" ? ACTIVE_ICON_BTN : ICON_BTN}
            onClick={() => onModeChange("linestring")}
          />
        </Tooltip>

        <Tooltip title="绘制点 (.)" placement="bottom">
          <Button
            size="small"
            type={activeMode === "point" ? "primary" : "text"}
            icon={<EnvironmentOutlined />}
            style={activeMode === "point" ? ACTIVE_ICON_BTN : ICON_BTN}
            onClick={() => onModeChange("point")}
          />
        </Tooltip>
      </Space>

      <div style={DIVIDER} />

      {/* 历史操作：Undo / Redo */}
      <Space size={2} style={{ flexShrink: 0 }}>
        <Tooltip title="撤销 (Ctrl+Z)" placement="bottom">
          <Button
            size="small"
            type="text"
            icon={<UndoOutlined />}
            style={ICON_BTN}
            onClick={onUndo}
          />
        </Tooltip>
        <Tooltip title="重做 (Ctrl+Y)" placement="bottom">
          <Button
            size="small"
            type="text"
            icon={<RedoOutlined />}
            style={ICON_BTN}
            onClick={onRedo}
          />
        </Tooltip>
      </Space>

      {/* 选中要素上下文操作（仅在有选中时展现） */}
      {activeCount > 0 && (
        <>
          <div style={DIVIDER} />
          <Space size={2} style={{ flexShrink: 0 }}>
            {activeCount === 1 && onEditProperties && (
              <Tooltip title="编辑属性 (I)" placement="bottom">
                <Button
                  size="small"
                  type="text"
                  icon={<EditOutlined style={{ color: "#38bdf8" }} />}
                  style={{ ...ICON_BTN, color: "#38bdf8" }}
                  onClick={onEditProperties}
                />
              </Tooltip>
            )}
            <Tooltip
              title={activeCount > 1 ? `删除选中的 ${activeCount} 个要素 (Del)` : "删除选中要素 (Del)"}
              placement="bottom"
            >
              <Button
                size="small"
                type="text"
                danger
                icon={<DeleteOutlined />}
                style={{ ...ICON_BTN, color: "#f87171" }}
                onClick={onDeleteSelectedFeature}
              />
            </Tooltip>
          </Space>
        </>
      )}

      <div style={DIVIDER} />

      {/* 图层级管理操作：重置 / 清空 */}
      <Space size={2} style={{ flexShrink: 0 }}>
        <Popconfirm
          title="重置图层"
          description="确定重置？将恢复到进入编辑时的初始快照"
          okText="重置"
          cancelText="取消"
          placement="bottom"
          onConfirm={onReset}
        >
          <Tooltip title="重置为初始状态" placement="bottom">
            <Button
              size="small"
              type="text"
              icon={<ReloadOutlined />}
              style={ICON_BTN}
            />
          </Tooltip>
        </Popconfirm>

        <Popconfirm
          title="清空图层"
          description="确定清空？将删除图层中的所有要素"
          okText="清空"
          okButtonProps={{ danger: true }}
          cancelText="取消"
          placement="bottom"
          onConfirm={onClear}
        >
          <Tooltip title="清空全部要素" placement="bottom">
            <Button
              size="small"
              type="text"
              danger
              icon={<ClearOutlined />}
              style={{ ...ICON_BTN, color: "#fb7185" }}
            />
          </Tooltip>
        </Popconfirm>
      </Space>

      <div style={DIVIDER} />

      {/* 快捷键帮助 Popover */}
      <Popover
        content={shortcutContent}
        trigger="click"
        placement="bottom"
        open={helpOpen}
        onOpenChange={setHelpOpen}
        overlayInnerStyle={{
          background: "var(--glass-bg, rgba(15, 23, 42, 0.95))",
          backdropFilter: "blur(20px)",
          border: "1px solid var(--glass-border, rgba(255, 255, 255, 0.15))",
          borderRadius: 12,
          boxShadow: "0 12px 36px rgba(0,0,0,0.45)",
          color: "var(--glass-text, #f8fafc)",
        }}
      >
        <Tooltip title="快捷键帮助 (? / H)" placement="bottom">
          <Button
            size="small"
            type="text"
            icon={<QuestionCircleOutlined />}
            style={ICON_BTN}
          />
        </Tooltip>
      </Popover>

      <div style={DIVIDER} />

      {/* 事务提交：保存 / 退出 */}
      <Space size={4} style={{ flexShrink: 0 }}>
        <Tooltip title="保存修改 (Ctrl+S)" placement="bottom">
          <Button
            type="primary"
            size="small"
            icon={<SaveOutlined />}
            loading={saving}
            onClick={onSave}
            style={SAVE_BTN}
          />
        </Tooltip>
        <Tooltip title="退出编辑 (Esc)" placement="bottom">
          <Button
            type="text"
            size="small"
            icon={<CloseOutlined />}
            onClick={onCancel}
            style={CANCEL_BTN}
          />
        </Tooltip>
      </Space>
    </div>
  );
};

const CONTAINER: CSSProperties = {
  position: "absolute",
  top: 12,
  left: 270,
  maxWidth: "calc(100vw - 680px)",
  zIndex: 10,
  display: "flex",
  alignItems: "center",
  padding: "4px 8px",
  borderRadius: 20,
  background: "var(--glass-bg, rgba(15, 23, 42, 0.9))",
  backdropFilter: "blur(20px)",
  WebkitBackdropFilter: "blur(20px)",
  border: "1px solid var(--glass-border, rgba(255, 255, 255, 0.15))",
  boxShadow: "0 10px 28px rgba(0, 0, 0, 0.38)",
  color: "var(--glass-text, #f8fafc)",
  userSelect: "none",
};

const DIVIDER: CSSProperties = {
  width: 1,
  height: 16,
  background: "var(--glass-border, rgba(255, 255, 255, 0.14))",
  margin: "0 4px",
  flexShrink: 0,
};

const ICON_BTN: CSSProperties = {
  color: "var(--glass-text, #f8fafc)",
  fontSize: 13,
  width: 28,
  height: 28,
  padding: 0,
  borderRadius: 8,
  display: "inline-flex",
  alignItems: "center",
  justifyContent: "center",
};

const ACTIVE_ICON_BTN: CSSProperties = {
  fontSize: 13,
  width: 28,
  height: 28,
  padding: 0,
  borderRadius: 8,
  background: "#0284c7",
  color: "#ffffff",
  fontWeight: 600,
  boxShadow: "0 2px 8px rgba(2, 132, 199, 0.4)",
  display: "inline-flex",
  alignItems: "center",
  justifyContent: "center",
};

const SAVE_BTN: CSSProperties = {
  background: "linear-gradient(135deg, #10b981 0%, #059669 100%)",
  border: "none",
  borderRadius: 8,
  width: 28,
  height: 28,
  padding: 0,
  color: "#ffffff",
  fontSize: 13,
  boxShadow: "0 2px 8px rgba(16, 185, 129, 0.35)",
  display: "inline-flex",
  alignItems: "center",
  justifyContent: "center",
};

const CANCEL_BTN: CSSProperties = {
  color: "var(--glass-muted, #94a3b8)",
  borderRadius: 8,
  width: 28,
  height: 28,
  padding: 0,
  fontSize: 13,
  display: "inline-flex",
  alignItems: "center",
  justifyContent: "center",
};

const SHORTCUT_ROW: CSSProperties = {
  display: "flex",
  alignItems: "center",
  justifyContent: "space-between",
  padding: "4px 0",
  borderBottom: "1px dashed rgba(255, 255, 255, 0.08)",
};

const KBD: CSSProperties = {
  display: "inline-block",
  padding: "1px 5px",
  fontSize: 10,
  fontWeight: 600,
  color: "#38bdf8",
  background: "rgba(255, 255, 255, 0.08)",
  border: "1px solid rgba(56, 189, 248, 0.3)",
  borderRadius: 4,
};
