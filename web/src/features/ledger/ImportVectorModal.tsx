import { useState } from "react";
import {
    Alert,
    Button,
    Card,
    Checkbox,
    Col,
    Collapse,
    Input,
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

export interface VectorImportCollapseProps {
    row: AssetRow | null;
    onSuccess?: (count: number) => void;
}

/**
 * 编辑资产弹窗底部内嵌的折叠式矢量导入模块。
 * 移除了 TIFF 冗余摘要和参数微调，保留解析预检与亮暗适配的覆盖防线。
 */
export function VectorImportCollapse({ row, onSuccess }: VectorImportCollapseProps) {
    const [sourceMode, setSourceMode] = useState<"server" | "upload">("server");
    const [serverPath, setServerPath] = useState("");
    const [selectedFile, setSelectedFile] = useState<File | null>(null);
    const [browserOpen, setBrowserOpen] = useState(false);

    const [inspecting, setInspecting] = useState(false);
    const [inspection, setInspection] = useState<VectorInspectOut | null>(null);
    const [inspectError, setInspectError] = useState<string | null>(null);

    const [importing, setImporting] = useState(false);
    const [forceOverwrite, setForceOverwrite] = useState(false);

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
            message.success(`成功解析矢量：识别到 ${res.feature_count.toLocaleString()} 个要素`);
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
            message.success(`成功解析上传矢量：识别到 ${res.feature_count.toLocaleString()} 个要素`);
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
            message.warning("请指定服务端矢量文件路径并预检");
            return;
        }
        if (sourceMode === "upload" && !selectedFile) {
            message.warning("请选择要上传的矢量文件");
            return;
        }

        setImporting(true);
        try {
            const params: VectorImportParams = {
                default_crown_diameter_m: 1.0,
                default_species: "TREE",
                default_confidence: 1.0,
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
                    `导入成功！已生成 ${res.feature_count.toLocaleString()} 株树木观测成果 (Run ID: ${res.run_id})`,
                    4,
                );
                onSuccess?.(res.feature_count);
                // 重置部分成功导入状态
                setServerPath("");
                setSelectedFile(null);
                setInspection(null);
            }
        } catch (err: any) {
            message.error(err.message || "矢量导入失败");
        } finally {
            setImporting(false);
        }
    };

    const hasDetection = row?.has_detection || (row?.observation_count ?? 0) > 0;

    const collapseContent = (
        <div style={{ display: "flex", flexDirection: "column", gap: 14, paddingTop: 6 }}>
            {/* 数据源模式选择 */}
            <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
                <Text type="secondary" style={{ fontSize: 13 }}>文件来源：</Text>
                <Radio.Group
                    size="small"
                    value={sourceMode}
                    onChange={(e) => {
                        setSourceMode(e.target.value);
                        setInspection(null);
                        setInspectError(null);
                    }}
                >
                    <Radio.Button value="server">服务器端</Radio.Button>
                    <Radio.Button value="upload">本地文件</Radio.Button>
                </Radio.Group>
            </div>

            {/* 服务端路径模式 */}
            {sourceMode === "server" ? (
                <div style={{ display: "flex", gap: 8, alignItems: "flex-start" }}>
                    <Input
                        placeholder="输入/粘贴 .shp, .zip, .geojson, .gpkg 文件路径"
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
                    style={{ padding: "12px 0" }}
                >
                    <p className="ant-upload-drag-icon" style={{ marginBottom: 4 }}>
                        <InboxOutlined style={{ fontSize: 26, color: "var(--color-primary, #1677ff)" }} />
                    </p>
                    <p className="ant-upload-text" style={{ fontSize: 13 }}>
                        {selectedFile ? `已选文件：${selectedFile.name}` : "点击此处或拖拽至此"}
                    </p>
                    <p className="ant-upload-hint" style={{ fontSize: 12, color: "var(--color-text-secondary, #8c8c8c)" }}>
                        支持 Shapefile 打包 ZIP (.zip)、GeoJSON (.geojson)、GeoPackage (.gpkg)
                    </p>
                </Upload.Dragger>
            )}

            {/* 预检中加载动画 */}
            {inspecting && (
                <div style={{ textAlign: "center", padding: 8 }}>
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

            {/* 预检结果展示卡片 (亮暗色自适应) */}
            {inspection && (
                <Card
                    size="small"
                    title={
                        <Space size={8}>
                            <CheckCircleOutlined style={{ color: "#52c41a" }} />
                            <span>要素预检通过：共 {inspection.feature_count.toLocaleString()} 株</span>
                        </Space>
                    }
                    style={{
                        borderColor: "rgba(82, 196, 26, 0.4)",
                        background: "rgba(82, 196, 26, 0.08)",
                    }}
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
                            <Text type="secondary">树种列：</Text>
                            {inspection.matched_species_col ? (
                                <Tag color="green">{inspection.matched_species_col}</Tag>
                            ) : (
                                <Tag color="default">自动/默认</Tag>
                            )}
                        </Col>
                        <Col span={8}>
                            <Text type="secondary">冠幅列：</Text>
                            {inspection.matched_crown_col ? (
                                <Tag color="green">{inspection.matched_crown_col}</Tag>
                            ) : (
                                <Tag color="default">无</Tag>
                            )}
                        </Col>
                        <Col span={8}>
                            <Text type="secondary">树高列：</Text>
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

            {/* 覆盖安全防线 (亮暗色自适应) */}
            {hasDetection && (
                <div
                    style={{
                        padding: "8px 12px",
                        background: "var(--color-warning-bg, rgba(250, 173, 20, 0.1))",
                        border: "1px solid var(--color-warning-border, rgba(250, 173, 20, 0.35))",
                        borderRadius: 6,
                    }}
                >
                    <Checkbox
                        checked={forceOverwrite}
                        onChange={(e) => setForceOverwrite(e.target.checked)}
                    >
                        <Text type="warning" strong>
                            ⚠️ 强制覆盖现有的检测框
                        </Text>
                    </Checkbox>
                    <div style={{ fontSize: 12, color: "var(--color-text-secondary, #8c8c8c)", marginTop: 4, marginLeft: 22 }}>
                        检测到该 TIFF 已存在历史检测成果，勾选后将替换该影像的所有单木框。
                    </div>
                </div>
            )}

            {/* 提交导入按钮 */}
            <div style={{ display: "flex", justifyContent: "flex-end" }}>
                <Button
                    type="primary"
                    loading={importing}
                    disabled={inspecting || (!inspection && !serverPath && !selectedFile)}
                    onClick={handleImport}
                >
                    导入
                </Button>
            </div>

            <ServerFileBrowserModal
                open={browserOpen}
                onClose={() => setBrowserOpen(false)}
                onSelect={(p) => {
                    setServerPath(p);
                    setInspection(null);
                }}
                selectType="file"
                title="选择服务端矢量文件"
                defaultPath={serverPath}
                allowedExtensions={[".zip", ".shp", ".geojson", ".json", ".gpkg", ".kml", ".kmz"]}
            />
        </div>
    );

    return (
        <Collapse
            ghost
            style={{
                marginTop: 12,
                border: "1px dashed var(--color-border, #d9d9d9)",
                borderRadius: 8,
                background: "var(--color-surface, rgba(0,0,0,0.01))",
            }}
            items={[
                {
                    key: "vector-import",
                    label: (
                        <Space size={6}>
                            <span style={{ fontWeight: 500 }}>(可选) 导入外源检测框</span>
                        </Space>
                    ),
                    children: collapseContent,
                },
            ]}
        />
    );
}

/** 兼容旧引用的空壳实现 */
export function ImportVectorModal(_props: {
    open: boolean;
    row: AssetRow | null;
    onClose: () => void;
    onSuccess: (count: number) => void;
}) {
    return null;
}
