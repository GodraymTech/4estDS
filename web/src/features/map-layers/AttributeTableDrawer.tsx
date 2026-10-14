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
} from "antd";
import type { TableProps } from "antd";
import {
  AimOutlined,
  CloseOutlined,
  SearchOutlined,
  TableOutlined,
  DownloadOutlined,
} from "@ant-design/icons";
import type { TempMapLayer } from "../../shared/api/types";
import { exportGeoJsonFile } from "./exportHelper";

const { Text } = Typography;

interface AttributeTableDrawerProps {
  layer: TempMapLayer | null;
  open: boolean;
  onClose: () => void;
  onZoomToFeature: (feature: any) => void;
  selectedFeatureIndex: number | null;
  onSelectFeatureIndex: (index: number | null) => void;
}

export function AttributeTableDrawer({
  layer,
  open,
  onClose,
  onZoomToFeature,
  selectedFeatureIndex,
  onSelectFeatureIndex,
}: AttributeTableDrawerProps) {
  const [searchQuery, setSearchQuery] = useState("");

  const rawFeatures = useMemo(() => {
    if (!layer?.geojson) return [];
    if (Array.isArray(layer.geojson.features)) return layer.geojson.features;
    if (layer.geojson.type === "Feature") return [layer.geojson];
    return [];
  }, [layer?.geojson]);

  // 提取动态属性字段
  const propertyKeys = useMemo(() => {
    const keys = new Set<string>();
    for (const f of rawFeatures) {
      if (f.properties && typeof f.properties === "object") {
        Object.keys(f.properties).forEach((k) => keys.add(k));
      }
    }
    return Array.from(keys);
  }, [rawFeatures]);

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

  const columns: TableProps<any>["columns"] = useMemo(() => {
    const cols: TableProps<any>["columns"] = [
      {
        title: "#",
        dataIndex: "_index",
        key: "_index",
        width: 60,
        align: "center",
        render: (idx) => <Text type="secondary" style={{ fontSize: 11 }}>{idx + 1}</Text>,
      },
      {
        title: "几何",
        dataIndex: "_geomType",
        key: "_geomType",
        width: 80,
        render: (t) => <Tag style={{ fontSize: 10, margin: 0 }}>{t}</Tag>,
      },
    ];

    propertyKeys.forEach((key) => {
      cols.push({
        title: key,
        dataIndex: key,
        key,
        ellipsis: true,
        sorter: (a: any, b: any) => {
          const valA = a[key];
          const valB = b[key];
          if (typeof valA === "number" && typeof valB === "number") return valA - valB;
          return String(valA ?? "").localeCompare(String(valB ?? ""));
        },
        render: (val) => (
          <span title={String(val ?? "")} style={{ fontSize: 12 }}>
            {val == null ? <Text type="secondary">-</Text> : String(val)}
          </span>
        ),
      });
    });

    cols.push({
      title: "操作",
      key: "_action",
      width: 70,
      fixed: "right",
      render: (_, record) => (
        <Tooltip title="聚焦">
          <Button
            type="text"
            size="small"
            icon={<AimOutlined />}
            style={{ color: "#38bdf8" }}
            onClick={(e) => {
              e.stopPropagation();
              onSelectFeatureIndex(record._index);
              onZoomToFeature(record._feature);
            }}
          />
        </Tooltip>
      ),
    });

    return cols;
  }, [propertyKeys, onSelectFeatureIndex, onZoomToFeature]);

  if (!layer) return null;

  return (
    <Drawer
      title={
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", width: "100%" }}>
          <Space size={8}>
            <TableOutlined style={{ color: "#38bdf8" }} />
            <Text strong style={{ fontSize: 14 }}>
              属性表: {layer.name}
            </Text>
            <Tag color="cyan">{rawFeatures.length} 个要素</Tag>
            {propertyKeys.length > 0 && (
              <Text type="secondary" style={{ fontSize: 12 }}>
                ({propertyKeys.length} 个属性字段)
              </Text>
            )}
          </Space>

          <Space size={12}>
            <Input
              prefix={<SearchOutlined style={{ color: "#94a3b8" }} />}
              placeholder="搜索要素属性..."
              allowClear
              size="small"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              style={{ width: 220 }}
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
              onClick={onClose}
            />
          </Space>
        </div>
      }
      placement="bottom"
      open={open}
      onClose={onClose}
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
    </Drawer>
  );
}
