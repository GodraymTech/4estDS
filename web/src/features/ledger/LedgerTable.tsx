import { useEffect, useMemo, useRef, useState } from "react";
import type { CSSProperties } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import {
    Alert,
    AutoComplete,
    Button,
    Checkbox,
    Empty,
    Form,
    Input,
    Modal,
    Popconfirm,
    Progress,
    Segmented,
    Select,
    Space,
    Table,
    Tag,
    Tooltip,
    Tree,
    Typography,
    message,
} from "antd";
import type { DataNode } from "antd/es/tree";
import type { TableProps } from "antd";
import {
    ApartmentOutlined,
    CloseOutlined,
    DatabaseOutlined,
    DeleteOutlined,
    DownOutlined,
    EditOutlined,
    EyeOutlined,
    FileAddOutlined,
    FileSearchOutlined,
    FileTextOutlined,
    FolderOpenOutlined,
    InfoCircleOutlined,
    ReloadOutlined,
    SyncOutlined,
    UnorderedListOutlined,
} from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { endpoints, queryKeys, type ArtifactNode, type AssetRow, type AssetTaskStateResult, type AssetTiffCreate } from "../../shared/api";
import { env } from "../../shared/config/env";
import { formatAreaLedgerValue } from "../../entities/effective-area";
import { ServerFileBrowserModal } from "../../shared/ui/ServerFileBrowserModal";
import { VectorImportCollapse } from "./ImportVectorModal";
import { ConvertFormatModal } from "./ConvertFormatModal";
import { DatabaseManagerModal } from "./DatabaseManagerModal";

const { Text, Paragraph } = Typography;

type ViewMode = "list" | "tree";
type ModalMode = "create" | "edit" | null;

function formatSeconds(secs: number | null): string {
    if (secs == null || isNaN(secs) || secs <= 0) return "";
    const m = Math.floor(secs / 60);
    const s = Math.floor(secs % 60);
    const mm = String(m).padStart(2, "0");
    const ss = String(s).padStart(2, "0");
    return `${mm}:${ss}`;
}

export function LedgerTable() {
    const navigate = useNavigate();
    const [searchParams] = useSearchParams();
    const targetRunId = searchParams.get("run_id");
    const urlQueryFilter = searchParams.get("q") || "";
    const queryClient = useQueryClient();
    const [form] = Form.useForm();
    const [q, setQ] = useState(urlQueryFilter);

    useEffect(() => {
        const nextQ = searchParams.get("q");
        if (nextQ !== null) {
            setQ(nextQ);
        }
    }, [searchParams]);
    const [mode, setMode] = useState<ViewMode>("list");
    const [modalMode, setModalMode] = useState<ModalMode>(null);
    const [editing, setEditing] = useState<AssetRow | null>(null);
    const [expanded, setExpanded] = useState<readonly string[]>([]);
    const lastInspectedPath = useRef("");
    const [sortList, setSortList] = useState<Array<{ columnKey: string; order: "ascend" | "descend" }>>([]);
    const [serverFileBrowserOpen, setServerFileBrowserOpen] = useState(false);
    const [pageSize, setPageSize] = useState(20);
    const [vectorBrowserOpen, setVectorBrowserOpen] = useState(false);

    // 本地最近使用的 TIFF 路径记忆
    const [recentPaths, setRecentPaths] = useState<string[]>(() => {
        try {
            const raw = localStorage.getItem("4estds_recent_tiff_paths");
            return raw ? JSON.parse(raw) : [];
        } catch {
            return [];
        }
    });

    const addRecentPath = (path: string) => {
        const trimmed = (path || "").trim();
        if (!trimmed) return;
        setRecentPaths((prev) => {
            const next = [trimmed, ...prev.filter((p) => p !== trimmed)].slice(0, 20);
            try {
                localStorage.setItem("4estds_recent_tiff_paths", JSON.stringify(next));
            } catch { }
            return next;
        });
    };

    const handleHeaderClick = (key: string) => (e: React.MouseEvent) => {
        e.stopPropagation();
        setSortList((prev) => {
            const found = prev.find((s) => s.columnKey === key);
            const filtered = prev.filter((s) => s.columnKey !== key);
            if (found) {
                const nextOrder = found.order === "ascend" ? "descend" : "ascend";
                return [{ columnKey: key, order: nextOrder }, ...filtered];
            }
            return [{ columnKey: key, order: "ascend" }, ...filtered];
        });
    };

    const assets = useQuery({
        queryKey: queryKeys.assets,
        queryFn: endpoints.listAssets,
        refetchInterval: (query) => {
            const hasConverting = query.state.data?.some((r) => r.is_converting);
            return hasConverting ? 1200 : false;
        },
    });

    const activeTasksQuery = useQuery({
        queryKey: ["activeAssetTasks"],
        queryFn: endpoints.listActiveAssetTasks,
        refetchInterval: (query) => {
            const hasRunning = (query.state.data || []).some(
                (t) => t.status === "running" || t.status === "pending"
            );
            return hasRunning ? 1500 : 8000;
        },
    });

    const activeTasksMap = useMemo(() => {
        const map = new Map<string, AssetTaskStateResult>();
        (activeTasksQuery.data || []).forEach((t) => {
            if (t.status === "running" || t.status === "pending") {
                map.set(`${t.phase_id}|${t.tiff_id}`, t);
                if (t.source_path) map.set(t.source_path, t);
            }
        });
        return map;
    }, [activeTasksQuery.data]);

    const cancelAssetTaskMutation = useMutation({
        mutationFn: endpoints.cancelAssetTask,
        onSuccess: (res) => {
            message.info(res.message);
            activeTasksQuery.refetch();
            queryClient.invalidateQueries({ queryKey: queryKeys.assets });
            queryClient.invalidateQueries({ queryKey: queryKeys.tiffs });
        },
        onError: (e) => message.error(e instanceof Error ? e.message : "取消任务失败"),
    });

    const [convertModalRow, setConvertModalRow] = useState<AssetRow | null>(null);
    const [moveDirBrowserOpen, setMoveDirBrowserOpen] = useState(false);
    const [dbModalOpen, setDbModalOpen] = useState(false);
    const [noteRow, setNoteRow] = useState<AssetRow | null>(null);
    const [noteText, setNoteText] = useState("");
    const [tagValues, setTagValues] = useState<string[]>([]);

    const databasesQuery = useQuery({
        queryKey: queryKeys.databases,
        queryFn: endpoints.listDatabases,
        staleTime: 30000,
    });
    const activeDbDisplayName = databasesQuery.data?.active_db
        ? databasesQuery.data.active_db.replace(/\.sqlite$/, "")
        : "4estds";
    const adminDistricts = useQuery({
        queryKey: ["admin-districts", env.overviewRegion],
        queryFn: () => endpoints.listAdminDistricts(env.overviewRegion, 3),
        staleTime: 24 * 60 * 60 * 1000,
        gcTime: 24 * 60 * 60 * 1000,
        retry: false,
    });
    const inspect = useMutation({
        mutationFn: endpoints.inspectAssetImage,
        onSuccess: (data) => {
            form.setFieldsValue({
                city: data.city,
                county: data.county,
                town: data.town,
                tract_id: data.suggested_tract_id,
                phase_id: data.suggested_phase_id,
                image_name: data.image_name,
            });
            if (data.inspect_error) {
                message.warning("路径无法读取，已保留可推断默认值");
            } else if (data.geo_error) {
                message.warning(data.geo_error);
            } else {
                message.success("已读取影像默认属性");
            }
        },
        onError: (e) => message.error(e instanceof Error ? e.message : "影像检查失败"),
    });

    const convertCog = useMutation({
        mutationFn: endpoints.convertAssetCog,
        onSuccess: (data) => {
            form.setFieldsValue({
                input_path: data.cog_display_path,
                image_name: stripTiffSuffix(data.cog_display_path),
            });
            lastInspectedPath.current = data.cog_display_path;
            inspect.mutate({ input_path: data.cog_display_path });
            message.success("COG 转换完成");
        },
        onError: (e) => message.error(e instanceof Error ? e.message : "COG 转换失败"),
    });

    const createTiff = useMutation({
        mutationFn: endpoints.createAssetTiff,
        onSuccess: (data) => {
            queryClient.setQueryData(queryKeys.assets, data);
            queryClient.invalidateQueries({ queryKey: queryKeys.assets });
            queryClient.invalidateQueries({ queryKey: queryKeys.tiffs });
            setModalMode(null);
            form.resetFields();
            inspect.reset();
            lastInspectedPath.current = "";
            message.success("TIFF 已写入资产库");
        },
        onError: (e) => message.error(e instanceof Error ? e.message : "录入失败"),
    });

    const patchTract = useMutation({
        mutationFn: ({ tractPk, values }: { tractPk: string; values: Record<string, unknown> }) =>
            endpoints.patchAssetTract(tractPk, values),
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: queryKeys.assets });
            queryClient.invalidateQueries({ queryKey: queryKeys.tiffs });
            setModalMode(null);
            setEditing(null);
            message.success("资产信息已更新");
        },
        onError: (e) => message.error(e instanceof Error ? e.message : "更新失败"),
    });

    const patchTiff = useMutation({
        mutationFn: ({ row, values }: { row: AssetRow; values: Record<string, unknown> }) =>
            endpoints.patchAssetTiff(row.phase_id as string, row.tiff_id as string, values),
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: queryKeys.assets });
            queryClient.invalidateQueries({ queryKey: queryKeys.tiffs });
            setModalMode(null);
            setEditing(null);
            message.success("影像信息已更新");
        },
        onError: (e) => message.error(e instanceof Error ? e.message : "更新失败"),
    });

    const deleteTiff = useMutation({
        mutationFn: ({ row, force }: { row: AssetRow; force: boolean }) =>
            endpoints.deleteAssetTiff(row.phase_id as string, row.tiff_id as string, force),
        onSuccess: (data) => {
            queryClient.setQueryData(queryKeys.assets, data);
            queryClient.invalidateQueries({ queryKey: queryKeys.assets });
            queryClient.invalidateQueries({ queryKey: queryKeys.tiffs });
            message.success("TIFF 已删除");
        },
        onError: (e, vars) => {
            const msg = e instanceof Error ? e.message : "删除失败";
            if (msg.includes("409") && !vars.force) {
                Modal.confirm({
                    title: "确认删除已检测 TIFF",
                    content: msg.replace(/^请求失败 \(409\):\s*/, "") + "。该操作不可恢复。",
                    okText: "确认删除",
                    okButtonProps: { danger: true },
                    cancelText: "取消",
                    onOk: () => deleteTiff.mutate({ row: vars.row, force: true }),
                });
                return;
            }
            message.error(msg);
        },
    });

    const previewTiffDelete = useMutation({
        mutationFn: (row: AssetRow) => {
            if (!row.phase_id || !row.tiff_id) throw new Error("该 TIFF 缺少资产标识");
            return endpoints.previewAssetTiffDelete(row.phase_id, row.tiff_id);
        },
        onSuccess: (preview, row) => {
            if (!preview.requires_confirmation) {
                deleteTiff.mutate({ row, force: false });
                return;
            }
            Modal.confirm({
                title: "最终确认：删除推理成果",
                content: `将移除 ${preview.observation_count.toLocaleString()} 株推理结果、观测和相关运行记录。该操作不可恢复。`,
                okText: "确认永久删除",
                okButtonProps: { danger: true },
                cancelText: "取消",
                onOk: () => deleteTiff.mutate({ row, force: true }),
            });
        },
        onError: (e) => message.error(e instanceof Error ? e.message : "无法读取删除影响范围"),
    });

    const rows = useMemo(() => {
        const kw = q.trim().toLowerCase();
        const rawData = assets.data ?? [];
        let filtered = [...rawData];
        if (kw) {
            filtered = filtered.filter((r) => {
                const tags = Array.isArray(r.tag) ? r.tag : [];
                if (kw === "入侵种") {
                    return (
                        tags.some((t) => String(t).toLowerCase().includes("入侵种"))
                        || isInvasionRow(r)
                    );
                }
                return [
                    r.city,
                    r.county,
                    r.town,
                    r.tract_id,
                    r.phase_id,
                    r.image_name,
                    r.run_id,
                    r.status,
                    r.source_path,
                    r.note,
                    ...tags,
                ]
                    .filter(Boolean)
                    .some((v) => String(v).toLowerCase().includes(kw));
            });
        }

        if (sortList.length > 0) {
            filtered.sort((a, b) => {
                for (const s of sortList) {
                    const { columnKey, order } = s;
                    let valA = a[columnKey as keyof AssetRow];
                    let valB = b[columnKey as keyof AssetRow];

                    if (columnKey === "geo_area") {
                        const areaA = typeof a.area_hm2 === "number" ? a.area_hm2 : (typeof a.geo_area === "number" ? (a.geo_area > 1000 ? a.geo_area / 10_000 : a.geo_area) : null);
                        const areaB = typeof b.area_hm2 === "number" ? b.area_hm2 : (typeof b.geo_area === "number" ? (b.geo_area > 1000 ? b.geo_area / 10_000 : b.geo_area) : null);
                        valA = a.effective_area_hm2 ?? areaA ?? 0;
                        valB = b.effective_area_hm2 ?? areaB ?? 0;
                    }

                    if (valA === valB) continue;
                    if (valA == null) return 1;
                    if (valB == null) return -1;

                    const factor = order === "ascend" ? 1 : -1;
                    if (typeof valA === "number" && typeof valB === "number") {
                        return (valA - valB) * factor;
                    }
                    return String(valA).localeCompare(String(valB), "zh-Hans-CN") * factor;
                }
                return 0;
            });
        } else {
            filtered.sort((a, b) => {
                const valA = a.detected_at || "";
                const valB = b.detected_at || "";
                if (valA === valB) return 0;
                return valB.localeCompare(valA);
            });
        }
        return filtered;
    }, [assets.data, q, sortList]);

    // 当从任务中心等页面携带 ?run_id=xxx 跳转过来时，自动定位并展开对应条目左侧的加号
    useEffect(() => {
        if (!targetRunId || !rows.length) return;
        const matched = rows.find((r) => r.run_id === targetRunId);
        if (matched) {
            const key = rowKey(matched);
            setExpanded((prev) => (prev.includes(key) ? prev : [...prev, key]));
        }
    }, [targetRunId, rows]);

    const inputPath = Form.useWatch("input_path", form);
    const cityValue = Form.useWatch("city", form);
    const countyValue = Form.useWatch("county", form);
    const adminRoot = adminDistricts.data?.districts[0];
    const cityDistricts = adminRoot?.districts ?? [];
    const activeCity = cityDistricts.find((item) => item.name === cityValue);
    const countyDistricts = activeCity?.districts ?? [];
    const activeCounty = countyDistricts.find((item) => item.name === countyValue);
    const townDistricts = activeCounty?.districts ?? [];
    const cityOptions = useMemo(
        () => adminOptions([...cityDistricts.map((item) => item.name), ...GUANGDONG_CITY_OPTIONS, ...(assets.data ?? []).map((r) => r.city), inspect.data?.city]),
        [assets.data, cityDistricts, inspect.data?.city],
    );
    const countyOptions = useMemo(
        () =>
            adminOptions([
                ...countyDistricts.map((item) => item.name),
                ...(assets.data ?? [])
                    .filter((r) => !cityValue || r.city === cityValue)
                    .map((r) => r.county),
                inspect.data?.county,
            ]),
        [assets.data, cityValue, countyDistricts, inspect.data?.county],
    );
    const townOptions = useMemo(
        () =>
            adminOptions([
                ...townDistricts.map((item) => item.name),
                ...(assets.data ?? [])
                    .filter((r) => (!cityValue || r.city === cityValue) && (!countyValue || r.county === countyValue))
                    .map((r) => r.town),
                inspect.data?.town,
            ]),
        [assets.data, cityValue, countyValue, inspect.data?.town, townDistricts],
    );

    const tractOptions = useMemo(
        () => {
            const ids = [
                ...(assets.data ?? []).map((r) => r.tract_id),
                inspect.data?.suggested_tract_id,
            ].filter((x): x is string => Boolean(x));
            return [...new Set(ids)]
                .sort((a, b) => a.localeCompare(b, "zh-Hans-CN"))
                .map((value) => ({ value, label: value }));
        },
        [assets.data, inspect.data?.suggested_tract_id],
    );





    useEffect(() => {
        if (modalMode !== "create") return;
        const value = String(inputPath || "").trim();
        if (!value || value.length < 3 || value === lastInspectedPath.current) return;
        const timer = window.setTimeout(() => {
            lastInspectedPath.current = value;
            inspect.mutate({ input_path: value });
        }, 600);
        return () => window.clearTimeout(timer);
    }, [inputPath, inspect, modalMode]);

    const columns: TableProps<AssetRow>["columns"] = [
        {
            title: "市",
            dataIndex: "city",
            key: "city",
            width: 72,
            render: empty,
            sorter: true,
            sortOrder: sortList.find((s) => s.columnKey === "city")?.order || null,
            onHeaderCell: () => ({ onClick: handleHeaderClick("city") }),
        },
        {
            title: "县",
            dataIndex: "county",
            key: "county",
            width: 86,
            render: empty,
            sorter: true,
            sortOrder: sortList.find((s) => s.columnKey === "county")?.order || null,
            onHeaderCell: () => ({ onClick: handleHeaderClick("county") }),
        },
        {
            title: "地块",
            dataIndex: "tract_id",
            key: "tract_id",
            width: 100,
            ellipsis: true,
            render: empty,
            sorter: true,
            sortOrder: sortList.find((s) => s.columnKey === "tract_id")?.order || null,
            onHeaderCell: () => ({ onClick: handleHeaderClick("tract_id") }),
        },
        {
            title: "时相",
            dataIndex: "phase_id",
            key: "phase_id",
            width: 90,
            render: (v: string, row) => {
                if (!v) return "-";
                const clickable = row.city && row.county && row.tract_id && row.phase_id && row.file_exists !== false;
                if (!clickable) return <Text type={row.file_exists === false ? "secondary" : undefined}>{v}</Text>;
                return (
                    <Button
                        type="link"
                        size="small"
                        style={{ padding: 0, height: "auto" }}
                        onClick={() => openTractMap(row)}
                    >
                        {v}
                    </Button>
                );
            },
            sorter: true,
            sortOrder: sortList.find((s) => s.columnKey === "phase_id")?.order || null,
            onHeaderCell: () => ({ onClick: handleHeaderClick("phase_id") }),
        },
        {
            title: "影像名",
            dataIndex: "image_name",
            key: "image_name",
            width: 220,
            ellipsis: true,
            render: (v: string, row) => {
                const isMissing = row.file_exists === false;
                return (
                    <Space size={4} style={{ opacity: isMissing ? 0.75 : 1 }}>
                        <span>{empty(v)}</span>
                        {isMissing && <Tag color="error" style={{ margin: 0, fontSize: 10 }}>路径不可用</Tag>}
                    </Space>
                );
            },
            sorter: true,
            sortOrder: sortList.find((s) => s.columnKey === "image_name")?.order || null,
            onHeaderCell: () => ({ onClick: handleHeaderClick("image_name") }),
        },
        {
            title: (
                <Space size={5}>
                    <span>TIFF状态</span>
                    <Tooltip
                        title={
                            <div style={{ display: "grid", gap: 4 }}>
                                <div><strong>- COG:</strong> Cloud Optimized GeoTIFF，内置金字塔 (最优)</div>
                                <div><strong>- 带ovr:</strong> 带有外置金字塔 (次优)</div>
                                <div><strong>- Tiled:</strong> 已分块普通 TIFF (建议转换)</div>
                                <div><strong>- 普通:</strong> 未优化普通 TIFF (建议转换)</div>
                                <div><strong>- 不可用:</strong> 损坏或非 TIFF 格式的影像</div>
                            </div>
                        }
                    >
                        <InfoCircleOutlined style={{ color: "var(--color-text-muted)", cursor: "help" }} />
                    </Tooltip>
                </Space>
            ),
            dataIndex: "tiff_type",
            key: "tiff_type",
            width: 105,
            render: (_: unknown, row) => tiffStatusCell(row),
            sorter: true,
            sortOrder: sortList.find((s) => s.columnKey === "tiff_type")?.order || null,
            onHeaderCell: () => ({ onClick: handleHeaderClick("tiff_type") }),
        },
        {
            title: "已检测",
            dataIndex: "status",
            key: "status",
            width: 90,
            render: (_: unknown, row) => inferenceStatusCell(row),
            sorter: true,
            sortOrder: sortList.find((s) => s.columnKey === "status")?.order || null,
            onHeaderCell: () => ({ onClick: handleHeaderClick("status") }),
        },
        {
            title: "运行ID",
            dataIndex: "run_id",
            key: "run_id",
            width: 95,
            render: (v?: string | null) => (v ? <Text code>{v}</Text> : <Text type="secondary">-</Text>),
        },
        {
            title: "运行次数",
            dataIndex: "run_count",
            key: "run_count",
            width: 75,
            render: (value: number | undefined, row) => {
                const count = value ?? 0;
                if (!count || !row.phase_id || !row.tiff_id || row.file_exists === false) {
                    return count ? count.toLocaleString() : <Text type="secondary">-</Text>;
                }
                return (
                    <Button
                        type="link"
                        size="small"
                        style={{ padding: 0, height: "auto" }}
                        onClick={() => openRunHistory(row)}
                    >
                        {count.toLocaleString()}
                    </Button>
                );
            },
        },
        {
            title: "大小(GB)",
            dataIndex: "file_size_gb",
            key: "file_size_gb",
            width: 85,
            render: (v: number | undefined) => (v ? `${v} GB` : "-"),
        },
        {
            title: (
                <Space size={4} style={{ whiteSpace: "nowrap" }}>
                    <span>面积(hm²)</span>
                    <Tooltip
                        title={
                            <div>
                                <div>括号外: tiff影像中的正射面积</div>
                                <div>括号内: 用户自定义的有效区域面积</div>
                            </div>
                        }
                    >
                        <InfoCircleOutlined style={{ color: "var(--color-text-muted)", cursor: "help" }} />
                    </Tooltip>
                </Space>
            ),
            dataIndex: "area_hm2",
            key: "area_hm2",
            width: 100,
            render: (v: number | undefined, row) => formatAreaLedgerValue(v, row.effective_area_hm2),
            sorter: true,
            sortOrder: sortList.find((s) => s.columnKey === "area_hm2")?.order || null,
            onHeaderCell: () => ({ onClick: handleHeaderClick("area_hm2") }),
        },
        {
            title: "株数 / 斑块",
            dataIndex: "observation_count",
            key: "observation_count",
            width: 120,
            render: (value: number | undefined, row: AssetRow) => {
                const count = value ?? 0;
                const patchCount = row.invasion_patch_count ?? 0;
                const areaHm2 = Number(row.invasion_area_hm2 ?? 0);
                const hasTrees = count > 0;
                const hasPatches = patchCount > 0;
                if (!hasTrees && !hasPatches) return "";
                if (row.file_exists === false) {
                    const parts: string[] = [];
                    if (hasTrees) parts.push(`${count.toLocaleString()} 株`);
                    if (hasPatches) parts.push(`${patchCount.toLocaleString()} 斑块`);
                    return parts.join(" / ");
                }
                return (
                    <Space size={6} wrap>
                        {hasTrees ? (
                            <Button
                                type="link"
                                size="small"
                                style={{ padding: 0, height: "auto", fontWeight: 500 }}
                                onClick={() => openObservations(row)}
                            >
                                {hasPatches ? `${count.toLocaleString()} 株` : count.toLocaleString()}
                            </Button>
                        ) : null}
                        {hasPatches ? (
                            <Tooltip title={`入侵面积 ${areaHm2.toFixed(4)} hm²，点击打开入侵监测`}>
                                <Button
                                    type="link"
                                    size="small"
                                    style={{ padding: 0, height: "auto", fontWeight: 500, color: "#eb2f96" }}
                                    onClick={() => openInvasionMap(row)}
                                >
                                    {patchCount.toLocaleString()} 斑块
                                </Button>
                            </Tooltip>
                        ) : null}
                    </Space>
                );
            },
            sorter: true,
            sortOrder: sortList.find((s) => s.columnKey === "observation_count")?.order || null,
            onHeaderCell: () => ({ onClick: handleHeaderClick("observation_count") }),
        },
        {
            title: "检测时间",
            dataIndex: "detected_at",
            key: "detected_at",
            width: 145,
            render: formatTime,
            sorter: true,
            sortOrder: sortList.find((s) => s.columnKey === "detected_at")?.order || null,
            onHeaderCell: () => ({ onClick: handleHeaderClick("detected_at") }),
        },
        {
            title: "操作",
            key: "actions",
            width: 140,
            render: (_: unknown, row) => {
                const hasNoteOrTag = Boolean((row.note && row.note.trim()) || (row.tag && row.tag.length > 0));
                const noteTooltip = hasNoteOrTag ? (
                    <div style={{ display: "grid", gap: 4, maxWidth: 260 }}>
                        {row.tag && row.tag.length > 0 ? (
                            <div>
                                <strong>标签：</strong>
                                {row.tag.join("、")}
                            </div>
                        ) : null}
                        {row.note && row.note.trim() ? (
                            <div style={{ whiteSpace: "pre-wrap" }}>
                                <strong>备注：</strong>
                                {row.note}
                            </div>
                        ) : null}
                    </div>
                ) : "备注与标签";

                return (
                    <Space size={4}>
                        <Tooltip title={row.file_exists === false ? "原始文件不存在" : (isInvasionRow(row) ? "入侵监测" : "查看地图")}>
                            <Button
                                type="link"
                                size="small"
                                icon={<EyeOutlined />}
                                disabled={!row.tract_id || row.file_exists === false}
                                onClick={() => openMap(row)}
                            />
                        </Tooltip>
                        <Tooltip title="编辑">
                            <Button type="link" size="small" icon={<EditOutlined />} onClick={() => openEdit(row)} />
                        </Tooltip>
                        {row.tiff_id && row.phase_id ? (
                            <Tooltip title={noteTooltip}>
                                <Button
                                    type="link"
                                    size="small"
                                    icon={<FileTextOutlined style={{ color: hasNoteOrTag ? "#faad14" : undefined }} />}
                                    onClick={() => {
                                        setNoteRow(row);
                                        setNoteText(row.note || "");
                                        setTagValues(Array.isArray(row.tag) ? row.tag : []);
                                    }}
                                />
                            </Tooltip>
                        ) : null}
                        {row.tiff_id && row.phase_id ? (
                            <Popconfirm
                                title="删除 TIFF 记录"
                                description={row.status === "已检测" ? "该 TIFF 已推理，确认从数据库中删除?" : "确认从数据库中删除该 TIFF 记录?"}
                                okText="删除"
                                cancelText="取消"
                                onConfirm={() => previewTiffDelete.mutate(row)}
                            >
                                <Tooltip title="删除">
                                    <Button danger type="link" size="small" icon={<DeleteOutlined />} />
                                </Tooltip>
                            </Popconfirm>
                        ) : null}
                    </Space>
                );
            },
        },
    ];

    function openInvasionMap(row: AssetRow) {
        const sp = new URLSearchParams();
        if (row.tract_id) sp.set("tract_id", row.tract_id);
        if (row.phase_id) sp.set("phase_id", row.phase_id);
        if (row.tiff_id) sp.set("tiff_id", row.tiff_id);
        const qs = sp.toString();
        navigate(qs ? `/invasion?${qs}` : "/invasion");
    }

    function openMap(row: AssetRow) {
        if (isInvasionRow(row)) {
            openInvasionMap(row);
            return;
        }
        if (!row.city || !row.county || !row.tract_id || !row.phase_id) return;
        const base = [
            "/map",
            encodeURIComponent(row.city),
            encodeURIComponent(row.county),
            encodeURIComponent(row.tract_id),
            encodeURIComponent(row.phase_id),
        ].join("/");
        if (row.phase_id && row.image_name) {
            navigate(`${base}/${encodeURIComponent(row.image_name)}`);
            return;
        }
        navigate(base);
    }

    function openTractMap(row: AssetRow) {
        if (isInvasionRow(row)) {
            openInvasionMap(row);
            return;
        }
        if (!row.city || !row.county || !row.tract_id || !row.phase_id) return;
        navigate([
            "/map",
            encodeURIComponent(row.city),
            encodeURIComponent(row.county),
            encodeURIComponent(row.tract_id),
            encodeURIComponent(row.phase_id),
        ].join("/"));
    }

    function openRunHistory(row: AssetRow) {
        if (!row.phase_id || !row.tiff_id) return;
        const query = new URLSearchParams({ phase_id: row.phase_id, tiff_id: row.tiff_id });
        navigate(`/tasks?${query.toString()}`);
    }

    function openObservations(row: AssetRow) {
        const sp = new URLSearchParams();
        if (row.tiff_id) sp.set("tiff_id", row.tiff_id);
        const runId = row.run_id || row.active_run_id;
        if (runId) sp.set("run_id", runId);
        if (row.phase_id) sp.set("phase_id", row.phase_id);
        if (row.tract_id) sp.set("tract_id", row.tract_id);
        if (row.tract_phase_pk) sp.set("tract_phase_pk", row.tract_phase_pk);
        const qs = sp.toString();
        navigate(qs ? `/db/treeobservations?${qs}` : "/db/treeobservations");
    }

    function openEffectiveArea(row: AssetRow) {
        if (!row.tract_pk || !row.city || !row.county || !row.tract_id || !row.phase_id) return;
        setModalMode(null);
        setEditing(null);
        const path = [
            "/map",
            encodeURIComponent(row.city),
            encodeURIComponent(row.county),
            encodeURIComponent(row.tract_id),
            encodeURIComponent(row.phase_id),
        ].join("/");
        navigate(`${path}?effective-area=${encodeURIComponent(row.tract_pk)}`);
    }

    function openCreate() {
        setEditing(null);
        setModalMode("create");
        inspect.reset();
        convertCog.reset();
        lastInspectedPath.current = "";
        form.resetFields();
    }

    const editingMoveTask = useMemo(() => {
        if (!editing) return null;
        return (
            (editing.phase_id && editing.tiff_id ? activeTasksMap.get(`${editing.phase_id}|${editing.tiff_id}`) : null) ||
            (editing.source_path ? activeTasksMap.get(editing.source_path) : null)
        );
    }, [editing, activeTasksMap]);

    function handleMoveDirSelected(dirPath: string) {
        setMoveDirBrowserOpen(false);
        if (!editing || !editing.phase_id || !editing.tiff_id || !editing.source_path) return;
        Modal.confirm({
            title: "确认迁移影像位置",
            content: (
                <div>
                    <Paragraph>将当前文件移动至目标目录：</Paragraph>
                    <Text code style={{ wordBreak: "break-all" }}>{dirPath}</Text>
                    <Paragraph type="secondary" style={{ marginTop: 8, fontSize: 12 }}>
                        系统将在后台流式迁移影像文件（若存在伴生 .ovr 金字塔也将一并移动），原路径将保留在历史版本中，主路径自动切换。
                    </Paragraph>
                </div>
            ),
            okText: "开始移动 (后台执行)",
            cancelText: "取消",
            onOk: async () => {
                try {
                    await endpoints.createAssetTask({
                        task_type: "move_file",
                        phase_id: editing.phase_id!,
                        tiff_id: editing.tiff_id!,
                        source_path: editing.source_path!,
                        target_dir: dirPath,
                    });
                    message.success("文件移动任务已在后台启动");
                    activeTasksQuery.refetch();
                } catch (e) {
                    message.error(e instanceof Error ? e.message : "提交移动任务失败");
                }
            },
        });
    }

    function openEdit(row: AssetRow) {
        setEditing(row);
        setModalMode("edit");
        form.setFieldsValue({
            city: row.city,
            county: row.county,
            town: row.town,
            tract_id: row.tract_id,
            phase_id: row.phase_id,
            image_name: row.image_name,
            new_path: row.source_path,
            apply_to_tract: false,
        });
    }

    async function submitModal() {
        const values = await form.validateFields();
        if (modalMode === "create") {
            createTiff.mutate(values);
            return;
        }
        if (!editing) return;
        const formValues: Record<string, unknown> = { ...values };
        const applyToTract = Boolean(formValues.apply_to_tract);
        delete formValues.apply_to_tract;

        if (applyToTract) {
            // 勾选：允许同步地块内所有影像（修改地块本身属性，同地块全部影像一并更新）
            if (editing.tract_pk) {
                patchTract.mutate({ tractPk: editing.tract_pk, values: formValues });
            }
            if (editing.tiff_id && editing.phase_id) {
                const tiffValues = Object.fromEntries(
                    Object.entries(formValues).filter(([key]) => !TRACT_FIELD_KEYS.includes(key))
                );
                patchTiff.mutate({ row: editing, values: tiffValues });
            }
        } else {
            // 默认不勾选：仅修改当前影像（若修改了省市县/地块名/时相，则由后端单独迁移当前影像，不连带同地块其他影像）
            if (editing.tiff_id && editing.phase_id) {
                patchTiff.mutate({ row: editing, values: formValues });
            }
        }
    }

    function tiffStatusCell(row: AssetRow) {
        const type = row.tiff_type || "invalid";

        // 优先检查当前行是否存在正在执行的后台维护任务 (转码/OVR/移动)
        const rowTask = (row.phase_id && row.tiff_id ? activeTasksMap.get(`${row.phase_id}|${row.tiff_id}`) : null)
            || (row.source_path ? activeTasksMap.get(row.source_path) : null);

        if (rowTask && (rowTask.status === "running" || rowTask.status === "pending")) {
            const isCancelling = cancelAssetTaskMutation.isPending && cancelAssetTaskMutation.variables === rowTask.task_id;
            const remainingText = formatSeconds(rowTask.eta_seconds ?? null);
            const taskLabel = rowTask.task_type === "build_ovr" ? "OVR" : (rowTask.task_type === "move_file" ? "迁移" : "COG");
            const progressDisplay = remainingText ? `${rowTask.progress}% (${remainingText})` : `${rowTask.progress}%`;
            const tooltipTitle = rowTask.detail ? `${rowTask.detail} (${progressDisplay})` : `${taskLabel}: ${progressDisplay}`;

            return (
                <div style={TIFF_STATUS_CELL}>
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 2, width: "100%" }}>
                        <Tooltip title={tooltipTitle}>
                            <Tag
                                color="processing"
                                icon={<SyncOutlined spin />}
                                style={{ margin: 0, paddingInline: 4, fontSize: 11, lineHeight: "18px" }}
                            >
                                {`${rowTask.progress}%`}
                            </Tag>
                        </Tooltip>
                        <Popconfirm
                            title="确认中止后台任务？"
                            onConfirm={() => cancelAssetTaskMutation.mutate(rowTask.task_id)}
                            okText="中止"
                            cancelText="继续"
                        >
                            <Button
                                danger
                                type="text"
                                size="small"
                                style={{ padding: 0, width: 16, height: 16, minWidth: 16, lineHeight: "16px" }}
                                icon={<CloseOutlined style={{ fontSize: 10 }} />}
                                loading={isCancelling}
                            />
                        </Popconfirm>
                    </div>
                    <Progress
                        percent={rowTask.progress && rowTask.progress > 0 ? rowTask.progress : 15}
                        showInfo={false}
                        status="active"
                        size="small"
                        style={ROW_PROGRESS}
                    />
                </div>
            );
        }

        if (type === "COG") {
            return <Tag color="success">{tiffTypeLabel(type)}</Tag>;
        }

        if (type === "ext_ovr") {
            return (
                <Tooltip title="可转COG">
                    <Button
                        type="link"
                        size="small"
                        style={{ padding: 0, height: "auto" }}
                        disabled={!row.source_path}
                        onClick={() => {
                            setConvertModalRow(row);
                        }}
                    >
                        <Tag color="success" style={{ cursor: row.source_path ? "pointer" : "default", marginInlineEnd: 0 }}>
                            {tiffTypeLabel(type)}
                        </Tag>
                    </Button>
                </Tooltip>
            );
        }

        if (type === "normal" || type === "tiled") {
            return (
                <div style={TIFF_STATUS_CELL}>
                    <Space size={4}>
                        <Tag color="warning">{tiffTypeLabel(type)}</Tag>
                        <Button
                            size="small"
                            type="link"
                            disabled={!row.source_path}
                            onClick={() => {
                                setConvertModalRow(row);
                            }}
                        >
                            转码
                        </Button>
                    </Space>
                </div>
            );
        }
        return <Tag color="error">{tiffTypeLabel(type)}</Tag>;
    }

    function inferenceStatusCell(row: AssetRow) {
        const types = Array.isArray(row.inferred_types) ? row.inferred_types : [];
        if (types.length > 0) {
            const hasSpecies = types.includes("tree_species");
            const hasTreeOnly = !hasSpecies && types.includes("tree_only");
            const hasInvasion = types.includes("invasion");
            return (
                <Space size={4} wrap>
                    {hasTreeOnly ? (
                        <Tooltip title="单木快检">
                            <Button
                                type="link"
                                size="small"
                                disabled={!row.source_path}
                                onClick={() => navigate(taskInferPath(row, "fast"))}
                                style={{ padding: 0, height: "auto" }}
                            >
                                <Tag color="success" style={{ cursor: row.source_path ? "pointer" : "default", margin: 0 }}>
                                    单木
                                </Tag>
                            </Button>
                        </Tooltip>
                    ) : null}
                    {hasSpecies ? (
                        <Tooltip title="树种精检">
                            <Button
                                type="link"
                                size="small"
                                disabled={!row.source_path}
                                onClick={() => navigate(taskInferPath(row, "fine"))}
                                style={{ padding: 0, height: "auto" }}
                            >
                                <Tag color="cyan" style={{ cursor: row.source_path ? "pointer" : "default", margin: 0 }}>
                                    树种
                                </Tag>
                            </Button>
                        </Tooltip>
                    ) : null}
                    {hasInvasion ? (
                        <Tooltip title="入侵检测">
                            <Button
                                type="link"
                                size="small"
                                disabled={!row.source_path}
                                onClick={() => navigate(taskInferPath(row, "invasion"))}
                                style={{ padding: 0, height: "auto" }}
                            >
                                <Tag color="magenta" style={{ cursor: row.source_path ? "pointer" : "default", margin: 0 }}>
                                    入侵
                                </Tag>
                            </Button>
                        </Tooltip>
                    ) : null}
                </Space>
            );
        }

        if (!row.status || row.status === "") {
            return <Text type="secondary">-</Text>;
        }
        if (row.status === "未检测") {
            return (
                <Button type="link" size="small" disabled={!row.source_path} onClick={() => navigate(taskInferPath(row))}>
                    未检测
                </Button>
            );
        }
        if (row.status === "已检测") {
            return (
                <Tooltip title="点击跳转推理">
                    <Button
                        type="link"
                        size="small"
                        disabled={!row.source_path}
                        onClick={() => navigate(taskInferPath(row))}
                        style={{ padding: 0, height: "auto" }}
                    >
                        <Tag color="success" style={{ cursor: row.source_path ? "pointer" : "default", margin: 0 }}>
                            单木
                        </Tag>
                    </Button>
                </Tooltip>
            );
        }
        return statusTag(row.status);
    }

    // 组合智能路径提示候选项（最近使用 + 现有台账已导入路径）
    const pathOptions = useMemo(() => {
        const existing = Array.from(new Set((assets.data?.map((a) => a.source_path).filter(Boolean) as string[]) || []));
        const groups: Array<{ label: string; options: Array<{ value: string; label: string }> }> = [];

        if (recentPaths.length) {
            groups.push({
                label: "🕒 最近输入与选择历史",
                options: recentPaths.map((p) => ({ value: p, label: p })),
            });
        }

        const otherExisting = existing.filter((p) => !recentPaths.includes(p));
        if (otherExisting.length) {
            groups.push({
                label: "📁 已入库 TIFF 路径",
                options: otherExisting.map((p) => ({ value: p, label: p })),
            });
        }

        return groups;
    }, [assets.data, recentPaths]);

    return (
        <Space direction="vertical" size={16} style={FULL}>
            {/* 顶部搜索与操作栏 */}
            <style>{`
        .ant-table-thead th .ant-table-column-sorter {
          order: -1;
          margin-right: 6px;
          margin-left: 0 !important;
        }
      `}</style>
            <div style={TOOL_ROW}>
                <Input.Search
                    placeholder="搜索市 / 县 / 地块 / 时相 / 影像 / 标签 / 备注"
                    allowClear
                    value={q}
                    onChange={(e) => setQ(e.target.value)}
                    style={SEARCH}
                />
                <Space wrap size={8}>
                    <Tooltip title="数据库管理">
                        <Button
                            icon={<DatabaseOutlined style={{ color: "#1677ff" }} />}
                            onClick={() => setDbModalOpen(true)}
                            style={{ fontWeight: 500 }}
                        >
                            DB: {activeDbDisplayName}
                        </Button>
                    </Tooltip>
                    <Segmented
                        value={mode}
                        onChange={(v) => setMode(v as ViewMode)}
                        options={[
                            {
                                value: "list",
                                label: (
                                    <Tooltip title="列表模式">
                                        <span style={{ display: "inline-block", verticalAlign: "middle" }}>
                                            <UnorderedListOutlined />
                                        </span>
                                    </Tooltip>
                                ),
                            },
                            {
                                value: "tree",
                                label: (
                                    <Tooltip title="树状模式">
                                        <span style={{ display: "inline-block", verticalAlign: "middle" }}>
                                            <ApartmentOutlined />
                                        </span>
                                    </Tooltip>
                                ),
                            },
                        ]}
                    />
                    <Button icon={<FileAddOutlined />} type="primary" onClick={openCreate}>
                        导入TIFF
                    </Button>
                    <Tooltip title="刷新">
                        <Button
                            icon={<ReloadOutlined />}
                            onClick={() => {
                                setSortList([]);
                                queryClient.invalidateQueries({ queryKey: queryKeys.assets });
                                queryClient.invalidateQueries({ queryKey: queryKeys.tiffs });
                            }}
                        >
                        </Button>
                    </Tooltip>
                </Space>
            </div>

            {mode === "list" ? (
                <>
                    <style>{`
                        .row-file-missing {
                            opacity: 0.55;
                            background-color: rgba(255, 77, 79, 0.04) !important;
                        }
                        .ant-table-wrapper .ant-table-tbody > tr.ant-table-row {
                            transition: background-color 0.18s ease, box-shadow 0.18s ease;
                        }
                        .ant-table-wrapper .ant-table-tbody > tr.ant-table-row:hover > td {
                            background-color: #f3f8fe !important;
                            box-shadow: inset 0 1px 0 rgba(22, 119, 255, 0.22), inset 0 -1px 0 rgba(22, 119, 255, 0.22), 0 3px 8px rgba(0, 0, 0, 0.06) !important;
                            position: relative;
                            z-index: 2;
                        }
                        .ant-table-wrapper .ant-table-tbody > tr.ant-table-row:hover > td:first-child {
                            box-shadow: inset 1px 1px 0 rgba(22, 119, 255, 0.22), inset 0 -1px 0 rgba(22, 119, 255, 0.22), -2px 3px 8px rgba(0, 0, 0, 0.06) !important;
                        }
                        .ant-table-wrapper .ant-table-tbody > tr.ant-table-row:hover > td:last-child {
                            box-shadow: inset -1px 1px 0 rgba(22, 119, 255, 0.22), inset 0 -1px 0 rgba(22, 119, 255, 0.22), 2px 3px 8px rgba(0, 0, 0, 0.06) !important;
                        }
                        :root[data-theme="dark"] .ant-table-wrapper .ant-table-tbody > tr.ant-table-row:hover > td,
                        [data-theme="dark"] .ant-table-wrapper .ant-table-tbody > tr.ant-table-row:hover > td {
                            background-color: rgba(54, 183, 167, 0.12) !important;
                            box-shadow: inset 0 1px 0 rgba(54, 183, 167, 0.35), inset 0 -1px 0 rgba(54, 183, 167, 0.35), 0 3px 12px rgba(0, 0, 0, 0.5) !important;
                            position: relative;
                            z-index: 2;
                        }
                        :root[data-theme="dark"] .ant-table-wrapper .ant-table-tbody > tr.ant-table-row:hover > td:first-child,
                        [data-theme="dark"] .ant-table-wrapper .ant-table-tbody > tr.ant-table-row:hover > td:first-child {
                            box-shadow: inset 1px 1px 0 rgba(54, 183, 167, 0.35), inset 0 -1px 0 rgba(54, 183, 167, 0.35), -2px 3px 12px rgba(0, 0, 0, 0.5) !important;
                        }
                        :root[data-theme="dark"] .ant-table-wrapper .ant-table-tbody > tr.ant-table-row:hover > td:last-child,
                        [data-theme="dark"] .ant-table-wrapper .ant-table-tbody > tr.ant-table-row:hover > td:last-child {
                            box-shadow: inset -1px 1px 0 rgba(54, 183, 167, 0.35), inset 0 -1px 0 rgba(54, 183, 167, 0.35), 2px 3px 12px rgba(0, 0, 0, 0.5) !important;
                        }
                    `}</style>
                    <Table<AssetRow>
                        rowKey={rowKey}
                        size="small"
                        loading={assets.isLoading}
                        columns={columns}
                        dataSource={rows}
                        rowClassName={(record) => record.file_exists === false ? "row-file-missing" : ""}
                        pagination={{
                            pageSize,
                            pageSizeOptions: [20, 50, 100],
                            showSizeChanger: true,
                            showQuickJumper: true,
                            onShowSizeChange: (_current, size) => setPageSize(size),
                            showTotal: (total) => `共 ${total} 条`,
                        }}
                        showSorterTooltip={false}
                        expandable={{
                            expandedRowKeys: expanded,
                            onExpandedRowsChange: (keys) => setExpanded(keys.map(String)),
                            rowExpandable: (row) => Boolean(row.run_id),
                            expandedRowRender: (row) => (row.run_id ? <RunArtifacts runId={row.run_id} /> : null),
                        }}
                    />
                </>
            ) : (
                <div style={TREE_PANEL}>
                    {rows.length ? <Tree showLine defaultExpandAll treeData={buildAssetTree(rows, openMap, openTractMap, openEdit, openObservations)} /> : <Empty description="暂无资产" />}
                </div>
            )}

            <Modal
                open={Boolean(modalMode)}
                title={modalMode === "create" ? "导入TIFF" : "编辑资产"}
                onCancel={() => {
                    const currentPath = inspect.data?.suggested_cog_path || lastInspectedPath.current;
                    if (convertCog.isPending && currentPath) {
                        endpoints.cancelAssetCog(currentPath).catch(() => { });
                    }
                    setModalMode(null);
                    inspect.reset();
                    convertCog.reset();
                    createTiff.reset();
                    lastInspectedPath.current = "";
                }}
                onOk={submitModal}
                confirmLoading={createTiff.isPending || patchTract.isPending || patchTiff.isPending}
                okButtonProps={{ disabled: convertCog.isPending }}
                width={600}
                destroyOnHidden
            >
                <Form form={form} layout="vertical">
                    {modalMode === "edit" && editing?.tract_pk ? (
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
                            <Text type="secondary">手动修改资产元信息。</Text>
                            <Button type="link" onClick={() => openEffectiveArea(editing)}>编辑地块有效区域</Button>
                        </div>
                    ) : null}
                    {modalMode === "create" ? (
                        <>
                            <div style={{ display: "flex", gap: 8, alignItems: "flex-start" }}>
                                <Form.Item
                                    name="input_path"
                                    label="TIFF 路径"
                                    rules={[{ required: true, message: "请输入 TIFF 路径" }]}
                                    style={{ flex: 1 }}
                                >
                                    <AutoComplete
                                        options={pathOptions}
                                        placeholder=""
                                        disabled={inspect.isPending}
                                        filterOption={(inputValue, option) => {
                                            const v = (option as { value?: string })?.value;
                                            return v ? v.toLowerCase().includes(inputValue.toLowerCase()) : true;
                                        }}
                                        onSelect={(val: string) => {
                                            form.setFieldsValue({ input_path: val });
                                            addRecentPath(val);
                                            lastInspectedPath.current = val;
                                            inspect.mutate({ input_path: val });
                                        }}
                                    >
                                        <Input placeholder="" />
                                    </AutoComplete>
                                </Form.Item>
                                <div style={{ marginTop: 29 }}>
                                    <Space size={8}>
                                        <Button
                                            icon={<FolderOpenOutlined />}
                                            disabled={inspect.isPending}
                                            onClick={() => setServerFileBrowserOpen(true)}
                                        >
                                            选择
                                        </Button>
                                        <Button
                                            type="primary"
                                            loading={inspect.isPending}
                                            onClick={() => {
                                                const val = form.getFieldValue("input_path");
                                                const trimmed = (val || "").trim();
                                                if (!trimmed) return;
                                                addRecentPath(trimmed);
                                                lastInspectedPath.current = trimmed;
                                                inspect.mutate({ input_path: trimmed });
                                            }}
                                        >
                                            读取属性
                                        </Button>
                                    </Space>
                                </div>
                            </div>
                            {inspect.data ? (
                                <div style={INSPECT_PANEL}>
                                    <div><Text type="secondary">读取状态：</Text>{inspect.data.inspect_error ? <Text type="danger">{inspect.data.inspect_error}</Text> : <Text type="success">可读取</Text>}</div>
                                    <div><Text type="secondary">TIFF 类型：</Text><Text strong>{inspect.data.tiff_type_label || "-"}</Text></div>
                                    {inspect.data.tiff_type && inspect.data.tiff_type !== "COG" && inspect.data.tiff_type !== "ext_ovr" && inspect.data.tiff_type !== "invalid" ? (
                                        <Alert
                                            type="warning"
                                            showIcon
                                            style={{ marginTop: 6, fontSize: 12, padding: "6px 10px" }}
                                            message={
                                                <div style={{ display: "grid", gap: 2 }}>
                                                    <div>导入后，强烈建议转 "OVR" 或 "COG"</div>
                                                    <div>1️⃣ ”*.tif.ovr“ 文件是 tif 文件的外置金字塔, 加速地图渲染。耗时 1～3 分钟。</div>
                                                    <div>2️⃣ "*_cog.tif" 文件是 tif 文件的内置金字塔, 更高效。耗时 3～20 分钟。</div>
                                                    <div>⚠️    拥有COG后，可删除“*.tif”和“*.tif.ovr”等文件，以节省空间。</div>
                                                </div>
                                            }
                                        />
                                    ) : null}
                                </div>
                            ) : null}
                        </>
                    ) : null}
                    {modalMode === "edit" && editing ? (
                        <Form.Item name="apply_to_tract" valuePropName="checked" style={{ marginBottom: 12 }}>
                            <Checkbox>允许同步地块内所有影像</Checkbox>
                        </Form.Item>
                    ) : null}
                    <div style={FORM_GRID}>
                        <Form.Item name="city" label="市">
                            <Select showSearch allowClear placeholder="自动" options={cityOptions} optionFilterProp="label" />
                        </Form.Item>
                        <Form.Item name="county" label="县 / 区">
                            <Select showSearch allowClear placeholder="自动" options={countyOptions} optionFilterProp="label" />
                        </Form.Item>
                        <Form.Item name="town" label="乡镇">
                            <Select showSearch allowClear placeholder="自动" options={townOptions} optionFilterProp="label" />
                        </Form.Item>
                        <Form.Item name="tract_id" label="地块名">
                            <AutoComplete
                                placeholder="自动（可自定义）"
                                options={tractOptions}
                                filterOption={(inputValue, option) =>
                                    String(option?.value ?? "").toUpperCase().indexOf(inputValue.toUpperCase()) !== -1
                                }
                            >
                                <Input suffix={<DownOutlined style={{ color: "var(--color-text-muted)", opacity: 0.6 }} />} />
                            </AutoComplete>
                        </Form.Item>
                        <Form.Item name="phase_id" label="时相">
                            <Input placeholder="自动 (格式:20260101)" />
                        </Form.Item>
                        <Form.Item name="image_name" label="影像名">
                            <Input placeholder="默认当前文件名" />
                        </Form.Item>
                        {modalMode === "edit" ? (
                            <div style={{ gridColumn: "1 / -1", marginBottom: 12 }}>
                                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
                                    <span style={{ fontSize: 14, color: "var(--color-text)" }}>图像路径</span>
                                    <Button
                                        size="small"
                                        icon={<FolderOpenOutlined />}
                                        style={{
                                            fontSize: 12,
                                            height: 22,
                                            display: "inline-flex",
                                            alignItems: "center",
                                        }}
                                        onClick={() => setMoveDirBrowserOpen(true)}
                                        disabled={Boolean(editingMoveTask && editingMoveTask.status === "running")}
                                    >
                                        移动
                                    </Button>
                                </div>
                                <Form.Item name="new_path" noStyle>
                                    <Input
                                        placeholder="输入新路径（追加至版本历史），或点击右上角执行物理移动"
                                        style={{ width: "100%" }}
                                    />
                                </Form.Item>
                                {editingMoveTask && editingMoveTask.task_type === "move_file" && editingMoveTask.status === "running" && (
                                    <div
                                        style={{
                                            marginTop: 6,
                                            padding: "6px 10px",
                                            background: "var(--color-fill-quaternary, rgba(0,0,0,0.02))",
                                            borderRadius: 6,
                                            border: "1px solid var(--color-border-secondary, rgba(0,0,0,0.06))",
                                        }}
                                    >
                                        <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11 }}>
                                            <Space size={4}>
                                                <SyncOutlined spin style={{ color: "var(--color-primary, #1677ff)" }} />
                                                <span style={{ color: "var(--color-text-secondary)" }}>{editingMoveTask.detail || "正在跨目录/跨盘迁移..."}</span>
                                            </Space>
                                            <span style={{ fontWeight: 500 }}>{editingMoveTask.progress}%</span>
                                        </div>
                                        <Progress
                                            percent={editingMoveTask.progress}
                                            size={["100%", 3]}
                                            showInfo={false}
                                            status="active"
                                            style={{ margin: "4px 0 0 0" }}
                                        />
                                    </div>
                                )}
                            </div>
                        ) : null}
                    </div>
                    {modalMode === "edit" && editing ? (
                        <VectorImportCollapse
                            row={editing}
                            onSuccess={() => {
                                assets.refetch();
                                queryClient.invalidateQueries({ queryKey: queryKeys.assets });
                                queryClient.invalidateQueries({ queryKey: queryKeys.tiffs });
                            }}
                        />
                    ) : (
                        <div style={{ display: "flex", gap: 8, alignItems: "flex-start", marginTop: 8 }}>
                            <Form.Item
                                name="vector_path"
                                label="(可选) 导入外源检测框"
                                style={{ flex: 1, marginBottom: 8 }}
                            >
                                <Input placeholder=".shp / .zip / .geojson / .gpkg" />
                            </Form.Item>
                            <div style={{ marginTop: 29 }}>
                                <Button
                                    icon={<FolderOpenOutlined />}
                                    onClick={() => setVectorBrowserOpen(true)}
                                >
                                    选择
                                </Button>
                            </div>
                        </div>
                    )}
                </Form>
            </Modal>
            <ServerFileBrowserModal
                open={serverFileBrowserOpen}
                onClose={() => setServerFileBrowserOpen(false)}
                onSelect={(path) => {
                    form.setFieldsValue({ input_path: path });
                    addRecentPath(path);
                    lastInspectedPath.current = path;
                    inspect.mutate({ input_path: path });
                }}
                selectType="file"
                title="选择服务端.tif图像"
                defaultPath={form.getFieldValue("input_path")}
                allowedExtensions={[".tif", ".tiff", ".img", ".png", ".jpg", ".jpeg", ".dem", ".dsm"]}
            />
            <ServerFileBrowserModal
                open={vectorBrowserOpen}
                onClose={() => setVectorBrowserOpen(false)}
                onSelect={(path) => {
                    form.setFieldsValue({ vector_path: path });
                    setVectorBrowserOpen(false);
                }}
                selectType="file"
                title="选择场外矢量文件 (.shp, .zip, .geojson, .gpkg, .kmz)"
                defaultPath={form.getFieldValue("vector_path") || form.getFieldValue("input_path")}
                allowedExtensions={[".zip", ".shp", ".geojson", ".json", ".gpkg", ".kml", ".kmz", ".fgb"]}
            />
            {/* 转码格式与存储选择弹窗 */}
            <ConvertFormatModal
                open={Boolean(convertModalRow)}
                row={convertModalRow}
                onClose={() => setConvertModalRow(null)}
                onStarted={() => {
                    activeTasksQuery.refetch();
                }}
            />
            {/* 编辑资产移动目录选择 */}
            <ServerFileBrowserModal
                open={moveDirBrowserOpen}
                onClose={() => setMoveDirBrowserOpen(false)}
                onSelect={handleMoveDirSelected}
                selectType="dir"
                title="迁移到文件夹..."
                defaultPath={editing?.source_path ? editing.source_path.substring(0, editing.source_path.lastIndexOf("/")) : undefined}
            />
            {/* 数据库管理弹窗 */}
            <DatabaseManagerModal
                open={dbModalOpen}
                onClose={() => setDbModalOpen(false)}
                onSwitched={() => {
                    databasesQuery.refetch();
                }}
            />
            {/* 备注与标签编辑弹窗 */}
            <Modal
                open={Boolean(noteRow)}
                title={noteRow ? `备注与标签 — ${noteRow.image_name || noteRow.tiff_id}` : "备注与标签"}
                onCancel={() => setNoteRow(null)}
                confirmLoading={patchTiff.isPending}
                onOk={() => {
                    if (!noteRow || !noteRow.phase_id || !noteRow.tiff_id) return;
                    patchTiff.mutate(
                        {
                            row: noteRow,
                            values: {
                                note: noteText.trim(),
                                tag: tagValues.map((t) => String(t).trim()).filter(Boolean),
                            },
                        },
                        {
                            onSuccess: () => {
                                setNoteRow(null);
                            },
                        }
                    );
                }}
                width={480}
                destroyOnHidden
            >
                <div style={{ display: "grid", gap: 14, paddingTop: 6 }}>
                    <div>
                        <div style={{ fontSize: 13, fontWeight: 400, marginBottom: 6 }}>标签</div>
                        <Select
                            mode="tags"
                            style={{ width: "100%" }}
                            placeholder="创建或选择标签（如：入侵种、带DSM...）"
                            value={tagValues}
                            onChange={(vals) => setTagValues(vals)}
                            tokenSeparators={[",", "，", " "]}
                            options={[
                                { value: "入侵种", label: "入侵种" },
                                { value: "待复核", label: "待复核" },
                                { value: "带LAS", label: "带LAS" },
                                { value: "带DSM", label: "带DSM" },
                            ]}
                        />
                    </div>
                    <div>
                        <div style={{ fontSize: 13, fontWeight: 500, marginBottom: 6 }}>备注</div>
                        <Input.TextArea
                            rows={3}
                            value={noteText}
                            onChange={(e) => setNoteText(e.target.value)}
                            placeholder="任意添加该 TIFF 影像资产的备注..."
                        />
                    </div>
                </div>
            </Modal>
        </Space>
    );
}

function RunArtifacts({ runId }: { runId: string }) {
    const { data, isLoading } = useQuery({
        queryKey: ["artifacts", runId],
        queryFn: () => endpoints.getArtifacts(runId),
    });
    const [preview, setPreview] = useState<ArtifactNode | null>(null);
    const [exportMode, setExportMode] = useState(false);
    const [checkedPaths, setCheckedPaths] = useState<string[]>([]);
    const treeData = useMemo(() => toTreeData(data?.tree ?? [], setPreview), [data?.tree]);
    const allKeys = useMemo(() => flattenArtifactKeys(data?.tree ?? []), [data?.tree]);
    const [expandedKeys, setExpandedKeys] = useState<string[]>([]);
    useEffect(() => {
        if (exportMode) {
            setExpandedKeys(allKeys);
        } else {
            setExpandedKeys([]);
        }
    }, [exportMode, allKeys]);
    const exportArtifacts = useMutation({
        mutationFn: () => endpoints.exportArtifacts(runId, checkedPaths.length ? checkedPaths : ["."]),
        onSuccess: (result) => {
            window.open(endpoints.downloadArtifactUrl(result.url), "_blank");
            message.success("已生成导出包");
        },
        onError: (e) => message.error(e instanceof Error ? e.message : "导出失败"),
    });
    if (isLoading) return <div style={ARTIFACT_PANEL}>正在读取成果目录...</div>;
    if (!data?.available) return <Empty description="未找到运行成果目录" />;
    return (
        <div style={ARTIFACT_PANEL}>
            <div style={ARTIFACT_HEAD}>
                <div style={RUN_DIR_LINE}>
                    <FolderOpenOutlined />
                    <Text type="secondary" ellipsis>{data.run_dir}</Text>
                </div>
                <Space size={6}>
                    {exportMode ? (
                        <Button size="small" type="primary" loading={exportArtifacts.isPending} onClick={() => exportArtifacts.mutate()}>
                            导出所选
                        </Button>
                    ) : null}
                    <Button
                        size="small"
                        onClick={() => {
                            setExportMode((value) => !value);
                            setCheckedPaths([]);
                        }}
                    >
                        {exportMode ? "返回" : "选择导出"}
                    </Button>
                </Space>
            </div>
            <Tree
                showLine
                checkable={exportMode}
                selectable={!exportMode}
                expandedKeys={expandedKeys}
                onExpand={(keys) => setExpandedKeys(keys.map(String))}
                checkedKeys={checkedPaths}
                treeData={treeData}
                onCheck={(keys) => {
                    const next = Array.isArray(keys) ? keys : keys.checked;
                    setCheckedPaths(next.map(String));
                }}
            />
            <PreviewModal runId={runId} node={preview} onClose={() => setPreview(null)} />
        </div>
    );
}

function flattenArtifactKeys(nodes: ArtifactNode[]): string[] {
    const out: string[] = [];
    const walk = (items: ArtifactNode[]) => {
        for (const item of items) {
            out.push(item.path);
            if (item.children?.length) walk(item.children);
        }
    };
    walk(nodes);
    return out;
}

function toTreeData(nodes: ArtifactNode[], setPreview: (node: ArtifactNode) => void): DataNode[] {
    return nodes.map((n) => ({
        key: n.path,
        title: (
            <span>
                {n.description ? <Text strong>{n.name}</Text> : n.name}
                {(() => {
                    if (!n.description) return null;
                    const desc = n.description.trim();
                    const colonIndex = desc.indexOf(":") !== -1 ? desc.indexOf(":") : desc.indexOf("：");
                    if (colonIndex !== -1) {
                        const label = desc.slice(0, colonIndex).trim();
                        const tooltip = desc.slice(colonIndex + 1).trim();
                        return (
                            <>
                                {label ? <Text type="secondary" style={{ marginLeft: 4 }}>- {label}</Text> : null}
                                {tooltip ? (
                                    <Tooltip title={tooltip}>
                                        <InfoCircleOutlined style={{ color: "var(--color-text-muted)", marginLeft: 4, cursor: "help" }} />
                                    </Tooltip>
                                ) : null}
                            </>
                        );
                    }
                    return (
                        <Tooltip title={desc}>
                            <InfoCircleOutlined style={{ color: "var(--color-text-muted)", marginLeft: 4, cursor: "help" }} />
                        </Tooltip>
                    );
                })()}
                {n.type === "file" ? (
                    <Button
                        size="small"
                        type="link"
                        icon={<FileSearchOutlined />}
                        disabled={!n.previewable}
                        onClick={(e) => {
                            e.stopPropagation();
                            setPreview(n);
                        }}
                    >
                        预览
                    </Button>
                ) : null}
            </span>
        ),
        children: n.children ? toTreeData(n.children, setPreview) : undefined,
    }));
}

function PreviewModal({ runId, node, onClose }: { runId: string; node: ArtifactNode | null; onClose: () => void }) {
    const url = node ? endpoints.previewArtifactUrl(runId, node.path) : "";
    const suffix = node?.name.split(".").pop()?.toLowerCase();
    const image = suffix && ["png", "jpg", "jpeg", "webp", "gif"].includes(suffix);
    const text = suffix && ["txt", "log", "md", "csv", "json", "geojson", "xml", "prj", "cpg"].includes(suffix);
    return (
        <Modal open={Boolean(node)} title={node?.name} onCancel={onClose} footer={null} width={920}>
            {!node ? null : image ? (
                <img src={url} alt={node.name} style={PREVIEW_IMAGE} />
            ) : text || suffix === "pdf" ? (
                <iframe src={url} title={node.name} style={PREVIEW_FRAME} />
            ) : (
                <Empty description="该文件类型不支持浏览器预览" />
            )}
        </Modal>
    );
}

function buildAssetTree(
    rows: AssetRow[],
    openMap: (row: AssetRow) => void,
    openTractMap: (row: AssetRow) => void,
    openEdit: (row: AssetRow) => void,
    openObservations: (row: AssetRow) => void,
): DataNode[] {
    const root = new Map<string, Map<string, Map<string, Map<string, AssetRow[]>>>>();
    for (const row of rows) {
        const city = row.city || "未知";
        const county = row.county || "未知";
        const tract = row.tract_id || "未知";
        const phase = row.phase_id || "未知";
        const counties = root.get(city) ?? new Map();
        const tracts = counties.get(county) ?? new Map();
        const phases = tracts.get(tract) ?? new Map();
        const leaves = phases.get(phase) ?? [];
        leaves.push(row);
        phases.set(phase, leaves);
        tracts.set(tract, phases);
        counties.set(county, tracts);
        root.set(city, counties);
    }
    return [...root.entries()].map(([city, counties]) => ({
        key: "city:" + city,
        title: city,
        children: [...counties.entries()].map(([county, tracts]) => ({
            key: "county:" + city + ":" + county,
            title: county,
            children: [...tracts.entries()].map(([tract, phases]) => ({
                key: "tract:" + city + ":" + county + ":" + tract,
                title: tract,
                children: [...phases.entries()].map(([phase, leaves]) => ({
                    key: "phase:" + city + ":" + county + ":" + tract + ":" + phase,
                    title: <PhaseNodeTitle phase={phase} row={leaves[0]} openTractMap={openTractMap} />,
                    children: leaves.map((row) => ({
                        key: rowKey(row),
                        title: <TreeLeaf row={row} openMap={openMap} openEdit={openEdit} openObservations={openObservations} />,
                    })),
                })),
            })),
        })),
    }));
}

function PhaseNodeTitle({ phase, row, openTractMap }: { phase: string; row?: AssetRow; openTractMap: (row: AssetRow) => void }) {
    return (
        <Space size={8}>
            <Text>{phase}</Text>
            {row ? (
                <Tooltip title="地块视野">
                    <Button
                        size="small"
                        type="link"
                        icon={<EyeOutlined />}
                        onClick={(e) => {
                            e.stopPropagation();
                            openTractMap(row);
                        }}
                    />
                </Tooltip>
            ) : null}
        </Space>
    );
}

function TreeLeaf({
    row,
    openMap,
    openEdit,
    openObservations,
}: {
    row: AssetRow;
    openMap: (row: AssetRow) => void;
    openEdit: (row: AssetRow) => void;
    openObservations: (row: AssetRow) => void;
}) {
    return (
        <Space size={8} wrap>
            <Text>{row.image_name || row.tiff_id || "未知影像"}</Text>
            {row.status ? statusTag(row.status) : null}
            {row.run_id ? <Text code>{row.run_id}</Text> : null}
            {isInvasionRow(row) && (row.invasion_patch_count ?? 0) > 0 ? (
                <Button
                    size="small"
                    type="link"
                    style={{ padding: 0, height: "auto", color: "#eb2f96" }}
                    onClick={(e) => {
                        e.stopPropagation();
                        openMap(row);
                    }}
                >
                    {(row.invasion_patch_count ?? 0).toLocaleString() + " 斑块"}
                </Button>
            ) : row.observation_count ? (
                <Button
                    size="small"
                    type="link"
                    style={{ padding: 0, height: "auto" }}
                    onClick={(e) => {
                        e.stopPropagation();
                        openObservations(row);
                    }}
                >
                    {row.observation_count.toLocaleString() + " 株"}
                </Button>
            ) : null}
            <Tooltip title="查看地图">
                <Button size="small" type="link" icon={<EyeOutlined />} onClick={(e) => { e.stopPropagation(); openMap(row); }} />
            </Tooltip>
            <Tooltip title="编辑">
                <Button size="small" type="link" icon={<EditOutlined />} onClick={(e) => { e.stopPropagation(); openEdit(row); }} />
            </Tooltip>
        </Space>
    );
}

const TRACT_FIELD_KEYS = ["city", "county", "town", "tract_id"];

export function isInvasionRow(row: AssetRow): boolean {
    const tags = Array.isArray(row.tag) ? row.tag : [];
    const inferred = Array.isArray(row.inferred_types) ? row.inferred_types : [];
    return Boolean(
        tags.some((t) => String(t).includes("入侵种"))
        || inferred.includes("invasion")
        || (row.invasion_patch_count ?? 0) > 0
        || row.active_run_model_arch === "spartina_seg"
        || row.tract_id?.includes("入侵种")
    );
}

function empty(value?: string | null) {
    return value || "";
}

function rowKey(row: AssetRow): string {
    return [row.city, row.county, row.tract_id, row.phase_id, row.tiff_id, row.run_id].filter(Boolean).join(":");
}

function taskInferPath(row: AssetRow, explicitTaskType?: "fast" | "fine" | "invasion"): string {
    const query = new URLSearchParams();
    if (explicitTaskType) {
        query.set("task_type", explicitTaskType);
    } else if (isInvasionRow(row)) {
        query.set("task_type", "invasion");
    }
    if (row.source_path) query.set("input_path", row.source_path);
    if (row.tract_id) query.set("tract_id", row.tract_id);
    if (row.phase_id) query.set("phase_id", row.phase_id);
    if (row.tiff_id) query.set("tiff_id", row.tiff_id);
    const suffix = query.toString();
    return suffix ? `/tasks?${suffix}` : "/tasks";
}

function stripTiffSuffix(path: string): string {
    const name = path.split(/[\\/]/).pop() || path;
    return name.replace(/\.(tif|tiff)$/i, "");
}

function statusTag(value: string) {
    const color = value === "已检测" ? "success" : value === "检测失败" ? "error" : value === "检测中" ? "processing" : "default";
    return <Tag color={color}>{value || "未检测"}</Tag>;
}

function formatTime(value?: string | null) {
    return value ? new Date(value).toLocaleString() : "";
}

function tiffTypeLabel(value?: string | null) {
    if (value === "COG") return "COG";
    if (value === "ext_ovr") return "带ovr";
    if (value === "tiled") return "Tiled";
    if (value === "normal") return "普通";
    return "不可用";
}

function adminOptions(values: Array<string | null | undefined>) {
    return [...new Set(values.map((v) => String(v || "").trim()).filter(isValidAdminOption))]
        .sort((a, b) => a.localeCompare(b, "zh-Hans-CN"))
        .map((value) => ({ value, label: value }));
}

function isValidAdminOption(value: string) {
    return Boolean(value)
        && !value.startsWith("未知")
        && !value.includes("中华人民共和国")
        && value !== "中国";
}

const GUANGDONG_CITY_OPTIONS = [
    "广州市",
    "深圳市",
    "珠海市",
    "汕头市",
    "佛山市",
    "韶关市",
    "河源市",
    "梅州市",
    "惠州市",
    "汕尾市",
    "东莞市",
    "中山市",
    "江门市",
    "阳江市",
    "湛江市",
    "茂名市",
    "肇庆市",
    "清远市",
    "潮州市",
    "揭阳市",
    "云浮市",
];

const FULL: CSSProperties = { width: "100%" };
const TIFF_STATUS_CELL: CSSProperties = { width: "100%", maxWidth: "100%", boxSizing: "border-box" };
const ROW_PROGRESS: CSSProperties = { marginTop: 2, marginBottom: 0, width: "100%" };
const TOOL_ROW: CSSProperties = {
    display: "flex",
    justifyContent: "space-between",
    alignItems: "center",
    gap: 12,
    flexWrap: "wrap",
};
const SEARCH: CSSProperties = { width: "min(350px, 100%)" };
const TREE_PANEL: CSSProperties = {
    border: "1px solid var(--color-border)",
    borderRadius: 8,
    padding: 12,
    background: "var(--color-surface)",
};
const INSPECT_PANEL: CSSProperties = {
    display: "grid",
    gap: 6,
    marginTop: -6,
    marginBottom: 12,
    padding: 10,
    border: "1px solid var(--color-border)",
    borderRadius: 6,
    background: "color-mix(in srgb, var(--color-surface) 86%, var(--color-bg))",
    fontSize: 12,
};


const FORM_GRID: CSSProperties = {
    display: "grid",
    gridTemplateColumns: "repeat(3, minmax(0, 1fr))",
    gap: "0 12px",
};
const ARTIFACT_PANEL: CSSProperties = {
    padding: 12,
    background: "color-mix(in srgb, var(--color-surface) 90%, var(--color-bg))",
};
const ARTIFACT_HEAD: CSSProperties = {
    display: "flex",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 12,
    marginBottom: 8,
};
const RUN_DIR_LINE: CSSProperties = { minWidth: 0, display: "flex", gap: 8, alignItems: "center" };
const PREVIEW_IMAGE: CSSProperties = { maxWidth: "100%", maxHeight: "70vh", display: "block", margin: "0 auto" };
const PREVIEW_FRAME: CSSProperties = { width: "100%", height: "70vh", border: "1px solid var(--color-border)" };

export interface ImportTiffModalProps {
    open: boolean;
    onClose: () => void;
    defaultTags?: string[];
    onSuccess?: (rows: AssetRow[]) => void;
}

export function ImportTiffModal({ open, onClose, defaultTags, onSuccess }: ImportTiffModalProps) {
    const queryClient = useQueryClient();
    const [form] = Form.useForm<AssetTiffCreate>();
    const [serverFileBrowserOpen, setServerFileBrowserOpen] = useState(false);
    const [vectorBrowserOpen, setVectorBrowserOpen] = useState(false);
    const lastInspectedPath = useRef<string>("");

    const [recentPaths, setRecentPaths] = useState<string[]>(() => {
        try {
            const raw = localStorage.getItem("4estds_recent_tiff_paths");
            return raw ? JSON.parse(raw) : [];
        } catch {
            return [];
        }
    });

    const addRecentPath = (path: string) => {
        const trimmed = (path || "").trim();
        if (!trimmed) return;
        setRecentPaths((prev) => {
            const next = [trimmed, ...prev.filter((p) => p !== trimmed)].slice(0, 20);
            try {
                localStorage.setItem("4estds_recent_tiff_paths", JSON.stringify(next));
            } catch { }
            return next;
        });
    };

    const assets = useQuery({
        queryKey: queryKeys.assets,
        queryFn: endpoints.listAssets,
        enabled: open,
    });

    const adminDistricts = useQuery({
        queryKey: ["admin-districts", env.overviewRegion],
        queryFn: () => endpoints.listAdminDistricts(env.overviewRegion, 3),
        staleTime: 24 * 60 * 60 * 1000,
        gcTime: 24 * 60 * 60 * 1000,
        retry: false,
        enabled: open,
    });

    const inspect = useMutation({
        mutationFn: endpoints.inspectAssetImage,
        onSuccess: (data) => {
            form.setFieldsValue({
                city: data.city,
                county: data.county,
                town: data.town,
                tract_id: data.suggested_tract_id,
                phase_id: data.suggested_phase_id,
                image_name: data.image_name,
            });
            if (data.inspect_error) {
                message.warning("路径无法读取，已保留可推断默认值");
            } else if (data.geo_error) {
                message.warning(data.geo_error);
            } else {
                message.success("已读取影像属性");
            }
        },
        onError: (e) => message.error(e instanceof Error ? e.message : "影像检查失败"),
    });

    const createTiff = useMutation({
        mutationFn: endpoints.createAssetTiff,
        onSuccess: (data) => {
            queryClient.setQueryData(queryKeys.assets, data);
            queryClient.invalidateQueries({ queryKey: queryKeys.assets });
            queryClient.invalidateQueries({ queryKey: queryKeys.tiffs });
            queryClient.invalidateQueries({ queryKey: ["invasion-tracts"] });
            form.resetFields();
            inspect.reset();
            lastInspectedPath.current = "";
            message.success("TIFF 已导入");
            onSuccess?.(data);
            onClose();
        },
        onError: (e) => message.error(e instanceof Error ? e.message : "录入失败"),
    });

    const cityValue = Form.useWatch("city", form);
    const countyValue = Form.useWatch("county", form);
    const adminRoot = adminDistricts.data?.districts[0];
    const cityDistricts = adminRoot?.districts ?? [];
    const activeCity = cityDistricts.find((item) => item.name === cityValue);
    const countyDistricts = activeCity?.districts ?? [];
    const activeCounty = countyDistricts.find((item) => item.name === countyValue);
    const townDistricts = activeCounty?.districts ?? [];

    const cityOptions = useMemo(
        () => adminOptions([...cityDistricts.map((item) => item.name), ...GUANGDONG_CITY_OPTIONS, ...(assets.data ?? []).map((r) => r.city), inspect.data?.city]),
        [assets.data, cityDistricts, inspect.data?.city],
    );
    const countyOptions = useMemo(
        () =>
            adminOptions([
                ...countyDistricts.map((item) => item.name),
                ...(assets.data ?? [])
                    .filter((r) => !cityValue || r.city === cityValue)
                    .map((r) => r.county),
                inspect.data?.county,
            ]),
        [assets.data, cityValue, countyDistricts, inspect.data?.county],
    );
    const townOptions = useMemo(
        () =>
            adminOptions([
                ...townDistricts.map((item) => item.name),
                ...(assets.data ?? [])
                    .filter((r) => (!cityValue || r.city === cityValue) && (!countyValue || r.county === countyValue))
                    .map((r) => r.town),
                inspect.data?.town,
            ]),
        [assets.data, cityValue, countyValue, inspect.data?.town, townDistricts],
    );
    const tractOptions = useMemo(() => {
        const list = [...new Set((assets.data ?? []).map((r) => r.tract_id).filter(Boolean) as string[])];
        return list.map((v) => ({ value: v, label: v }));
    }, [assets.data]);

    const pathOptions = useMemo(() => {
        const existing = Array.from(new Set((assets.data?.map((a) => a.source_path).filter(Boolean) as string[]) || []));
        const groups: Array<{ label: string; options: Array<{ value: string; label: string }> }> = [];
        if (recentPaths.length) {
            groups.push({
                label: "🕒 最近输入与选择历史",
                options: recentPaths.map((p) => ({ value: p, label: p })),
            });
        }
        const otherExisting = existing.filter((p) => !recentPaths.includes(p));
        if (otherExisting.length) {
            groups.push({
                label: "📁 已入库 TIFF 路径",
                options: otherExisting.map((p) => ({ value: p, label: p })),
            });
        }
        return groups;
    }, [assets.data, recentPaths]);

    return (
        <>
            <Modal
                open={open}
                title="导入TIFF"
                onCancel={() => {
                    form.resetFields();
                    inspect.reset();
                    createTiff.reset();
                    lastInspectedPath.current = "";
                    onClose();
                }}
                onOk={async () => {
                    const values = await form.validateFields();
                    createTiff.mutate({
                        ...values,
                        tag: defaultTags && defaultTags.length > 0 ? defaultTags : values.tag,
                    });
                }}
                confirmLoading={createTiff.isPending}
                width={600}
                destroyOnHidden
            >
                <Form form={form} layout="vertical">
                    <div style={{ display: "flex", gap: 8, alignItems: "flex-start" }}>
                        <Form.Item
                            name="input_path"
                            label="TIFF 路径"
                            rules={[{ required: true, message: "请输入 TIFF 路径" }]}
                            style={{ flex: 1 }}
                        >
                            <AutoComplete
                                options={pathOptions}
                                placeholder=""
                                disabled={inspect.isPending}
                                filterOption={(inputValue, option) => {
                                    const v = (option as { value?: string })?.value;
                                    return v ? v.toLowerCase().includes(inputValue.toLowerCase()) : true;
                                }}
                                onSelect={(val: string) => {
                                    form.setFieldsValue({ input_path: val });
                                    addRecentPath(val);
                                    lastInspectedPath.current = val;
                                    inspect.mutate({ input_path: val });
                                }}
                            >
                                <Input placeholder="" />
                            </AutoComplete>
                        </Form.Item>
                        <div style={{ marginTop: 29 }}>
                            <Space size={8}>
                                <Button
                                    icon={<FolderOpenOutlined />}
                                    disabled={inspect.isPending}
                                    onClick={() => setServerFileBrowserOpen(true)}
                                >
                                    选择
                                </Button>
                                <Button
                                    type="primary"
                                    loading={inspect.isPending}
                                    onClick={() => {
                                        const val = form.getFieldValue("input_path");
                                        const trimmed = (val || "").trim();
                                        if (!trimmed) return;
                                        addRecentPath(trimmed);
                                        lastInspectedPath.current = trimmed;
                                        inspect.mutate({ input_path: trimmed });
                                    }}
                                >
                                    读取属性
                                </Button>
                            </Space>
                        </div>
                    </div>
                    {inspect.data ? (
                        <div style={INSPECT_PANEL}>
                            <div><Text type="secondary">读取状态：</Text>{inspect.data.inspect_error ? <Text type="danger">{inspect.data.inspect_error}</Text> : <Text type="success">可读取</Text>}</div>
                            <div><Text type="secondary">TIFF 类型：</Text><Text strong>{inspect.data.tiff_type_label || "-"}</Text></div>
                            {inspect.data.tiff_type && inspect.data.tiff_type !== "COG" && inspect.data.tiff_type !== "ext_ovr" && inspect.data.tiff_type !== "invalid" ? (
                                <Alert
                                    type="warning"
                                    showIcon
                                    style={{ marginTop: 6, fontSize: 12, padding: "6px 10px" }}
                                    message={
                                        <div style={{ display: "grid", gap: 2 }}>
                                            <div>导入后，强烈建议转 "OVR" 或 "COG"</div>
                                            <div>1️⃣ ”*.tif.ovr“ 文件是 tif 文件的外置金字塔, 加速地图渲染。耗时 1～3 分钟。</div>
                                            <div>2️⃣ "*_cog.tif" 文件是 tif 文件的内置金字塔, 更高效。耗时 3～20 分钟。</div>
                                            <div>⚠️ 拥有COG后，可删除“*.tif”和“*.tif.ovr”等文件，以节省空间。</div>
                                        </div>
                                    }
                                />
                            ) : null}
                        </div>
                    ) : null}
                    <div style={FORM_GRID}>
                        <Form.Item name="city" label="市">
                            <Select showSearch allowClear placeholder="自动" options={cityOptions} optionFilterProp="label" />
                        </Form.Item>
                        <Form.Item name="county" label="县 / 区">
                            <Select showSearch allowClear placeholder="自动" options={countyOptions} optionFilterProp="label" />
                        </Form.Item>
                        <Form.Item name="town" label="乡镇">
                            <Select showSearch allowClear placeholder="自动" options={townOptions} optionFilterProp="label" />
                        </Form.Item>
                        <Form.Item name="tract_id" label="地块名">
                            <AutoComplete
                                placeholder="自动（可自定义）"
                                options={tractOptions}
                                filterOption={(inputValue, option) =>
                                    String(option?.value ?? "").toUpperCase().indexOf(inputValue.toUpperCase()) !== -1
                                }
                            >
                                <Input suffix={<DownOutlined style={{ color: "var(--color-text-muted)", opacity: 0.6 }} />} />
                            </AutoComplete>
                        </Form.Item>
                        <Form.Item name="phase_id" label="时相">
                            <Input placeholder="自动 (格式:20260101)" />
                        </Form.Item>
                        <Form.Item name="image_name" label="影像名">
                            <Input placeholder="默认当前文件名" />
                        </Form.Item>
                    </div>
                    <div style={{ display: "flex", gap: 8, alignItems: "flex-start", marginTop: 8 }}>
                        <Form.Item
                            name="vector_path"
                            label="(可选) 导入外源检测框"
                            style={{ flex: 1, marginBottom: 8 }}
                        >
                            <Input placeholder=".shp / .zip / .geojson / .gpkg" />
                        </Form.Item>
                        <div style={{ marginTop: 29 }}>
                            <Button
                                icon={<FolderOpenOutlined />}
                                onClick={() => setVectorBrowserOpen(true)}
                            >
                                选择
                            </Button>
                        </div>
                    </div>
                </Form>
            </Modal>
            <ServerFileBrowserModal
                open={serverFileBrowserOpen}
                onClose={() => setServerFileBrowserOpen(false)}
                onSelect={(path) => {
                    form.setFieldsValue({ input_path: path });
                    addRecentPath(path);
                    lastInspectedPath.current = path;
                    inspect.mutate({ input_path: path });
                }}
                selectType="file"
                title="选择服务端.tif图像"
                defaultPath={form.getFieldValue("input_path")}
                allowedExtensions={[".tif", ".tiff", ".img", ".png", ".jpg", ".jpeg", ".dem", ".dsm"]}
            />
            <ServerFileBrowserModal
                open={vectorBrowserOpen}
                onClose={() => setVectorBrowserOpen(false)}
                onSelect={(path) => {
                    form.setFieldsValue({ vector_path: path });
                    setVectorBrowserOpen(false);
                }}
                selectType="file"
                title="选择场外矢量文件 (.shp, .zip, .geojson, .gpkg, .kmz)"
                defaultPath={form.getFieldValue("vector_path") || form.getFieldValue("input_path")}
                allowedExtensions={[".zip", ".shp", ".geojson", ".json", ".gpkg", ".kml", ".kmz", ".fgb"]}
            />
        </>
    );
}



