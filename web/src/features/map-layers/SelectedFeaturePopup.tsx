import React, { useState, useEffect, useMemo } from "react";
import { Button, Input, Space, Tooltip, Tag, message } from "antd";
import {
  CloseOutlined,
  EditOutlined,
  CheckOutlined,
  DeleteOutlined,
  PlusOutlined,
  ToolOutlined,
  TableOutlined,
} from "@ant-design/icons";
import type { SelectedTempFeature } from "./tempLayersStore";
import { polygonAreaMeters, polylineLengthMeters } from "../../shared/lib/geodesy";

interface SelectedFeaturePopupProps {
  feature: SelectedTempFeature;
  map?: any;
  onClose: () => void;
  onEnterEdit?: (layerId: string) => void;
  onOpenAttributeTable?: (layerId: string) => void;
  onUpdateProperties: (newProps: Record<string, any>) => void;
}

export const SelectedFeaturePopup: React.FC<SelectedFeaturePopupProps> = ({
  feature,
  map,
  onClose,
  onEnterEdit,
  onOpenAttributeTable,
  onUpdateProperties,
}) => {
  const [editingKey, setEditingKey] = useState<string | null>(null);
  const [editVal, setEditVal] = useState<string>("");
  const [addingNew, setAddingNew] = useState(false);
  const [newKey, setNewKey] = useState("");
  const [newVal, setNewVal] = useState("");

  const effectiveLngLat = useMemo(() => {
    if (feature.lngLat) return feature.lngLat;
    const geom = feature.geometry;
    if (!geom || !geom.coordinates) return null;
    if (geom.type === "Point") return geom.coordinates;
    if (geom.type === "LineString" && geom.coordinates.length > 0) {
      return geom.coordinates[Math.floor(geom.coordinates.length / 2)];
    }
    if (geom.type === "Polygon" && geom.coordinates[0]?.length > 0) {
      return geom.coordinates[0][0];
    }
    return null;
  }, [feature.lngLat, feature.geometry]);

  const [screenPos, setScreenPos] = useState<{ x: number; y: number }>({
    x: feature.x ?? (typeof window !== "undefined" ? window.innerWidth / 2 - 90 : 200),
    y: feature.y ?? (typeof window !== "undefined" ? window.innerHeight / 2 - 120 : 200),
  });

  useEffect(() => {
    const nativeMap = map?.getNativeMap ? map.getNativeMap() : map;
    if (!nativeMap) return;

    const updatePosition = () => {
      try {
        const geom = feature.geometry;
        if (!geom) return;

        // 计算几何要素经纬度外包盒
        let minLng = Infinity, minLat = Infinity, maxLng = -Infinity, maxLat = -Infinity;
        const visit = (coord: any) => {
          if (typeof coord?.[0] === "number" && typeof coord?.[1] === "number") {
            const [lng, lat] = coord;
            if (lng < minLng) minLng = lng;
            if (lng > maxLng) maxLng = lng;
            if (lat < minLat) minLat = lat;
            if (lat > maxLat) maxLat = lat;
          } else if (Array.isArray(coord)) {
            coord.forEach(visit);
          }
        };
        visit(geom.coordinates);

        if (!Number.isFinite(minLng) || !Number.isFinite(minLat)) {
          if (feature.lngLat) {
            const p = nativeMap.project(feature.lngLat);
            if (p && Number.isFinite(p.x) && Number.isFinite(p.y)) {
              setScreenPos({
                x: Math.min(Math.max(16, p.x + 16), window.innerWidth - 180),
                y: Math.min(Math.max(68, p.y - 120), window.innerHeight - 340),
              });
            }
          }
          return;
        }

        const pTL = nativeMap.project([minLng, maxLat]);
        const pBR = nativeMap.project([maxLng, minLat]);
        const pTR = nativeMap.project([maxLng, maxLat]);
        const pBL = nativeMap.project([minLng, minLat]);

        const minX = Math.min(pTL.x, pBR.x, pTR.x, pBL.x);
        const maxX = Math.max(pTL.x, pBR.x, pTR.x, pBL.x);
        const minY = Math.min(pTL.y, pBR.y, pTR.y, pBL.y);
        const maxY = Math.max(pTL.y, pBR.y, pTR.y, pBL.y);

        const popupW = 165;
        const popupH = 260;
        let targetX = (minX + maxX) / 2 - popupW / 2;
        let targetY = minY - popupH - 14; // 首选：要素正上方 14px

        // 若上方空间不足，降级至要素正下方
        if (targetY < 68) {
          if (maxY + popupH + 14 <= window.innerHeight) {
            targetY = maxY + 14;
          } else if (maxX + popupW + 14 <= window.innerWidth) {
            // 右侧
            targetX = maxX + 14;
            targetY = Math.max(68, Math.min(minY, window.innerHeight - popupH - 20));
          } else {
            // 左侧
            targetX = Math.max(16, minX - popupW - 14);
            targetY = Math.max(68, Math.min(minY, window.innerHeight - popupH - 20));
          }
        }

        // 视口安全钳制
        targetX = Math.min(Math.max(16, targetX), window.innerWidth - popupW - 16);
        targetY = Math.min(Math.max(68, targetY), window.innerHeight - popupH - 16);

        setScreenPos({ x: targetX, y: targetY });
      } catch {
        // 容错
      }
    };

    updatePosition();
    nativeMap.on("move", updatePosition);
    nativeMap.on("zoom", updatePosition);
    return () => {
      nativeMap.off("move", updatePosition);
      nativeMap.off("zoom", updatePosition);
    };
  }, [map, feature.geometry, feature.lngLat]);

  // 计算空间几何度量（面积、周长、长度）
  const geomMetrics = useMemo(() => {
    const geom = feature.geometry;
    if (!geom) return null;
    const type = geom.type;

    if (type === "Polygon") {
      const areaM2 = polygonAreaMeters(geom.coordinates || []);
      let perimeterM = 0;
      (geom.coordinates || []).forEach((ring: any) => {
        perimeterM += polylineLengthMeters(ring || []);
      });
      return {
        type: "Polygon",
        color: "cyan",
        areaText: `${areaM2.toFixed(1)} m²`,
        lengthText: `周长: ${perimeterM >= 1000 ? (perimeterM / 1000).toFixed(2) + " km" : perimeterM.toFixed(1) + " m"}`,
      };
    } else if (type === "MultiPolygon") {
      let totalArea = 0;
      let totalPerimeter = 0;
      (geom.coordinates || []).forEach((polyRings: any) => {
        totalArea += polygonAreaMeters(polyRings || []);
        (polyRings || []).forEach((ring: any) => {
          totalPerimeter += polylineLengthMeters(ring || []);
        });
      });
      return {
        type: "MultiPolygon",
        color: "blue",
        areaText: `${totalArea.toFixed(1)} m²`,
        lengthText: `总周长: ${totalPerimeter.toFixed(1)} m`,
      };
    } else if (type === "LineString") {
      const lenM = polylineLengthMeters(geom.coordinates || []);
      return {
        type: "LineString",
        color: "orange",
        lengthText: `长度: ${lenM >= 1000 ? (lenM / 1000).toFixed(2) + " km" : lenM.toFixed(1) + " m"}`,
      };
    } else if (type === "MultiLineString") {
      let totalLen = 0;
      (geom.coordinates || []).forEach((line: any) => {
        totalLen += polylineLengthMeters(line || []);
      });
      return {
        type: "MultiLineString",
        color: "orange",
        lengthText: `总长: ${totalLen >= 1000 ? (totalLen / 1000).toFixed(2) + " km" : totalLen.toFixed(1) + " m"}`,
      };
    } else if (type === "Point" || type === "MultiPoint") {
      return {
        type: type === "Point" ? "Point" : "MultiPoint",
        color: "green",
        coordText: effectiveLngLat
          ? `经度: ${effectiveLngLat[0].toFixed(6)}°, 纬度: ${effectiveLngLat[1].toFixed(6)}°`
          : undefined,
      };
    }
    return null;
  }, [feature.geometry, effectiveLngLat]);

  const handleStartEdit = (k: string, currentVal: any) => {
    setEditingKey(k);
    setEditVal(String(currentVal ?? ""));
    setAddingNew(false);
  };

  const parseSmartValue = (v: string): any => {
    const trimmed = v.trim();
    if (trimmed === "") return null;
    if (trimmed === "true") return true;
    if (trimmed === "false") return false;
    if (!isNaN(Number(trimmed)) && !trimmed.startsWith("0x")) {
      return Number(trimmed);
    }
    return trimmed;
  };

  const handleSaveEdit = (k: string) => {
    const parsed = parseSmartValue(editVal);
    const updated = { ...feature.properties, [k]: parsed };
    onUpdateProperties(updated);
    setEditingKey(null);
    message.success(`已更新属性 [${k}]`);
  };

  const handleDeleteProp = (k: string) => {
    const updated = { ...feature.properties };
    delete updated[k];
    onUpdateProperties(updated);
    message.success(`已删除属性 [${k}]`);
  };

  const handleAddProp = () => {
    const trimmedKey = newKey.trim();
    if (!trimmedKey) {
      message.warning("请输入有效的属性名称");
      return;
    }
    const parsed = parseSmartValue(newVal);
    const updated = { ...feature.properties, [trimmedKey]: parsed };
    onUpdateProperties(updated);
    setAddingNew(false);
    setNewKey("");
    setNewVal("");
    message.success(`已添加属性 [${trimmedKey}]`);
  };

  const propEntries = Object.entries(feature.properties || {}).filter(
    ([k]) => !k.startsWith("_")
  );

  return (
    <div
      style={{
        position: "absolute",
        left: screenPos.x,
        top: screenPos.y,
        zIndex: 20,
        width: 165,
        maxHeight: 330,
        background: "var(--glass-bg, rgba(15, 23, 42, 0.94))",
        backdropFilter: "blur(20px)",
        WebkitBackdropFilter: "blur(20px)",
        borderRadius: 10,
        border: `1px solid ${feature.color}66`,
        boxShadow: "0 12px 32px rgba(0, 0, 0, 0.45)",
        padding: "10px 12px",
        color: "var(--glass-text, #f8fafc)",
        display: "flex",
        flexDirection: "column",
        gap: 6,
      }}
    >
      {/* 头部：图层信息与操作入口 */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          borderBottom: "1px solid rgba(255,255,255,0.12)",
          paddingBottom: 6,
        }}
      >
        <Space size={6} style={{ overflow: "hidden", minWidth: 0, flex: 1 }}>
          <span
            style={{
              width: 9,
              height: 9,
              borderRadius: "50%",
              backgroundColor: feature.color,
              display: "inline-block",
              flexShrink: 0,
            }}
          />
          <span
            style={{
              fontSize: 12,
              fontWeight: 600,
              overflow: "hidden",
              textOverflow: "ellipsis",
              whiteSpace: "nowrap",
            }}
            title={feature.layerName}
          >
            {feature.layerName}
          </span>
          {(() => {
            const rawIdx =
              feature.featureIndex ??
              (feature.properties?._fid !== undefined
                ? Number(feature.properties._fid)
                : typeof feature.featureId === "number"
                ? feature.featureId
                : undefined);
            if (rawIdx !== undefined && !isNaN(rawIdx)) {
              return (
                <span style={{ fontSize: 10, color: "var(--glass-muted, #94a3b8)" }}>
                  #{rawIdx + 1}
                </span>
              );
            }
            return null;
          })()}
        </Space>
        <Space size={3}>
          {feature.layerId && onOpenAttributeTable && (
            <Tooltip title="定位至属性表">
              <Button
                type="text"
                size="small"
                icon={<TableOutlined />}
                style={{
                  width: 22,
                  height: 22,
                  padding: 0,
                  color: "#38bdf8",
                  fontSize: 12,
                }}
                onClick={() => onOpenAttributeTable(feature.layerId!)}
              />
            </Tooltip>
          )}
          {feature.layerId && onEnterEdit && (
            <Tooltip title="编辑图层">
              <Button
                type="text"
                size="small"
                icon={<ToolOutlined />}
                style={{
                  width: 22,
                  height: 22,
                  padding: 0,
                  color: "#10b981",
                  fontSize: 12,
                }}
                onClick={() => onEnterEdit(feature.layerId!)}
              />
            </Tooltip>
          )}
          <Button
            type="text"
            size="small"
            icon={<CloseOutlined />}
            style={{
              width: 20,
              height: 20,
              padding: 0,
              color: "var(--glass-muted, #94a3b8)",
              fontSize: 12,
            }}
            onClick={onClose}
          />
        </Space>
      </div>

      {/* 几何度量卡片 */}
      {geomMetrics && (
        <div
          style={{
            background: "rgba(255, 255, 255, 0.04)",
            border: "1px solid rgba(255, 255, 255, 0.08)",
            borderRadius: 6,
            padding: "5px 8px",
            fontSize: 11,
            display: "flex",
            flexDirection: "column",
            gap: 2,
          }}
        >
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
            <Tag color={geomMetrics.color as any} style={{ fontSize: 10, height: 16, lineHeight: "14px", margin: 0, padding: "0 4px" }}>
              {geomMetrics.type}
            </Tag>
          </div>
          {effectiveLngLat && (
            <span style={{ fontSize: 10, color: "var(--glass-muted, #94a3b8)" }}>
              {effectiveLngLat[0].toFixed(4)}°, {effectiveLngLat[1].toFixed(4)}°
            </span>
          )}
          {geomMetrics.areaText && (
            <div style={{ color: "#7b61e4ff", fontWeight: 500, fontSize: 11 }}>
              面积: {geomMetrics.areaText}
            </div>
          )}
          {geomMetrics.lengthText && (
            <div style={{ color: "var(--glass-muted, #cbd5e1)", fontSize: 10.5 }}>
              {geomMetrics.lengthText}
            </div>
          )}
          {geomMetrics.coordText && (
            <div style={{ color: "var(--glass-muted, #cbd5e1)", fontSize: 10.5 }}>
              {geomMetrics.coordText}
            </div>
          )}
        </div>
      )}

      {/* 按钮栏 */}
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          borderTop: "1px solid rgba(255,255,255,0.08)",
          paddingTop: 4,
        }}
      >
        {!addingNew && (
          <Button
            type="dashed"
            size="small"
            icon={<PlusOutlined style={{ fontSize: 10 }} />}
            style={{ fontSize: 10, height: 20, padding: "0 6px" }}
            onClick={() => setAddingNew(true)}
          >
            添加属性
          </Button>
        )}
        <div style={{ flex: 1 }} />
        <span style={{ fontSize: 10, color: "var(--glass-muted, #64748b)" }}>
          {propEntries.length} 项属性
        </span>
      </div>

      {/* 属性列表 */}
      <div
        style={{
          flex: 1,
          overflowY: "auto",
          fontSize: 11,
          display: "flex",
          flexDirection: "column",
          gap: 4,
          paddingRight: 2,
          maxHeight: 140,
        }}
      >
        {propEntries.length === 0 && !addingNew ? (
          <div style={{ color: "var(--glass-muted, #94a3b8)", padding: "4px 0", fontSize: 11 }}>
            该要素无属性字段
          </div>
        ) : (
          propEntries.map(([k, v]) => {
            const isEditing = editingKey === k;
            return (
              <div
                key={k}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  padding: "2px 4px",
                  borderRadius: 4,
                  background: isEditing ? "rgba(56, 189, 248, 0.1)" : "rgba(255,255,255,0.02)",
                }}
              >
                <span
                  style={{
                    color: "var(--glass-muted, #94a3b8)",
                    fontWeight: 500,
                    maxWidth: 100,
                    overflow: "hidden",
                    textOverflow: "ellipsis",
                    whiteSpace: "nowrap",
                  }}
                  title={k}
                >
                  {k}:
                </span>
                {isEditing ? (
                  <Space size={2} style={{ flex: 1, marginLeft: 6, justifyContent: "flex-end" }}>
                    <Input
                      size="small"
                      value={editVal}
                      onChange={(e) => setEditVal(e.target.value)}
                      onPressEnter={() => handleSaveEdit(k)}
                      autoFocus
                      style={{ height: 20, fontSize: 11, padding: "0 4px", width: 100 }}
                    />
                    <Button
                      type="text"
                      size="small"
                      icon={<CheckOutlined style={{ fontSize: 10, color: "#10b981" }} />}
                      style={{ width: 18, height: 18, padding: 0 }}
                      onClick={() => handleSaveEdit(k)}
                    />
                    <Button
                      type="text"
                      size="small"
                      icon={<CloseOutlined style={{ fontSize: 10, color: "#94a3b8" }} />}
                      style={{ width: 18, height: 18, padding: 0 }}
                      onClick={() => setEditingKey(null)}
                    />
                  </Space>
                ) : (
                  <div style={{ display: "flex", alignItems: "center", gap: 4, maxWidth: 170 }}>
                    <span
                      style={{
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                        whiteSpace: "nowrap",
                        color: typeof v === "number" ? "#38bdf8" : "inherit",
                        fontWeight: typeof v === "number" ? 500 : "normal",
                      }}
                      title={String(v ?? "")}
                    >
                      {v == null ? "-" : String(v)}
                    </span>
                    <Button
                      type="text"
                      size="small"
                      icon={<EditOutlined style={{ fontSize: 9, color: "var(--glass-muted, #94a3b8)" }} />}
                      style={{ width: 16, height: 16, padding: 0 }}
                      onClick={() => handleStartEdit(k, v)}
                    />
                    <Button
                      type="text"
                      size="small"
                      icon={<DeleteOutlined style={{ fontSize: 9, color: "var(--glass-muted, #94a3b8)" }} />}
                      style={{ width: 16, height: 16, padding: 0 }}
                      onClick={() => handleDeleteProp(k)}
                    />
                  </div>
                )}
              </div>
            );
          })
        )}

        {/* 新增属性行 */}
        {addingNew && (
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 4,
              padding: "4px 0",
              borderTop: "1px dashed rgba(255,255,255,0.15)",
            }}
          >
            <Input
              size="small"
              placeholder="属性名"
              value={newKey}
              onChange={(e) => setNewKey(e.target.value)}
              style={{ width: 80, height: 20, fontSize: 10, padding: "0 4px" }}
              autoFocus
            />
            <Input
              size="small"
              placeholder="属性值"
              value={newVal}
              onChange={(e) => setNewVal(e.target.value)}
              onPressEnter={handleAddProp}
              style={{ flex: 1, height: 20, fontSize: 10, padding: "0 4px" }}
            />
            <Button
              type="text"
              size="small"
              icon={<CheckOutlined style={{ fontSize: 10, color: "#10b981" }} />}
              style={{ width: 18, height: 18, padding: 0 }}
              onClick={handleAddProp}
            />
            <Button
              type="text"
              size="small"
              icon={<CloseOutlined style={{ fontSize: 10, color: "#94a3b8" }} />}
              style={{ width: 18, height: 18, padding: 0 }}
              onClick={() => setAddingNew(false)}
            />
          </div>
        )}
      </div>

    </div>
  );
};
