import { useState } from "react";
import {
    Alert,
    Button,
    Card,
    Checkbox,
    Col,
    Input,
    InputNumber,
    Modal,
    Radio,
    Row,
    Space,
    Spin,
    Tag,
    Typography,
    Upload,
    message,
} from "antd";
import {
    CheckCircleOutlined,
    FolderOpenOutlined,
    InboxOutlined,
    UploadOutlined,
} from "@ant-design/icons";
import {
    endpoints,
    type AssetRow,
    type VectorInspectOut,
    type VectorImportParams,
} from "../../shared/api";
import { ServerFileBrowserModal } from "../../shared/ui/ServerFileBrowserModal";
import { normalizeUserPath } from "../../shared/lib/platform";

const { Text } = Typography;

interface ImportVectorModalProps {
    open: boolean;
    row: AssetRow | null;
    onClose: () => void;
    onSuccess: (count: number) => void;
}

export function ImportVectorModal({ open, row, onClose, onSuccess }: ImportVectorModalProps) {
    const [sourceMode, setSourceMode] = useState<"server" | "upload">("server");
    const [serverPath, setServerPath] = useState("");
    const [selectedFile, setSelectedFile] = useState<File | null>(null);
    const [browserOpen, setBrowserOpen] = useState(false);

    const [inspecting, setInspecting] = useState(false);
    const [inspection, setInspection] = useState<VectorInspectOut | null>(null);
    const [inspectError, setInspectError] = useState<string | null>(null);

    const [importing, setImporting] = useState(false);
    const [defaultCrownDiameter, setDefaultCrownDiameter] = useState<number>(1.5);
    const [defaultSpecies, setDefaultSpecies] = useState<string>("TREE");
    const [defaultConfidence, setDefaultConfidence] = useState<number>(1.0);
    const [forceOverwrite, setForceOverwrite] = useState(false);

    // 重置状态
    const handleClose = () => {
        setServerPath("");
        setSelectedFile(null);
        setInspection(null);
        setInspectError(null);
        setImporting(false);
        setForceOverwrite(false);
        onClose();
    };

    // 预检服务端文件
    const handleInspectServer = async () => {
        const trimmed = serverPath.trim();
        if (!trimmed) {
            message.warning("请输入或选择服务端矢量文件路径");
            return;
        }
        const normalized = normalizeUserPath(trimmed);
        setServerPath(normalized);
        setInspecting(true);
        setInspectError(null);
        try {
            const res = await endpoints.inspectVector(normalized);
            setInspection(res);
            message.success(`成功解析矢量：识别到 ${res.feature_count} 个要素`);
        } catch (err: any) {
            const msg = err.message || "解析矢量文件失败";
            setInspectError(msg);
            setInspection(null);
            message.error(msg);
        } finally {
            setInspecting(false);
        }
    };

    // 预检本地上传文件
    const handleInspectUpload = async (file: File) => {
        setSelectedFile(file);
        setInspecting(true);
        setInspectError(null);
        try {
            const res = await endpoints.uploadAndInspectVector(file);
            setInspection(res);
            message.success(`成功解析上传矢量：识别到 ${res.feature_count} 个要素`);
        } catch (err: any) {
            const msg = err.message || "解析上传矢量失败";
            setInspectError(msg);
            setInspection(null);
            message.error(msg);
        } finally {
            setInspecting(false);
        }
    };

    // 执行导入
    const handleImport = async () => {
        if (!row || !row.phase_id || !row.tiff_id) {
            message.error("无效的 TIFF 资产");
            return;
        }

        if (sourceMode === "server" && !serverPath.trim()) {
            message.warning("请指定服务端矢量文件路径");
            return;
        }
        if (sourceMode === "upload" && !selectedFile) {
            message.warning("请选择要上传的矢量文件");
            return;
        }

        setImporting(true);
        try {
            const params: VectorImportParams = {
                default_crown_diameter_m: defaultCrownDiameter,
                default_species: defaultSpecies.trim() || "TREE",
                default_confidence: defaultConfidence,
                force: forceOverwrite,
            };

            let res;
            if (sourceMode === "server") {
                res = await endpoints.importVector(row.phase_id, row.tiff_id, {
                    ...params,
                    vector_path: serverPath.trim(),
                });
            } else if (selectedFile) {
                res = await endpoints.uploadAndImportVector(row.phase_id, row.tiff_id, selectedFile, params);
            }

            if (res) {
                message.success(
                    `导入成功！已生成 ${res.feature_count} 株树木观测成果 (Run ID: ${res.run_id})`,
                    4,
                );
                onSuccess(res.feature_count);
                handleClose();
            }
        } catch (err: any) {
            message.error(err.message || "矢量导入失败");
        } finally {
            setImporting(false);
        }
    };

    const hasDetection = row?.has_detection || (row?.observation_count ?? 0) > 0;

    return (
        <>
            <Modal
                open={open}
                title={
                    <Space size={8}>
                        <UploadOutlined style={{ color: "var(--color-primary, #1677ff)" }} />
                        <span>导入外源检测框 -- 矢量文件</span>
                    </Space>
                }
                width={680}
                onCancel={handleClose}
                footer={
                    <Space>
                        <Button onClick={handleClose} disabled={importing}>
                            取消
                        </Button>
                        <Button
                            type="primary"
                            icon={<CheckCircleOutlined />}
                            loading={importing}
                            disabled={inspecting || (!inspection && !serverPath && !selectedFile)}
                            onClick={handleImport}
                        >
                            导入数据库
                        </Button>
                    </Space>
                }
            >
                <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
                    {/* 目标 TIFF 摘要 */}
                    <Card size="small" style={{ background: "rgba(0,0,0,0.02)" }}>
                        <Row gutter={[16, 8]}>
                            <Col span={12}>
                                <Text type="secondary">目标影像：</Text>
                                <Text strong>{row?.image_name || row?.tiff_id || "未知影像"}</Text>
                            </Col>
                            <Col span={12}>
                                <Text type="secondary">行政区划/地块：</Text>
                                <Text>{[row?.city, row?.county, row?.tract_id].filter(Boolean).join(" / ")}</Text>
                            </Col>
                            <Col span={12}>
                                <Text type="secondary">时相代码：</Text>
                                <Text code>{row?.phase_id}</Text>
                            </Col>
                            <Col span={12}>
                                <Text type="secondary">现有检测框：</Text>
                                {hasDetection ? (
                                    <Tag color="orange">{row?.observation_count?.toLocaleString()} 株</Tag>
                                ) : (
                                    <Tag color="default">0</Tag>
                                )}
                            </Col>
                        </Row>
                    </Card>

                    {/* 数据源模式选择 */}
                    <div>
                        <div style={{ marginBottom: 8 }}>
                            <Text strong>文件来源：</Text>
                        </div>
                        <Radio.Group
                            value={sourceMode}
                            onChange={(e) => {
                                setSourceMode(e.target.value);
                                setInspection(null);
                                setInspectError(null);
                            }}
                        >
                            <Radio.Button value="server">服务器端</Radio.Button>
                            <Radio.Button value="upload">本地上传</Radio.Button>
                        </Radio.Group>
                    </div>

                    {/* 服务端路径模式 */}
                    {sourceMode === "server" ? (
                        <div style={{ display: "flex", gap: 8, alignItems: "flex-start" }}>
                            <Input
                                placeholder="输入服务端的 .shp, .zip, .geojson, .gpkg, .kmz 文件绝对路径 (支持 Windows 路径自动转换)"
                                value={serverPath}
                                onChange={(e) => {
                                    const val = e.target.value;
                                    if (/^[a-zA-Z]:[/\\]/.test(val.trim()) || val.trim().startsWith('"') || val.trim().startsWith("'")) {
                                        setServerPath(normalizeUserPath(val));
                                    } else {
                                        setServerPath(val);
                                    }
                                    setInspection(null);
                                }}
                                onBlur={() => {
                                    if (serverPath.trim()) {
                                        setServerPath(normalizeUserPath(serverPath));
                                    }
                                }}
                                onPressEnter={handleInspectServer}
                                style={{ flex: 1 }}
                            />
                            <Button icon={<FolderOpenOutlined />} onClick={() => setBrowserOpen(true)}>
                                浏览
                            </Button>
                            <Button type="primary" loading={inspecting} onClick={handleInspectServer}>
                                解析预检
                            </Button>
                        </div>
                    ) : (
                        /* 本地上传模式 */
                        <Upload.Dragger
                            accept=".zip,.shp,.geojson,.json,.gpkg,.kml,.kmz"
                            showUploadList={false}
                            beforeUpload={(file) => {
                                handleInspectUpload(file);
                                return false;
                            }}
                            style={{ padding: "16px 0" }}
                        >
                            <p className="ant-upload-drag-icon" style={{ marginBottom: 8 }}>
                                <InboxOutlined style={{ fontSize: 32, color: "#1677ff" }} />
                            </p>
                            <p className="ant-upload-text" style={{ fontSize: 14 }}>
                                {selectedFile ? `已选择：${selectedFile.name}` : "点击或拖拽矢量文件到此区域"}
                            </p>
                            <p className="ant-upload-hint" style={{ fontSize: 12, color: "#8c8c8c" }}>
                                支持 Shapefile 打包 ZIP (.zip)、GeoJSON (.geojson)、GeoPackage (.gpkg)、KML/KMZ
                            </p>
                        </Upload.Dragger>
                    )}

                    {/* 预检中加载动画 */}
                    {inspecting && (
                        <div style={{ textAlign: "center", padding: 12 }}>
                            <Spin tip="正在解析矢量要素几何与属性字段..." />
                        </div>
                    )}

                    {/* 预检错误提示 */}
                    {inspectError && (
                        <Alert
                            type="error"
                            showIcon
                            message="矢量解析失败"
                            description={inspectError}
                        />
                    )}

                    {/* 预检结果展示卡片 */}
                    {inspection && (
                        <Card
                            size="small"
                            title={
                                <Space size={8}>
                                    <CheckCircleOutlined style={{ color: "#52c41a" }} />
                                    <span>要素预检通过：共 {inspection.feature_count.toLocaleString()} 株</span>
                                </Space>
                            }
                            style={{ borderColor: "#b7eb8f", background: "#f6ffed" }}
                        >
                            <Row gutter={[16, 6]}>
                                <Col span={12}>
                                    <Text type="secondary">文件名：</Text>
                                    <Text strong>{inspection.filename}</Text>
                                </Col>
                                <Col span={12}>
                                    <Text type="secondary">几何类型：</Text>
                                    <Text>{inspection.geometry_types.join(", ") || "-"}</Text>
                                </Col>
                                <Col span={12}>
                                    <Text type="secondary">源坐标系：</Text>
                                    <Text>{inspection.source_crs || "未指定 (将默认对齐目标 TIFF)"}</Text>
                                </Col>
                                <Col span={12}>
                                    <Text type="secondary">包含字段：</Text>
                                    <Text ellipsis={{ tooltip: inspection.columns.join(", ") }}>
                                        {inspection.columns.length ? inspection.columns.join(", ") : "无"}
                                    </Text>
                                </Col>
                                <Col span={8}>
                                    <Text type="secondary">树种列识别：</Text>
                                    {inspection.matched_species_col ? (
                                        <Tag color="green">{inspection.matched_species_col}</Tag>
                                    ) : (
                                        <Tag color="default">默认 {defaultSpecies}</Tag>
                                    )}
                                </Col>
                                <Col span={8}>
                                    <Text type="secondary">冠幅列识别：</Text>
                                    {inspection.matched_crown_col ? (
                                        <Tag color="green">{inspection.matched_crown_col}</Tag>
                                    ) : (
                                        <Tag color="default">默认 {defaultCrownDiameter}m</Tag>
                                    )}
                                </Col>
                                <Col span={8}>
                                    <Text type="secondary">树高列识别：</Text>
                                    {inspection.matched_height_col ? (
                                        <Tag color="green">{inspection.matched_height_col}</Tag>
                                    ) : (
                                        <Tag color="default">无</Tag>
                                    )}
                                </Col>
                            </Row>
                            {inspection.warnings.length > 0 && (
                                <div style={{ marginTop: 8 }}>
                                    {inspection.warnings.map((w, idx) => (
                                        <div key={idx} style={{ color: "#fa8c16", fontSize: 12 }}>
                                            ⚠️ {w}
                                        </div>
                                    ))}
                                </div>
                            )}
                        </Card>
                    )}

                    {/* 导入参数微调 */}
                    <Card size="small" title="导入补充参数">
                        <Row gutter={[16, 12]}>
                            <Col span={8}>
                                <div style={{ marginBottom: 4 }}>
                                    <Text type="secondary" style={{ fontSize: 12 }}>默认树种：</Text>
                                </div>
                                <Input
                                    value={defaultSpecies}
                                    onChange={(e) => setDefaultSpecies(e.target.value.toUpperCase())}
                                    placeholder="例如 TREE, GG, EUC"
                                    size="small"
                                />
                            </Col>
                            <Col span={8}>
                                <div style={{ marginBottom: 4 }}>
                                    <Text type="secondary" style={{ fontSize: 12 }}>默认点冠径 (米)：</Text>
                                </div>
                                <InputNumber
                                    min={0.1}
                                    max={50}
                                    step={0.5}
                                    value={defaultCrownDiameter}
                                    onChange={(v) => setDefaultCrownDiameter(v ?? 1.0)}
                                    size="small"
                                    style={{ width: "100%" }}
                                />
                            </Col>
                            <Col span={8}>
                                <div style={{ marginBottom: 4 }}>
                                    <Text type="secondary" style={{ fontSize: 12 }}>默认置信度：</Text>
                                </div>
                                <InputNumber
                                    min={0.1}
                                    max={1.0}
                                    step={0.1}
                                    value={defaultConfidence}
                                    onChange={(v) => setDefaultConfidence(v ?? 1.0)}
                                    size="small"
                                    style={{ width: "100%" }}
                                />
                            </Col>
                        </Row>

                        {/* 覆盖安全防线 */}
                        {hasDetection && (
                            <div style={{ marginTop: 12, padding: "8px 12px", background: "#fffbe6", border: "1px solid #ffe58f", borderRadius: 4 }}>
                                <Checkbox
                                    checked={forceOverwrite}
                                    onChange={(e) => setForceOverwrite(e.target.checked)}
                                >
                                    <Text type="warning" strong>
                                        ⚠️ 强制覆盖现有的检测框
                                    </Text>
                                </Checkbox>
                                <div style={{ fontSize: 12, color: "#8c8c8c", marginTop: 4, marginLeft: 22 }}>
                                    检测到该 TIFF 已推理生成检测框，勾选后将替换其所有历史成果。
                                </div>
                            </div>
                        )}
                    </Card>
                </div>
            </Modal>

            {/* 服务器文件浏览器 */}
            <ServerFileBrowserModal
                open={browserOpen}
                defaultPath={serverPath || "/"}
                title="选择服务端矢量文件"
                allowedExtensions={[".zip", ".shp", ".geojson", ".json", ".gpkg", ".kml", ".kmz", ".fgb"]}
                onClose={() => setBrowserOpen(false)}
                onSelect={(selected) => {
                    setServerPath(selected);
                    setBrowserOpen(false);
                    // 自动触发一次预检
                    endpoints.inspectVector(selected).then((res) => {
                        setInspection(res);
                        setInspectError(null);
                    }).catch((err) => {
                        setInspectError(err.message || "解析失败");
                    });
                }}
            />
        </>
    );
}
