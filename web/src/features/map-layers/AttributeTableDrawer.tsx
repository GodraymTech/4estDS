import { useMemo, useState } from "react";
import {
  Drawer,
  Table,
  Input,
  Button,
  Space,
  Typography,
  Tag,
  Tooltip,
  Modal,
  Select,
  message,
  Popconfirm,
} from "antd";
import type { TableProps } from "antd";
import {
  AimOutlined,
  CloseOutlined,
  SearchOutlined,
  TableOutlined,
  DownloadOutlined,
  PlusOutlined,
  DeleteOutlined,
  EditOutlined,
  CheckOutlined,
} from "@ant-design/icons";
import type { TempMapLayer } from "../../shared/api/types";
import { exportGeoJsonFile } from "./exportHelper";

const { Text } = Typography;

const RESERVED_KEYS = new Set([
  "_key",
  "_index",
  "_feature",
  "_geomType",
  "id",
  "geometry",
  "_fid",
]);

interface AttributeTableDrawerProps {
  layer: TempMapLayer | null;
  open: boolean;
  onClose: () => void;
  onZoomToFeature: (feature: any) => void;
  selectedFeatureIndex: number | null;
  onSelectFeatureIndex: (index: number | null) => void;
  onUpdateFeatureProperties?: (
    featureIndex: number,
    newProperties: Record<string, any>
  ) => void;
  onAddField?: (fieldName: string, defaultValue?: any) => void;
  onDeleteField?: (fieldName: string) => void;
  onDeleteFeatures?: (featureIndexes: number[]) => void;
  onMultiSelectionChange?: (selectedIndexes: number[]) => void;
}

export function AttributeTableDrawer({
  layer,
  open,
  onClose,
  onZoomToFeature,
  selectedFeatureIndex,
  onSelectFeatureIndex,
  onUpdateFeatureProperties,
  onAddField,
  onDeleteField,
  onDeleteFeatures,
  onMultiSelectionChange,
}: AttributeTableDrawerProps) {
  const [selectedRowKeys, setSelectedRowKeys] = useState<React.Key[]>([]);
  const [searchQuery, setSearchQuery] = useState("");
  const [editingCell, setEditingCell] = useState<{
    index: number;
    key: string;
  } | null>(null);
  const [editVal, setEditVal] = useState<string>("");

  const [addFieldModalOpen, setAddFieldModalOpen] = useState(false);
  const [newFieldName, setNewFieldName] = useState("");
  const [newFieldType, setNewFieldType] = useState<"string" | "integer" | "double" | "boolean">("string");
  const [newFieldDefaultVal, setNewFieldDefaultVal] = useState("");

  const rawFeatures = useMemo(() => {
    if (!layer?.geojson) return [];
    if (Array.isArray(layer.geojson.features)) return layer.geojson.features;
    if (layer.geojson.type === "Feature") return [layer.geojson];
    return [];
  }, [layer?.geojson]);

  // 提取动态属性字段（排除保留字段）
  const propertyKeys = useMemo(() => {
    const keys = new Set<string>();
    for (const f of rawFeatures) {
      if (f.properties && typeof f.properties === "object") {
        Object.keys(f.properties).forEach((k) => {
          if (!RESERVED_KEYS.has(k)) {
            keys.add(k);
          }
        });
      }
    }
    return Array.from(keys);
  }, [rawFeatures]);

  // 计算每列的基础统计量（对数值列支持 Min/Max/Avg，对文本列支持唯一值数）
  const columnStats = useMemo(() => {
    const stats: Record<string, { isNumeric: boolean; count: number; min?: number; max?: number; avg?: number; uniqueCount?: number }> = {};
    for (const key of propertyKeys) {
      let isNum = true;
      let sum = 0;
      let count = 0;
      let min = Infinity;
      let max = -Infinity;
      const uniqueVals = new Set<any>();

      for (const f of rawFeatures) {
        const v = f.properties?.[key];
        if (v !== undefined && v !== null && v !== "") {
          count++;
          uniqueVals.add(v);
          if (typeof v === "number" || (!isNaN(Number(v)) && String(v).trim() !== "")) {
            const num = Number(v);
            sum += num;
            if (num < min) min = num;
            if (num > max) max = num;
          } else {
            isNum = false;
          }
        }
      }

      if (isNum && count > 0) {
        stats[key] = {
          isNumeric: true,
          count,
          min: min === Infinity ? undefined : min,
          max: max === -Infinity ? undefined : max,
          avg: count > 0 ? Number((sum / count).toFixed(3)) : undefined,
          uniqueCount: uniqueVals.size,
        };
      } else {
        stats[key] = {
          isNumeric: false,
          count,
          uniqueCount: uniqueVals.size,
        };
      }
    }
    return stats;
  }, [propertyKeys, rawFeatures]);

  // 过滤要素列表
  const dataSource = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    return rawFeatures
      .map((f: any, index: number) => ({
        _key: String(index),
        _index: index,
        _feature: f,
        _geomType: f.geometry?.type || "Unknown",
        ...(f.properties || {}),
      }))
      .filter((row: any) => {
        if (!query) return true;
        return propertyKeys.some((k) =>
          String(row[k] ?? "")
            .toLowerCase()
            .includes(query)
        );
      });
  }, [rawFeatures, propertyKeys, searchQuery]);

  // 保存单元格编辑，保留数值与布尔类型，防止类型全量退化为字符串
  const handleSaveCell = (index: number, key: string) => {
    if (!onUpdateFeatureProperties) return;
    const feat = rawFeatures[index];
    if (!feat) return;

    const oldVal = feat.properties?.[key];
    const trimmed = editVal.trim();
    let finalVal: any = trimmed;

    if (trimmed === "") {
      finalVal = null;
    } else if (typeof oldVal === "number" || (!isNaN(Number(trimmed)) && !trimmed.startsWith("0x"))) {
      const num = Number(trimmed);
      if (Number.isFinite(num)) finalVal = num;
    } else if (trimmed.toLowerCase() === "true") {
      finalVal = true;
    } else if (trimmed.toLowerCase() === "false") {
      finalVal = false;
    }

    const updatedProps = { ...(feat.properties || {}), [key]: finalVal };
    onUpdateFeatureProperties(index, updatedProps);
    setEditingCell(null);
    message.success(`已更新要素 #${index + 1} 的属性 [${key}]`);
  };

  const handleCreateField = () => {
    const trimmed = newFieldName.trim();
    if (!trimmed) {
      message.warning("请输入有效的属性字段名称");
      return;
    }
    if (RESERVED_KEYS.has(trimmed)) {
      message.warning(`[${trimmed}] 为系统保留字段名，请使用其他名称`);
      return;
    }
    if (propertyKeys.includes(trimmed)) {
      message.warning("该属性字段已存在");
      return;
    }

    let defaultVal: any = newFieldDefaultVal.trim();
    if (newFieldType === "integer") {
      defaultVal = defaultVal === "" ? 0 : parseInt(defaultVal, 10) || 0;
    } else if (newFieldType === "double") {
      defaultVal = defaultVal === "" ? 0.0 : parseFloat(defaultVal) || 0.0;
    } else if (newFieldType === "boolean") {
      defaultVal = defaultVal.toLowerCase() === "true";
    }

    if (onAddField) {
      onAddField(trimmed, defaultVal);
      message.success(`已新增属性列 [${trimmed}] (${newFieldType})`);
    }
    setAddFieldModalOpen(false);
    setNewFieldName("");
    setNewFieldDefaultVal("");
  };

  const columns: TableProps<any>["columns"] = useMemo(() => {
    const cols: TableProps<any>["columns"] = [
      {
        title: "#",
        dataIndex: "_index",
        key: "_index",
        width: 48,
        align: "center",
        render: (idx) => (
          <Text type="secondary" style={{ fontSize: 11 }}>
            {idx + 1}
          </Text>
        ),
      },
      {
        title: "几何",
        dataIndex: "_geomType",
        key: "_geomType",
        width: 75,
        render: (t) => {
          let color = "default";
          if (t.includes("Polygon")) color = "cyan";
          else if (t.includes("Line")) color = "orange";
          else if (t.includes("Point")) color = "green";
          return <Tag color={color} style={{ fontSize: 10, margin: 0 }}>{t}</Tag>;
        },
      },
    ];

    propertyKeys.forEach((key) => {
      const stat = columnStats[key];
      const statsTooltip = stat?.isNumeric
        ? `数值列 | 均值: ${stat.avg} | 范围: [${stat.min}, ${stat.max}] | 记录: ${stat.count}`
        : `文本列 | 唯一值数: ${stat?.uniqueCount} | 非空记录: ${stat?.count}`;

      cols.push({
        title: (
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 4 }}>
            <Tooltip title={statsTooltip}>
              <span style={{ fontSize: 11, fontWeight: 600, cursor: "help" }}>
                {key}
                {stat?.isNumeric && (
                  <span style={{ color: "#38bdf8", marginLeft: 2, fontSize: 9 }}>#</span>
                )}
              </span>
            </Tooltip>
            {onDeleteField && (
              <Popconfirm
                title={`确认删除字段 [${key}]?`}
                onConfirm={(e) => {
                  e?.stopPropagation();
                  onDeleteField(key);
                }}
                okText="删除"
                cancelText="取消"
              >
                <Button
                  type="text"
                  size="small"
                  icon={<DeleteOutlined style={{ fontSize: 9, color: "var(--glass-muted, #94a3b8)" }} />}
                  style={{ width: 14, height: 14, padding: 0 }}
                  onClick={(e) => e.stopPropagation()}
                />
              </Popconfirm>
            )}
          </div>
        ),
        dataIndex: key,
        key,
        ellipsis: true,
        sorter: (a: any, b: any) => {
          const valA = a[key];
          const valB = b[key];
          if (typeof valA === "number" && typeof valB === "number") return valA - valB;
          return String(valA ?? "").localeCompare(String(valB ?? ""));
        },
        render: (val, record) => {
          const isEditing =
            editingCell?.index === record._index && editingCell?.key === key;
          if (isEditing) {
            return (
              <Space
                size={2}
                onClick={(e) => e.stopPropagation()}
                style={{ width: "100%" }}
              >
                <Input
                  size="small"
                  value={editVal}
                  onChange={(e) => setEditVal(e.target.value)}
                  onPressEnter={() => handleSaveCell(record._index, key)}
                  autoFocus
                  style={{ height: 20, fontSize: 11, padding: "0 4px" }}
                />
                <Button
                  type="text"
                  size="small"
                  icon={<CheckOutlined style={{ fontSize: 10, color: "#10b981" }} />}
                  style={{ width: 18, height: 18, padding: 0 }}
                  onClick={() => handleSaveCell(record._index, key)}
                />
                <Button
                  type="text"
                  size="small"
                  icon={<CloseOutlined style={{ fontSize: 10, color: "#94a3b8" }} />}
                  style={{ width: 18, height: 18, padding: 0 }}
                  onClick={() => setEditingCell(null)}
                />
              </Space>
            );
          }
          return (
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 4,
                cursor: onUpdateFeatureProperties ? "text" : "default",
              }}
              onDoubleClick={(e) => {
                if (!onUpdateFeatureProperties) return;
                e.stopPropagation();
                setEditingCell({ index: record._index, key });
                setEditVal(String(val ?? ""));
              }}
            >
              <span
                title={String(val ?? "")}
                style={{
                  fontSize: 11,
                  color: typeof val === "number" ? "#38bdf8" : "inherit",
                }}
              >
                {val == null ? <Text type="secondary">-</Text> : String(val)}
              </span>
              {onUpdateFeatureProperties && (
                <Button
                  type="text"
                  size="small"
                  icon={<EditOutlined style={{ fontSize: 9, color: "var(--glass-muted, #94a3b8)" }} />}
                  style={{ width: 14, height: 14, padding: 0 }}
                  onClick={(e) => {
                    e.stopPropagation();
                    setEditingCell({ index: record._index, key });
                    setEditVal(String(val ?? ""));
                  }}
                />
              )}
            </div>
          );
        },
      });
    });

    cols.push({
      title: "操作",
      key: "_action",
      width: onDeleteFeatures ? 75 : 50,
      fixed: "right",
      render: (_, record) => (
        <Space size={2} onClick={(e) => e.stopPropagation()}>
          <Tooltip title="缩放聚焦至要素">
            <Button
              type="text"
              size="small"
              icon={<AimOutlined />}
              style={{ color: "#38bdf8" }}
              onClick={() => {
                onSelectFeatureIndex(record._index);
                onZoomToFeature(record._feature);
              }}
            />
          </Tooltip>
          {onDeleteFeatures && (
            <Popconfirm
              title="确定删除此要素？"
              onConfirm={() => onDeleteFeatures([record._index])}
              okText="删除"
              cancelText="取消"
              okButtonProps={{ danger: true }}
            >
              <Tooltip title="删除要素">
                <Button
                  type="text"
                  size="small"
                  danger
                  icon={<DeleteOutlined style={{ fontSize: 11 }} />}
                />
              </Tooltip>
            </Popconfirm>
          )}
        </Space>
      ),
    });

    return cols;
  }, [
    propertyKeys,
    columnStats,
    editingCell,
    editVal,
    onDeleteField,
    onDeleteFeatures,
    onSelectFeatureIndex,
    onZoomToFeature,
    onUpdateFeatureProperties,
  ]);

  if (!layer) return null;

  return (
    <Drawer
      title={
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", width: "100%" }}>
          <Space size={8}>
            <TableOutlined style={{ color: "#38bdf8" }} />
            <Text strong style={{ fontSize: 13 }}>
              属性表: {layer.name}
            </Text>
            <Tag color="cyan">{rawFeatures.length} 个要素</Tag>
            {propertyKeys.length > 0 && (
              <Text type="secondary" style={{ fontSize: 11 }}>
                ({propertyKeys.length} 个属性字段)
              </Text>
            )}
            {onAddField && (
              <Button
                size="small"
                type="dashed"
                icon={<PlusOutlined style={{ fontSize: 11 }} />}
                style={{ fontSize: 11, height: 22 }}
                onClick={() => setAddFieldModalOpen(true)}
              >
                新增字段
              </Button>
            )}
          </Space>

          <Space size={10}>
            {selectedRowKeys.length > 0 && onDeleteFeatures && (
              <Popconfirm
                title={`确定批量删除选中的 ${selectedRowKeys.length} 个要素？`}
                onConfirm={() => {
                  const idxs = selectedRowKeys.map((k) => Number(k));
                  onDeleteFeatures(idxs);
                  setSelectedRowKeys([]);
                  onMultiSelectionChange?.([]);
                }}
                okText="删除"
                cancelText="取消"
                okButtonProps={{ danger: true }}
              >
                <Button size="small" danger icon={<DeleteOutlined />}>
                  批量删除 ({selectedRowKeys.length})
                </Button>
              </Popconfirm>
            )}
            <Input
              prefix={<SearchOutlined style={{ color: "#94a3b8" }} />}
              placeholder="搜索要素属性..."
              allowClear
              size="small"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              style={{ width: 180 }}
            />
            <Button
              size="small"
              icon={<DownloadOutlined />}
              onClick={() => exportGeoJsonFile(layer)}
            >
              导出 GeoJSON
            </Button>
            <Button
              type="text"
              size="small"
              icon={<CloseOutlined />}
              onClick={() => {
                setSelectedRowKeys([]);
                onMultiSelectionChange?.([]);
                onClose();
              }}
            />
          </Space>
        </div>
      }
      placement="bottom"
      open={open}
      onClose={() => {
        setSelectedRowKeys([]);
        onMultiSelectionChange?.([]);
        onClose();
      }}
      height={280}
      closable={false}
      mask={false}
      styles={{
        body: { padding: 0, overflow: "hidden" },
        header: {
          padding: "8px 16px",
          background: "var(--color-surface, #1e293b)",
          borderBottom: "1px solid var(--color-border, #334155)",
        },
      }}
      rootStyle={{
        boxShadow: "0 -4px 16px rgba(0, 0, 0, 0.25)",
      }}
    >
      <Table
        dataSource={dataSource}
        columns={columns}
        rowKey="_key"
        rowSelection={
          onDeleteFeatures
            ? {
                selectedRowKeys,
                onChange: (keys) => {
                  setSelectedRowKeys(keys);
                  onMultiSelectionChange?.(keys.map((k) => Number(k)));
                },
              }
            : undefined
        }
        size="small"
        pagination={{
          defaultPageSize: 20,
          pageSizeOptions: ["10", "20", "50", "100"],
          showSizeChanger: true,
          showTotal: (total) => `共 ${total} 项`,
          size: "small",
          style: { margin: "6px 16px" },
        }}
        scroll={{ x: "max-content", y: 170 }}
        rowClassName={(record) =>
          record._index === selectedFeatureIndex ? "ant-table-row-selected" : ""
        }
        onRow={(record) => ({
          onClick: () => {
            // 单击行仅选择高亮，不破坏地图当前缩放视野
            onSelectFeatureIndex(record._index);
          },
          onDoubleClick: () => {
            // 双击行触发平滑缩放聚焦
            onSelectFeatureIndex(record._index);
            onZoomToFeature(record._feature);
          },
          style: {
            cursor: "pointer",
            background:
              record._index === selectedFeatureIndex
                ? "rgba(56, 189, 248, 0.15)"
                : undefined,
          },
        })}
      />

      <Modal
        title="新增属性字段"
        open={addFieldModalOpen}
        onOk={handleCreateField}
        onCancel={() => setAddFieldModalOpen(false)}
        okText="确认添加"
        cancelText="取消"
        width={360}
      >
        <div style={{ display: "flex", flexDirection: "column", gap: 10, paddingTop: 10 }}>
          <div>
            <div style={{ fontSize: 12, marginBottom: 4 }}>字段名称 (Key):</div>
            <Input
              size="small"
              placeholder="例如: tree_height, species, note"
              value={newFieldName}
              onChange={(e) => setNewFieldName(e.target.value)}
              autoFocus
            />
          </div>
          <div>
            <div style={{ fontSize: 12, marginBottom: 4 }}>字段数据类型:</div>
            <Select
              size="small"
              style={{ width: "100%" }}
              value={newFieldType}
              onChange={setNewFieldType}
              options={[
                { label: "字符串 (String / 文本)", value: "string" },
                { label: "整数 (Integer / 计数)", value: "integer" },
                { label: "双精度浮点数 (Double / 面积/高程/坐标)", value: "double" },
                { label: "布尔值 (Boolean / 是否)", value: "boolean" },
              ]}
            />
          </div>
          <div>
            <div style={{ fontSize: 12, marginBottom: 4 }}>默认初始值 (可选):</div>
            <Input
              size="small"
              placeholder={newFieldType === "integer" || newFieldType === "double" ? "0" : "默认为空"}
              value={newFieldDefaultVal}
              onChange={(e) => setNewFieldDefaultVal(e.target.value)}
            />
          </div>
        </div>
      </Modal>
    </Drawer>
  );
}
