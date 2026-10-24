import { useState, useEffect, useMemo } from "react";
import {
    Modal,
    Segmented,
    Typography,
    Space,
    Tag,
    Button,
    Progress,
    message,
} from "antd";
import {
    ThunderboltOutlined,
    CloudServerOutlined,
    FolderOutlined,
    HddOutlined,
} from "@ant-design/icons";
import {
    endpoints,
    type AssetRow,
    type AssetTaskCreateRequest,
    type AssetTaskStateResult,
    type AssetDiskUsageResult,
} from "../../shared/api";

const { Text } = Typography;

interface ConvertFormatModalProps {
    open: boolean;
    row: AssetRow | null;
    onClose: () => void;
    onStarted: (task: AssetTaskStateResult) => void;
}

export function ConvertFormatModal({
    open,
    row,
    onClose,
    onStarted,
}: ConvertFormatModalProps) {
    const [formatType, setFormatType] = useState<"build_ovr" | "convert_cog">("build_ovr");
    const [targetMode, setTargetMode] = useState<"local" | "inplace">("local");
    const [diskUsage, setDiskUsage] = useState<AssetDiskUsageResult | null>(null);
    const [submitting, setSubmitting] = useState(false);

    useEffect(() => {
        if (!open) return;
        if (row?.tiff_type === "ext_ovr") {
            setFormatType("convert_cog");
        } else {
            setFormatType("build_ovr");
        }
    }, [open, row]);

    // 获取系统本地磁盘存储空间
    useEffect(() => {
        if (!open) return;
        let cancelled = false;
        endpoints
            .getAssetDiskUsage()
            .then((res) => {
                if (!cancelled) setDiskUsage(res);
            })
            .catch(() => {
                if (!cancelled) setDiskUsage(null);
            });
        return () => {
            cancelled = true;
        };
    }, [open]);

    // 预估新增大小
    const estimatedNewGb = useMemo(() => {
        if (!row) return 1.0;
        if (formatType === "build_ovr") {
            const originalGb = row.file_size_gb || 5.0;
            return Math.max(0.1, Number((originalGb * 0.08).toFixed(1)));
        } else {
            return Math.max(0.5, Number((row.file_size_gb || 8.0).toFixed(1)));
        }
    }, [row, formatType]);

    // 磁盘剩余空间是否充裕
    const isDiskSufficient = useMemo(() => {
        if (!diskUsage) return true;
        return diskUsage.free_gb >= estimatedNewGb * 1.5;
    }, [diskUsage, estimatedNewGb]);

    if (!row) return null;

    const handleStart = async () => {
        if (!row.phase_id || !row.tiff_id || !row.source_path) {
            message.error("资产信息缺失，无法发起任务");
            return;
        }

        setSubmitting(true);
        try {
            const req: AssetTaskCreateRequest = {
                task_type: formatType,
                phase_id: row.phase_id,
                tiff_id: row.tiff_id,
                source_path: row.source_path,
                target_mode: formatType === "convert_cog" ? targetMode : undefined,
            };

            const task = await endpoints.createAssetTask(req);
            message.success(
                formatType === "build_ovr"
                    ? "外部金字塔构建已在后台启动"
                    : "COG 转码已在后台启动"
            );
            onStarted(task);
            onClose();
        } catch (e) {
            message.error(e instanceof Error ? e.message : "提交转码任务失败");
        } finally {
            setSubmitting(false);
        }
    };

    return (
        <Modal
            open={open}
            title={
                <Space size={6}>
                    <ThunderboltOutlined style={{ color: "var(--color-primary, #1677ff)", fontSize: 15 }} />
                    <span style={{ fontSize: 15, fontWeight: 600 }}>瓦片金字塔优化</span>
                </Space>
            }
            width={460}
            onCancel={onClose}
            footer={[
                <Button key="cancel" onClick={onClose} disabled={submitting}>
                    取消
                </Button>,
                <Button
                    key="submit"
                    type="primary"
                    loading={submitting}
                    onClick={handleStart}
                >
                    开始
                </Button>,
            ]}
            destroyOnClose
            styles={{ body: { paddingTop: 8 } }}
        >
            <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
                {/* 影像紧凑元信息条 */}
                <div
                    style={{
                        padding: "8px 12px",
                        background: "var(--color-fill-quaternary, rgba(0,0,0,0.02))",
                        borderRadius: 6,
                        border: "1px solid var(--color-border-secondary, rgba(0,0,0,0.06))",
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 8,
                    }}
                >
                    <div style={{ minWidth: 0, flex: 1 }}>
                        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                            <Text strong ellipsis style={{ fontSize: 13, maxWidth: 260 }}>
                                {row.image_name || "未命名影像"}
                            </Text>
                            <Tag color="default" style={{ margin: 0, fontSize: 11, lineHeight: "18px", padding: "0 5px" }}>
                                {row.tiff_type || "TIFF"}
                            </Tag>
                        </div>
                        <div style={{ fontSize: 11, color: "var(--color-text-muted)", marginTop: 2 }}>
                            {row.pixel_width && row.pixel_height ? `${row.pixel_width} × ${row.pixel_height}` : ""}
                            {row.file_size_gb ? ` · ${row.file_size_gb} GB` : ""}
                        </div>
                    </div>
                </div>

                {/* 主方案胶囊分段器 */}
                <div>
                    <div style={{ fontSize: 12, color: "var(--color-text-secondary)", marginBottom: 6 }}>
                        优化格式
                    </div>
                    <Segmented
                        block
                        value={formatType}
                        onChange={(val) => setFormatType(val as "build_ovr" | "convert_cog")}
                        options={[
                            {
                                label: (
                                    <div style={{ padding: "4px 0" }}>
                                        <Space size={4}>
                                            <ThunderboltOutlined style={{ color: "#52c41a" }} />
                                            <span style={{ fontWeight: 500 }}>外部金字塔 OVR</span>
                                        </Space>
                                        <div style={{ fontSize: 11, color: "var(--color-text-muted)", marginTop: 1 }}>
                                            生成同名 '.tif.ovr' 文件 · 耗时短
                                        </div>
                                    </div>
                                ),
                                value: "build_ovr",
                            },
                            {
                                label: (
                                    <div style={{ padding: "4px 0" }}>
                                        <Space size={4}>
                                            <CloudServerOutlined style={{ color: "#1677ff" }} />
                                            <span style={{ fontWeight: 500 }}>云原生瓦片 COG</span>
                                        </Space>
                                        <div style={{ fontSize: 11, color: "var(--color-text-muted)", marginTop: 1 }}>
                                            生成同名 '_cog.tif' 文件 · 耗时长
                                        </div>
                                    </div>
                                ),
                                value: "convert_cog",
                            },
                        ]}
                    />
                </div>

                {/* COG 存储位置分段器与容量微条 */}
                {formatType === "convert_cog" && (
                    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                        <div>
                            <div style={{ fontSize: 12, color: "var(--color-text-secondary)", marginBottom: 6 }}>
                                存储位置
                            </div>
                            <Segmented
                                block
                                size="middle"
                                value={targetMode}
                                onChange={(val) => setTargetMode(val as "local" | "inplace")}
                                options={[
                                    {
                                        label: (
                                            <Space size={4}>
                                                <HddOutlined style={{ color: "#52c41a" }} />
                                                <span>存服务器 (~/.4estDS)</span>
                                            </Space>
                                        ),
                                        value: "local",
                                    },
                                    {
                                        label: (
                                            <Space size={4}>
                                                <FolderOutlined />
                                                <span>存原文件夹</span>
                                            </Space>
                                        ),
                                        value: "inplace",
                                    },
                                ]}
                            />
                        </div>

                        {/* 本地存储微型容量指标 */}
                        {targetMode === "local" && diskUsage && (
                            <div
                                style={{
                                    padding: "6px 10px",
                                    background: "var(--color-fill-quaternary, rgba(0,0,0,0.02))",
                                    borderRadius: 6,
                                    border: "1px solid var(--color-border-secondary, rgba(0,0,0,0.06))",
                                }}
                            >
                                <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11 }}>
                                    <span style={{ color: "var(--color-text-secondary)" }}>
                                        服务器可用: <b style={{ color: isDiskSufficient ? "#52c41a" : "#ff4d4f" }}>{diskUsage.free_gb} GB</b> / {diskUsage.total_gb} GB
                                    </span>
                                    <span style={{ color: "var(--color-text-muted)" }}>
                                        预计新增: <b>~{estimatedNewGb} GB</b>
                                    </span>
                                </div>
                                <Progress
                                    percent={diskUsage.usage_percent}
                                    size={["100%", 4]}
                                    showInfo={false}
                                    status={isDiskSufficient ? "normal" : "exception"}
                                    style={{ margin: "4px 0 2px 0" }}
                                />
                            </div>
                        )}
                    </div>
                )}
            </div>
        </Modal>
    );
}
