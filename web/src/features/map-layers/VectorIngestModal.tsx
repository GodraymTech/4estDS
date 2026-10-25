import { useState, useEffect } from "react";
import {
  Modal,
  Radio,
  Input,
  Select,
  Space,
  Typography,
  Alert,
  message,
  Card,
  Tag,
} from "antd";
import {
  DatabaseOutlined,
  BorderOutlined,
  AimOutlined,
  AlertOutlined,
} from "@ant-design/icons";
import type { AssetRow, TempMapLayer } from "../../shared/api/types";
import { endpoints } from "../../shared/api/endpoints";
import { SPECIES_CODE_TO_CN } from "../../shared/lib/species";
import union from "@turf/union";
import { featureCollection } from "@turf/helpers";

const { Text, Paragraph } = Typography;

interface VectorIngestModalProps {
  open: boolean;
  layer: TempMapLayer | null;
  onClose: () => void;
  onSuccess?: () => void;
  currentTractId?: string | null;
}

export function VectorIngestModal({
  open,
  layer,
  onClose,
  onSuccess,
  currentTractId,
}: VectorIngestModalProps) {
  const [channel, setChannel] = useState<"effective_area" | "tree_obs" | "library" | "invasion_patches">("effective_area");
  const [submitting, setSubmitting] = useState(false);

  // 通道 1: 通用资产库状态
  const [assetName, setAssetName] = useState("");
  const [assetCategory, setAssetCategory] = useState("通用");
  const [assetDesc, setAssetDesc] = useState("");

  // 通道 2: 地块有效作业区状态
  const [tractList, setTractList] = useState<Array<{ id: string; name: string; tract_id: string }>>([]);
  const [selectedTractId, setSelectedTractId] = useState<string | null>(null);

  // 通道 4: 入侵种检测库状态
  const [tiffList, setTiffList] = useState<AssetRow[]>([]);
  const [selectedTiffKey, setSelectedTiffKey] = useState<string | null>(null);
  const [invasionTractId, setInvasionTractId] = useState("");
  const [invasionPhaseId, setInvasionPhaseId] = useState("");
  const [invasionSpecies, setInvasionSpecies] = useState("spartina_alterniflora");

  // 初始化图层信息
  useEffect(() => {
    if (layer) {
      setAssetName(layer.name.replace(/\.[^/.]+$/, ""));
      setAssetDesc(`入库图层内含 ${layer.featureCount} 个要素。`);
    }
  }, [layer]);

  // 加载地块与 TIFF 列表
  useEffect(() => {
    if (open) {
      endpoints.listTracts()
        .then((res: any[]) => {
          const seen = new Set<string>();
          const list: Array<{ id: string; name: string; tract_id: string }> = [];
          for (const t of res || []) {
            const id = t.tract_pk || t.tract_id;
            if (!id || seen.has(id)) continue;
            seen.add(id);
            const regionParts = [t.city, t.county, t.town].filter(Boolean);
            const regionStr = regionParts.length > 0 ? regionParts.join("-") : "";
            const displayName = regionStr ? `${regionStr} · ${t.tract_id}` : t.tract_id;
            list.push({
              id,
              name: displayName,
              tract_id: t.tract_id || id,
            });
          }
          setTractList(list);
          if (currentTractId && list.some((t) => t.id === currentTractId || t.tract_id === currentTractId)) {
            const matched = list.find((t) => t.id === currentTractId || t.tract_id === currentTractId);
            setSelectedTractId(matched?.id ?? list[0]?.id ?? null);
          } else if (list.length > 0) {
            setSelectedTractId(list[0].id);
          }
        })
        .catch(() => {});

      endpoints.listAssets()
        .then((rows) => {
          const valid = (rows || []).filter((r) => r.tiff_id && r.phase_id && r.tract_id);
          setTiffList(valid);
          if (valid.length > 0) {
            const matched = currentTractId
              ? valid.find((r) => r.tract_id === currentTractId || r.tract_pk === currentTractId) || valid[0]
              : valid[0];
            setSelectedTiffKey(`${matched.phase_id}|${matched.tiff_id}`);
            setInvasionTractId(matched.tract_id || "");
            setInvasionPhaseId(matched.phase_id || "");
          }
        })
        .catch(() => {});
    }
  }, [open, currentTractId]);

  if (!layer) return null;

  const hasPolygons = (layer.geometryTypes || []).some((t) => t.includes("Polygon"));

  // 1. 存入通用矢量资产库
  const handleSaveToLibrary = async () => {
    if (!assetName.trim()) {
      message.warning("请输入矢量资产名称");
      return;
    }
    setSubmitting(true);
    try {
      await endpoints.createCustomVectorLayer({
        name: assetName.trim(),
        category: assetCategory,
        tract_id: selectedTractId || null,
        geojson: layer.geojson,
        source_crs: layer.sourceCrs,
        style_config: layer.symbology,
      });
      message.success(`已将 [${assetName.trim()}] 存入服务器数据库`);
      onSuccess?.();
      onClose();
    } catch (err: any) {
      message.error(err.message || "保存至数据库失败");
    } finally {
      setSubmitting(false);
    }
  };

  // 2. 沉淀为地块有效作业区
  const handleSaveToEffectiveArea = async () => {
    if (!selectedTractId) {
      message.warning("请选择目标地块");
      return;
    }
    const features = layer.geojson?.features || [];
    const polygonFeatures = features.filter((f: any) =>
      f.geometry?.type === "Polygon" || f.geometry?.type === "MultiPolygon"
    );
    if (polygonFeatures.length === 0) {
      message.error("当前图层未检测到有效的多边形要素，无法作为作业区");
      return;
    }

    setSubmitting(true);
    try {
      let mergedGeom: any = null;
      if (polygonFeatures.length === 1) {
        mergedGeom = polygonFeatures[0].geometry;
      } else {
        try {
          const fc = featureCollection(polygonFeatures);
          const unioned = union(fc as any);
          mergedGeom = unioned?.geometry;
        } catch {
          // 若 union 拓扑计算异常，退化为 MultiPolygon 组合
          const allCoordinates: any[] = [];
          for (const pf of polygonFeatures) {
            if (pf.geometry.type === "Polygon") {
              allCoordinates.push(pf.geometry.coordinates);
            } else if (pf.geometry.type === "MultiPolygon") {
              allCoordinates.push(...pf.geometry.coordinates);
            }
          }
          mergedGeom = {
            type: "MultiPolygon",
            coordinates: allCoordinates,
          };
        }
      }

      await endpoints.putEffectiveArea(selectedTractId, {
        geometry: mergedGeom,
        updated_at: new Date().toISOString(),
      });
      message.success("已成功将图层要素沉淀为该地块的有效作业边界");
      onSuccess?.();
      onClose();
    } catch (err: any) {
      message.error(err.message || "更新地块有效作业区失败");
    } finally {
      setSubmitting(false);
    }
  };

  // 4. 存入入侵种检测库
  const handleSaveToInvasionPatches = async () => {
    const matchedTiff = selectedTiffKey
      ? tiffList.find((r) => `${r.phase_id}|${r.tiff_id}` === selectedTiffKey)
      : null;
    const tractId = (matchedTiff?.tract_id || invasionTractId).trim();
    const phaseId = (matchedTiff?.phase_id || invasionPhaseId).trim();
    const tiffId = matchedTiff?.tiff_id || null;

    if (!tractId || !phaseId) {
      message.warning("请选择目标影像或填写地块与时相");
      return;
    }

    setSubmitting(true);
    try {
      const res = await endpoints.ingestInvasionLayer({
        tract_id: tractId,
        phase_id: phaseId,
        tiff_id: tiffId,
        species: invasionSpecies,
        geojson: layer.geojson,
      });
      message.success(`已入库 ${res.saved_count} 个斑块（${res.total_area_hm2.toFixed(4)} hm²）`);
      onSuccess?.();
      onClose();
    } catch (err: any) {
      message.error(err.message || "写入入侵种检测库失败");
    } finally {
      setSubmitting(false);
    }
  };

  const handleSubmit = () => {
    if (channel === "library") {
      handleSaveToLibrary();
    } else if (channel === "effective_area") {
      handleSaveToEffectiveArea();
    } else if (channel === "invasion_patches") {
      handleSaveToInvasionPatches();
    } else {
      message.info("单木台账沉淀请前往【台账】页面导入外源检测框");
      onClose();
    }
  };

  return (
    <Modal
      open={open}
      title={
        <Space size={8}>
          <DatabaseOutlined style={{ color: "#38bdf8" }} />
          <span>将矢量存入数据库</span>
        </Space>
      }
      onCancel={onClose}
      onOk={handleSubmit}
      confirmLoading={submitting}
      okText="确认"
      cancelText="取消"
      width={550}
      destroyOnClose
    >
      <div style={{ marginBottom: 14 }}>
        <Paragraph type="secondary" style={{ fontSize: 13, margin: 0 }}>
          将 <b>{layer.name}</b>（{layer.featureCount} 个要素，类型: {layer.geometryTypes?.join("/") || "要素"}）写入目标业务数据表。
        </Paragraph>
      </div>

      <Radio.Group
        value={channel}
        onChange={(e) => setChannel(e.target.value)}
        style={{
          width: "100%",
          display: "grid",
          gridTemplateColumns: "1fr 1fr",
          gap: 10,
          marginBottom: 16,
        }}
      >
        <Card
          size="small"
          hoverable
          onClick={() => setChannel("effective_area")}
          style={{
            borderColor: channel === "effective_area" ? "#38bdf8" : undefined,
            background: channel === "effective_area" ? "rgba(56, 189, 248, 0.06)" : undefined,
            cursor: "pointer",
          }}
        >
          <Radio value="effective_area" style={{ width: "100%" }}>
            <Space direction="vertical" size={2} style={{ width: "100%" }}>
              <div style={{ fontWeight: 600, fontSize: 13, display: "flex", alignItems: "center", gap: 6 }}>
                <BorderOutlined style={{ color: "#f59e0b" }} /> 表1: 地块有效面积
              </div>
              <Text type="secondary" style={{ fontSize: 12 }}>
                勾勒「有效作业区域」红线边界
              </Text>
            </Space>
          </Radio>
        </Card>

        <Card
          size="small"
          hoverable
          onClick={() => setChannel("tree_obs")}
          style={{
            borderColor: channel === "tree_obs" ? "#38bdf8" : undefined,
            background: channel === "tree_obs" ? "rgba(56, 189, 248, 0.06)" : undefined,
            cursor: "pointer",
          }}
        >
          <Radio value="tree_obs" style={{ width: "100%" }}>
            <Space direction="vertical" size={2} style={{ width: "100%" }}>
              <div style={{ fontWeight: 600, fontSize: 13, display: "flex", alignItems: "center", gap: 6 }}>
                <AimOutlined style={{ color: "#10b981" }} /> 表2: 单木观测台账
              </div>
              <Text type="secondary" style={{ fontSize: 12 }}>
                单株定位与树冠轮廓记录
              </Text>
            </Space>
          </Radio>
        </Card>

        <Card
          size="small"
          hoverable
          onClick={() => setChannel("invasion_patches")}
          style={{
            borderColor: channel === "invasion_patches" ? "#38bdf8" : undefined,
            background: channel === "invasion_patches" ? "rgba(56, 189, 248, 0.06)" : undefined,
            cursor: "pointer",
          }}
        >
          <Radio value="invasion_patches" style={{ width: "100%" }}>
            <Space direction="vertical" size={2} style={{ width: "100%" }}>
              <div style={{ fontWeight: 600, fontSize: 13, display: "flex", alignItems: "center", gap: 6 }}>
                <AlertOutlined style={{ color: "#eb2f96" }} /> 表3: 入侵种检测库
              </div>
              <Text type="secondary" style={{ fontSize: 12 }}>
                存入互花米草等入侵种斑块多边形
              </Text>
            </Space>
          </Radio>
        </Card>

        <Card
          size="small"
          hoverable
          onClick={() => setChannel("library")}
          style={{
            borderColor: channel === "library" ? "#38bdf8" : undefined,
            background: channel === "library" ? "rgba(56, 189, 248, 0.06)" : undefined,
            cursor: "pointer",
          }}
        >
          <Radio value="library" style={{ width: "100%" }}>
            <Space direction="vertical" size={2} style={{ width: "100%" }}>
              <div style={{ fontWeight: 600, fontSize: 13, display: "flex", alignItems: "center", gap: 6 }}>
                <DatabaseOutlined style={{ color: "#38bdf8" }} /> 表4: 通用矢量资产
              </div>
              <Text type="secondary" style={{ fontSize: 12 }}>
                存储其他不便归类的矢量数据
              </Text>
            </Space>
          </Radio>
        </Card>

      </Radio.Group>

      {/* 各通道专属配置区域 */}
      {channel === "library" && (
        <Space direction="vertical" style={{ width: "100%" }} size={12}>
          <div style={{ display: "grid", gridTemplateColumns: "70px 1fr", alignItems: "center", gap: 10 }}>
            <Text style={{ fontSize: 12, fontWeight: 500 }}>资产名称</Text>
            <Input
              value={assetName}
              onChange={(e) => setAssetName(e.target.value)}
              placeholder="例如: 2025红树林真值对比图层"
            />
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "70px 1fr", alignItems: "center", gap: 10 }}>
            <Text style={{ fontSize: 12, fontWeight: 500 }}>选择地块</Text>
            <Select
              allowClear
              placeholder="可留空（代表全域通用资产）"
              value={selectedTractId || undefined}
              onChange={(val) => setSelectedTractId(val || null)}
              style={{ width: "100%" }}
              options={tractList.map((t) => ({ label: t.name, value: t.id }))}
            />
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "70px 1fr", alignItems: "center", gap: 10 }}>
            <Text style={{ fontSize: 12, fontWeight: 500 }}>分类标签</Text>
            <Select
              value={assetCategory}
              onChange={setAssetCategory}
              style={{ width: "100%" }}
              options={[
                { label: "通用", value: "通用" },
                { label: "真值核查", value: "真值核查" },
                { label: "林班区划", value: "林班区划" },
                { label: "作业边界", value: "作业边界" },
                { label: "道路水系", value: "道路水系" },
                { label: "生态监测", value: "生态监测" },
              ]}
            />
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "70px 1fr", alignItems: "flex-start", gap: 10 }}>
            <Text style={{ fontSize: 12, fontWeight: 500, marginTop: 4 }}>资产备注</Text>
            <Input.TextArea
              rows={2}
              value={assetDesc}
              onChange={(e) => setAssetDesc(e.target.value)}
              placeholder="说明图层来源、版本或适用范围 (选填)"
            />
          </div>
        </Space>
      )}

      {channel === "effective_area" && (
        <Space direction="vertical" style={{ width: "100%" }} size={10}>
          {!hasPolygons && (
            <Alert
              type="warning"
              showIcon
              message="未检测到面状多边形要素"
              description="「有效区域」矢量对象要求为面类型（Polygon 或 MultiPolygon），请确认是否满足。"
            />
          )}
          <div>
            <Text style={{ fontSize: 12, fontWeight: 500 }}>选择目标地块</Text>
            <Select
              value={selectedTractId || undefined}
              onChange={setSelectedTractId}
              style={{ width: "100%", marginTop: 4 }}
              placeholder="请选择要入库的目标地块"
              options={tractList.map((t) => ({ label: t.name, value: t.id }))}
            />
          </div>
          <Alert
            type="info"
            showIcon
            message="注意：入库后，该地块原有的「有效区域边界」将被替换。"
          />
        </Space>
      )}

      {channel === "tree_obs" && (
        <Space direction="vertical" style={{ width: "100%" }} size={10}>
          <Alert
            type="info"
            showIcon
            message="更推荐在【台账】页面使用「导入外源检测框」进行导入。"
          />
          <div
            style={{
              padding: "10px 12px",
              borderRadius: 8,
              background: "rgba(255, 255, 255, 0.04)",
              border: "1px solid rgba(255, 255, 255, 0.08)",
            }}
          >
            <Text style={{ fontSize: 12, fontWeight: 600, display: "block", marginBottom: 6 }}>
              「树种名」标准化中英对照表：
            </Text>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
              {Object.entries(SPECIES_CODE_TO_CN).map(([code, cn]) => (
                <Tag key={code} color="blue" style={{ fontSize: 11, margin: 0 }}>
                  {cn} ({code})
                </Tag>
              ))}
            </div>
            <Text type="secondary" style={{ fontSize: 11, display: "block", marginTop: 8 }}>
              矢量对象的属性字段中，树种名称支持：中文全称（如“秋茄”）、英文代码（如“QQ”/“qq”）。
            </Text>
          </div>
        </Space>
      )}

      {channel === "invasion_patches" && (
        <Space direction="vertical" style={{ width: "100%" }} size={10}>
          {!hasPolygons && (
            <Alert
              type="warning"
              showIcon
              message="未检测到面状多边形要素"
              description="入侵种斑块要求为多边形几何（Polygon / MultiPolygon）。"
            />
          )}
          <div style={{ display: "grid", gridTemplateColumns: "70px 1fr", alignItems: "center", gap: 10 }}>
            <Text style={{ fontSize: 12, fontWeight: 500 }}>关联影像*</Text>
            <Select
              allowClear
              showSearch
              optionFilterProp="label"
              value={selectedTiffKey || undefined}
              placeholder="选择已入库 TIFF 影像（自动绑定地块与时相）"
              onChange={(val) => {
                setSelectedTiffKey(val || null);
                const found = tiffList.find((r) => `${r.phase_id}|${r.tiff_id}` === val);
                if (found) {
                  setInvasionTractId(found.tract_id || "");
                  setInvasionPhaseId(found.phase_id || "");
                }
              }}
              style={{ width: "100%" }}
              options={tiffList.map((r) => ({
                value: `${r.phase_id}|${r.tiff_id}`,
                label: `${r.tract_id} · ${r.phase_id} · ${r.image_name || r.tiff_id}`,
              }))}
            />
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "70px 1fr 50px 140px", alignItems: "center", gap: 10 }}>
            <Text style={{ fontSize: 12, fontWeight: 500 }}>地块名称</Text>
            <Input
              value={invasionTractId}
              onChange={(e) => setInvasionTractId(e.target.value)}
              placeholder="例如: 淇澳岛"
            />
            <Text style={{ fontSize: 12, fontWeight: 500 }}>时相</Text>
            <Input
              value={invasionPhaseId}
              onChange={(e) => setInvasionPhaseId(e.target.value)}
              placeholder="例如: 202604"
            />
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "70px 1fr", alignItems: "center", gap: 10 }}>
            <Text style={{ fontSize: 12, fontWeight: 500 }}>目标物种*</Text>
            <Select
              value={invasionSpecies}
              onChange={setInvasionSpecies}
              style={{ width: "100%" }}
              options={[
                { value: "spartina_alterniflora", label: "互花米草" },
              ]}
            />
          </div>
        </Space>
      )}
    </Modal>
  );
}
