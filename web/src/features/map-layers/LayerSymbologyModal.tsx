import { useState, useMemo } from "react";
import {
  Modal,
  Radio,
  Select,
  Slider,
  Space,
  Table,
  ColorPicker,
  Typography,
  Tag,
  Divider,
} from "antd";
import type { TableProps } from "antd";
import type { TempMapLayer, LayerSymbology, CategorizedRule } from "../../shared/api/types";
import {
  GIS_PALETTE,
  extractAttributeFields,
  generateCategorizedSymbology,
} from "./symbologyHelper";

const { Text } = Typography;

interface LayerSymbologyModalProps {
  open: boolean;
  layer: TempMapLayer;
  onClose: () => void;
  onApply: (symbology: LayerSymbology) => void;
}

export function LayerSymbologyModal({
  open,
  layer,
  onClose,
  onApply,
}: LayerSymbologyModalProps) {
  const fields = useMemo(() => extractAttributeFields(layer.geojson), [layer.geojson]);

  const [mode, setMode] = useState<"single" | "categorized">(
    layer.symbology?.mode || "single"
  );
  const [selectedField, setSelectedField] = useState<string | undefined>(
    layer.symbology?.field || fields[0]
  );
  const [singleColor, setSingleColor] = useState<string>(
    layer.symbology?.defaultColor || layer.color
  );
  const [opacity, setOpacity] = useState<number>(layer.symbology?.opacity ?? 0.35);
  const [lineWidth, setLineWidth] = useState<number>(layer.symbology?.lineWidth ?? 2);

  // 分类规则状态
  const [categories, setCategories] = useState<CategorizedRule[]>(() => {
    if (layer.symbology?.mode === "categorized" && layer.symbology.categories?.length) {
      return layer.symbology.categories;
    }
    if (fields[0]) {
      const generated = generateCategorizedSymbology(layer.geojson, fields[0], layer.color);
      return generated.categories || [];
    }
    return [];
  });

  // 切换字段重新生成分类规则
  const handleFieldChange = (field: string) => {
    setSelectedField(field);
    const generated = generateCategorizedSymbology(layer.geojson, field, singleColor);
    setCategories(generated.categories || []);
  };

  // 修改单个类别的颜色
  const handleCategoryColorChange = (index: number, newColor: string) => {
    setCategories((prev) =>
      prev.map((c, i) => (i === index ? { ...c, color: newColor } : c))
    );
  };

  const handleOk = () => {
    if (mode === "single") {
      onApply({
        mode: "single",
        defaultColor: singleColor,
        opacity,
        lineWidth,
      });
    } else {
      onApply({
        mode: "categorized",
        field: selectedField,
        categories,
        defaultColor: singleColor,
        opacity,
        lineWidth,
      });
    }
    onClose();
  };

  const presetColors = [{ label: "GIS 推荐色", colors: GIS_PALETTE.map((p) => p.hex) }];

  const columns: TableProps<CategorizedRule>["columns"] = [
    {
      title: "颜色",
      dataIndex: "color",
      key: "color",
      width: 60,
      render: (color, _, index) => (
        <ColorPicker
          size="small"
          value={color}
          presets={presetColors}
          onChangeComplete={(c) => handleCategoryColorChange(index, c.toHexString())}
        />
      ),
    },
    {
      title: "属性值",
      dataIndex: "label",
      key: "label",
      render: (label, record) => (
        <Space size={4}>
          <Text style={{ fontSize: 12 }}>{label || record.value}</Text>
          {record.value === "__other__" && <Tag color="default">自动归类</Tag>}
        </Space>
      ),
    },
    {
      title: "要素数",
      dataIndex: "count",
      key: "count",
      width: 70,
      align: "right",
      render: (count) => (
        <Text type="secondary" style={{ fontSize: 12 }}>
          {count}
        </Text>
      ),
    },
  ];

  return (
    <Modal
      open={open}
      title={
        <Space size={6}>
          <span>图层符号化设置</span>
          <Text type="secondary" style={{ fontSize: 12 }}>
            ({layer.name})
          </Text>
        </Space>
      }
      width={400}
      okText="应用样式"
      cancelText="取消"
      onCancel={onClose}
      onOk={handleOk}
      destroyOnClose
    >
      <div style={{ display: "flex", flexDirection: "column", gap: 16, paddingTop: 8 }}>
        {/* 模式选择 */}
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
          <Text strong>符号化模式：</Text>
          <Radio.Group
            value={mode}
            onChange={(e) => setMode(e.target.value)}
            optionType="button"
            buttonStyle="solid"
            size="small"
          >
            <Radio.Button value="single">单一颜色</Radio.Button>
            <Radio.Button value="categorized" disabled={fields.length === 0}>
              按属性分色
            </Radio.Button>
          </Radio.Group>
        </div>

        {mode === "single" ? (
          <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
            <Text>基础填充颜色：</Text>
            <ColorPicker
              size="middle"
              showText
              value={singleColor}
              presets={presetColors}
              onChangeComplete={(c) => setSingleColor(c.toHexString())}
            />
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
              <Text style={{ flexShrink: 0 }}>分类属性字段：</Text>
              <Select
                value={selectedField}
                onChange={handleFieldChange}
                style={{ flex: 1 }}
                options={fields.map((f) => ({ label: f, value: f }))}
                placeholder="请选择要分类的字段"
              />
            </div>

            <Text type="secondary" style={{ fontSize: 11 }}>
              💡 系统自动提取唯一值并赋色。超过 12 种不同值时，自动合并前 10 种并将其余归入“其他”。
            </Text>

            <Table<CategorizedRule>
              rowKey={(r) => r.value}
              dataSource={categories}
              columns={columns}
              size="small"
              pagination={false}
              scroll={{ y: 200 }}
              style={{
                border: "1px solid var(--color-border, #e2e8f0)",
                borderRadius: 6,
              }}
            />
          </div>
        )}

        <Divider style={{ margin: "4px 0" }} />

        {/* 通用显示样式：透明度与线宽 */}
        <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
            <Text style={{ width: 80 }}>填充透明度:</Text>
            <Slider
              min={0}
              max={1}
              step={0.05}
              value={opacity}
              onChange={setOpacity}
              style={{ flex: 1 }}
            />
            <Text style={{ width: 40, textAlign: "right", fontSize: 12 }}>
              {Math.round(opacity * 100)}%
            </Text>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
            <Text style={{ width: 80 }}>轮廓线宽:</Text>
            <Slider
              min={0.5}
              max={8}
              step={0.5}
              value={lineWidth}
              onChange={setLineWidth}
              style={{ flex: 1 }}
            />
            <Text style={{ width: 40, textAlign: "right", fontSize: 12 }}>
              {lineWidth}px
            </Text>
          </div>
        </div>
      </div>
    </Modal>
  );
}
