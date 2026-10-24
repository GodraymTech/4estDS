import { useState } from "react";
import {
    Modal,
    Table,
    Button,
    Tag,
    Space,
    Typography,
    Popconfirm,
    Input,
    Form,
    Checkbox,
    Upload,
    Tabs,
    Tooltip,
    message,
} from "antd";
import {
    DatabaseOutlined,
    PlusOutlined,
    DownloadOutlined,
    EditOutlined,
    DeleteOutlined,
    UploadOutlined,
    ReloadOutlined,
    FolderOpenOutlined,
} from "@ant-design/icons";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
    endpoints,
    queryKeys,
    type DatabaseItem,
    type DatabaseListOut,
} from "../../shared/api";

const { Text } = Typography;

interface DatabaseManagerModalProps {
    open: boolean;
    onClose: () => void;
    onSwitched?: (dbName: string) => void;
}

export function DatabaseManagerModal({
    open,
    onClose,
    onSwitched,
}: DatabaseManagerModalProps) {
    const queryClient = useQueryClient();

    // 内部子弹窗状态
    const [createModalOpen, setCreateModalOpen] = useState(false);
    const [importModalOpen, setImportModalOpen] = useState(false);
    const [renameTarget, setRenameTarget] = useState<DatabaseItem | null>(null);
    const [newName, setNewName] = useState("");

    // 查询数据库列表
    const {
        data: dbData,
        isLoading,
        refetch,
    } = useQuery<DatabaseListOut>({
        queryKey: queryKeys.databases,
        queryFn: () => endpoints.listDatabases(),
        enabled: open,
    });

    const activeDb = dbData?.active_db || "";
    const databases = dbData?.databases || [];

    // 切换数据库 mutation
    const switchMutation = useMutation({
        mutationFn: (name: string) => endpoints.switchDatabase(name),
        onSuccess: (_, name) => {
            message.success(`已切换至数据库：${name}`);
            queryClient.invalidateQueries({ queryKey: queryKeys.databases });
            queryClient.invalidateQueries({ queryKey: queryKeys.assets });
            queryClient.invalidateQueries({ queryKey: queryKeys.tiffs });
            queryClient.invalidateQueries({ queryKey: queryKeys.tracts });
            queryClient.invalidateQueries({ queryKey: queryKeys.tractSummaries });
            onSwitched?.(name);
        },
        onError: (err: any) => {
            message.error(err?.message || "切换数据库失败");
        },
    });

    // 删除数据库 mutation
    const deleteMutation = useMutation({
        mutationFn: (name: string) => endpoints.deleteDatabase(name),
        onSuccess: (_, name) => {
            message.success(`数据库 ${name} 已删除`);
            queryClient.invalidateQueries({ queryKey: queryKeys.databases });
        },
        onError: (err: any) => {
            message.error(err?.message || "删除数据库失败");
        },
    });

    // 重命名 mutation
    const renameMutation = useMutation({
        mutationFn: (params: { old_name: string; new_name: string }) =>
            endpoints.renameDatabase(params),
        onSuccess: (res) => {
            message.success(`数据库已重命名为：${res.new_name}`);
            setRenameTarget(null);
            setNewName("");
            queryClient.invalidateQueries({ queryKey: queryKeys.databases });
            if (res.active_db === res.new_name) {
                queryClient.invalidateQueries({ queryKey: queryKeys.assets });
                queryClient.invalidateQueries({ queryKey: queryKeys.tiffs });
                onSwitched?.(res.new_name);
            }
        },
        onError: (err: any) => {
            message.error(err?.message || "重命名数据库失败");
        },
    });

    // 新建数据库表单
    const [createForm] = Form.useForm();
    const createMutation = useMutation({
        mutationFn: (values: { name: string; switch_now: boolean }) =>
            endpoints.createDatabase(values),
        onSuccess: (item, values) => {
            message.success(`成功创建新数据库：${item.name}`);
            setCreateModalOpen(false);
            createForm.resetFields();
            queryClient.invalidateQueries({ queryKey: queryKeys.databases });
            if (values.switch_now) {
                queryClient.invalidateQueries({ queryKey: queryKeys.assets });
                queryClient.invalidateQueries({ queryKey: queryKeys.tiffs });
                queryClient.invalidateQueries({ queryKey: queryKeys.tracts });
                onSwitched?.(item.name);
            }
        },
        onError: (err: any) => {
            message.error(err?.message || "新建数据库失败");
        },
    });

    // 导入数据库表单
    const [importForm] = Form.useForm();
    const [importTab, setImportTab] = useState<"upload" | "server">("upload");
    const [uploadFileList, setUploadFileList] = useState<any[]>([]);
    const [importing, setImporting] = useState(false);

    const handleImportServer = async (values: {
        server_path: string;
        custom_name?: string;
        switch_now?: boolean;
    }) => {
        try {
            setImporting(true);
            const res = await endpoints.importDatabaseServerPath(values);
            message.success(res.message || "导入成功");
            setImportModalOpen(false);
            importForm.resetFields();
            queryClient.invalidateQueries({ queryKey: queryKeys.databases });
            if (values.switch_now) {
                queryClient.invalidateQueries({ queryKey: queryKeys.assets });
                queryClient.invalidateQueries({ queryKey: queryKeys.tiffs });
                onSwitched?.(res.name);
            }
        } catch (err: any) {
            message.error(err?.message || "导入失败");
        } finally {
            setImporting(false);
        }
    };

    const handleImportUpload = async (values: { custom_name?: string; switch_now?: boolean }) => {
        if (!uploadFileList.length) {
            message.warning("请先选择要上传的 .sqlite 文件");
            return;
        }
        const file = uploadFileList[0].originFileObj || uploadFileList[0];
        const formData = new FormData();
        formData.append("file", file);
        if (values.custom_name) formData.append("custom_name", values.custom_name);
        if (values.switch_now) formData.append("switch_now", "true");

        try {
            setImporting(true);
            const res = await endpoints.importDatabaseUpload(formData);
            message.success(res.message || "上传导入成功");
            setImportModalOpen(false);
            importForm.resetFields();
            setUploadFileList([]);
            queryClient.invalidateQueries({ queryKey: queryKeys.databases });
            if (values.switch_now) {
                queryClient.invalidateQueries({ queryKey: queryKeys.assets });
                queryClient.invalidateQueries({ queryKey: queryKeys.tiffs });
                onSwitched?.(res.name);
            }
        } catch (err: any) {
            message.error(err?.message || "上传导入失败");
        } finally {
            setImporting(false);
        }
    };

    const columns = [
        {
            title: "数据库名称",
            dataIndex: "name",
            key: "name",
            render: (_: string, record: DatabaseItem) => {
                const isActive = record.is_active;
                return (
                    <Space size={8} style={{ whiteSpace: "nowrap" }}>
                        <Text strong style={{ fontSize: 13 }}>
                            {record.display_name}
                        </Text>
                        {isActive && (
                            <Tag color="success" style={{ margin: 0, padding: "0 6px", fontSize: 11 }}>
                                当前使用
                            </Tag>
                        )}
                    </Space>
                );
            },
        },
        {
            title: "大小",
            dataIndex: "size_formatted",
            key: "size_formatted",
            width: 85,
            align: "right" as const,
            render: (val: string) => <Text type="secondary" style={{ fontSize: 12 }}>{val}</Text>,
        },
        {
            title: "资产统计",
            key: "stats",
            width: 175,
            align: "center" as const,
            render: (_: any, record: DatabaseItem) => (
                <Space size={4} style={{ whiteSpace: "nowrap" }}>
                    <Tag color="blue" style={{ margin: 0, padding: "0 4px", fontSize: 11 }}>{record.tract_count} 地块</Tag>
                    <Tag color="cyan" style={{ margin: 0, padding: "0 4px", fontSize: 11 }}>{record.tiff_count} 影像</Tag>
                    <Tag color="purple" style={{ margin: 0, padding: "0 4px", fontSize: 11 }}>{record.run_count} 运行</Tag>
                </Space>
            ),
        },
        {
            title: "修改时间",
            dataIndex: "updated_at",
            key: "updated_at",
            width: 155,
            align: "center" as const,
            render: (val: string) => <span style={{ whiteSpace: "nowrap", fontSize: 12, opacity: 0.75 }}>{val}</span>,
        },
        {
            title: "操作",
            key: "actions",
            width: 150,
            align: "center" as const,
            render: (_: any, record: DatabaseItem) => {
                const isActive = record.is_active;
                return (
                    <Space size={4} style={{ whiteSpace: "nowrap" }}>
                        {isActive ? (
                            <Button size="small" disabled style={{ width: 50, padding: "0 4px", fontSize: 12 }}>
                                当前
                            </Button>
                        ) : (
                            <Button
                                size="small"
                                type="primary"
                                ghost
                                style={{ width: 50, padding: "0 4px", fontSize: 12 }}
                                loading={switchMutation.isPending && switchMutation.variables === record.name}
                                onClick={() => switchMutation.mutate(record.name)}
                            >
                                切换
                            </Button>
                        )}

                        <Tooltip title="下载">
                            <Button
                                size="small"
                                icon={<DownloadOutlined />}
                                onClick={() => {
                                    window.open(endpoints.downloadDatabaseUrl(record.name), "_blank");
                                }}
                            />
                        </Tooltip>

                        <Tooltip title="重命名">
                            <Button
                                size="small"
                                icon={<EditOutlined />}
                                onClick={() => {
                                    setRenameTarget(record);
                                    setNewName(record.display_name);
                                }}
                            />
                        </Tooltip>

                        <Popconfirm
                            title="确定删除？"
                            description="删除后所有地块、影像及成果将彻底移除不可恢复！"
                            okText="删除"
                            cancelText="取消"
                            okButtonProps={{ danger: true }}
                            disabled={isActive || databases.length <= 1}
                            onConfirm={() => deleteMutation.mutate(record.name)}
                        >
                            <Tooltip
                                title={
                                    isActive
                                        ? "使用中"
                                        : databases.length <= 1
                                        ? "必须至少保留一个"
                                        : "删除"
                                }
                            >
                                <Button
                                    size="small"
                                    danger
                                    icon={<DeleteOutlined />}
                                    disabled={isActive || databases.length <= 1}
                                    loading={deleteMutation.isPending && deleteMutation.variables === record.name}
                                />
                            </Tooltip>
                        </Popconfirm>
                    </Space>
                );
            },
        },
    ];

    return (
        <>
            <Modal
                title={
                    <Space align="center">
                        <DatabaseOutlined style={{ fontSize: 18, color: "#1677ff" }} />
                        <span style={{ fontSize: 16 }}>数据库管理</span>
                    </Space>
                }
                open={open}
                onCancel={onClose}
                width={800}
                footer={[
                    <Button key="close" onClick={onClose}>
                        关闭
                    </Button>,
                ]}
            >
                <div style={{ marginBottom: 16 }}>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                        <Space size={8}>
                            <Button
                                type="primary"
                                icon={<PlusOutlined />}
                                onClick={() => {
                                    createForm.resetFields();
                                    createForm.setFieldsValue({ switch_now: true });
                                    setCreateModalOpen(true);
                                }}
                            >
                                新建
                            </Button>
                            <Button
                                icon={<UploadOutlined />}
                                onClick={() => {
                                    importForm.resetFields();
                                    setUploadFileList([]);
                                    setImportModalOpen(true);
                                }}
                            >
                                导入
                            </Button>
                        </Space>

                        <Space>
                            <Text type="secondary">
                                当前：<Tag color="success">{activeDb || "加载中..."}</Tag>
                            </Text>
                            <Button
                                icon={<ReloadOutlined />}
                                onClick={() => refetch()}
                                loading={isLoading}
                            >
                            </Button>
                        </Space>
                    </div>
                </div>

                <Table
                    rowKey="name"
                    dataSource={databases}
                    columns={columns}
                    loading={isLoading}
                    pagination={false}
                    size="middle"
                    tableLayout="fixed"
                    bordered
                />
            </Modal>

            {/* 新建数据库子弹窗 */}
            <Modal
                title="新建数据库"
                width={300}
                open={createModalOpen}
                onCancel={() => setCreateModalOpen(false)}
                onOk={() => createForm.submit()}
                confirmLoading={createMutation.isPending}
                okText="创建"
                cancelText="取消"
                destroyOnClose
            >
                <Form
                    form={createForm}
                    layout="vertical"
                    onFinish={(vals) => createMutation.mutate(vals)}
                    initialValues={{ switch_now: true }}
                >
                    <Form.Item
                        name="name"
                        label="名称"
                        extra="仅支持字母、数字及下划线"
                        rules={[
                            { required: true, message: "请输入数据库名称" },
                            {
                                pattern: /^[a-zA-Z0-9_\-\u4e00-\u9fa5]+$/,
                                message: "名称仅支持中文、英文、数字、下划线及横杠",
                            },
                        ]}
                    >
                        <Input placeholder="例: 2026_contract" maxLength={40} />
                    </Form.Item>
                    <Form.Item name="switch_now" valuePropName="checked">
                        <Checkbox>创建后立即切换</Checkbox>
                    </Form.Item>
                </Form>
            </Modal>

            {/* 重命名子弹窗 */}
            <Modal
                title={`重命名数据库: ${renameTarget?.name}`}
                width={300}
                open={Boolean(renameTarget)}
                onCancel={() => setRenameTarget(null)}
                onOk={() => {
                    if (!renameTarget || !newName.trim()) return;
                    renameMutation.mutate({
                        old_name: renameTarget.name,
                        new_name: newName.trim(),
                    });
                }}
                confirmLoading={renameMutation.isPending}
                okText="修改"
                cancelText="取消"
            >
                <div style={{ marginTop: 12 }}>
                    <Text>请输入：</Text>
                    <Input
                        value={newName}
                        onChange={(e) => setNewName(e.target.value)}
                        placeholder="例如: 2026_项目库"
                        style={{ marginTop: 8 }}
                        maxLength={40}
                    />
                </div>
            </Modal>

            {/* 导入数据库子弹窗 */}
            <Modal
                title="导入已有数据库"
                width={300}
                open={importModalOpen}
                onCancel={() => setImportModalOpen(false)}
                footer={null}
                destroyOnClose
            >
                <Tabs
                    activeKey={importTab}
                    onChange={(k) => setImportTab(k as any)}
                    items={[
                        {
                            key: "upload",
                            label: "本地上传",
                            children: (
                                <Form
                                    layout="vertical"
                                    onFinish={handleImportUpload}
                                    initialValues={{ switch_now: false }}
                                >
                                    <Form.Item label="选择 .sqlite 文件" required>
                                        <Upload
                                            beforeUpload={(file) => {
                                                setUploadFileList([file]);
                                                return false;
                                            }}
                                            fileList={uploadFileList}
                                            onRemove={() => setUploadFileList([])}
                                            maxCount={1}
                                            accept=".sqlite,.db"
                                        >
                                            <Button icon={<UploadOutlined />}></Button>
                                        </Upload>
                                    </Form.Item>
                                    <Form.Item
                                        name="custom_name"
                                        label="(可选) 新命名"
                                    >
                                        <Input placeholder="" maxLength={40} />
                                    </Form.Item>
                                    <Form.Item name="switch_now" valuePropName="checked">
                                        <Checkbox>导入后立即切换</Checkbox>
                                    </Form.Item>
                                    <Form.Item style={{ textAlign: "right", marginBottom: 0 }}>
                                        <Space>
                                            <Button onClick={() => setImportModalOpen(false)}>取消</Button>
                                            <Button type="primary" htmlType="submit" loading={importing}>
                                                导入
                                            </Button>
                                        </Space>
                                    </Form.Item>
                                </Form>
                            ),
                        },
                        {
                            key: "server",
                            label: "服务器导入",
                            children: (
                                <Form
                                    form={importForm}
                                    layout="vertical"
                                    onFinish={handleImportServer}
                                    initialValues={{ switch_now: false }}
                                >
                                    <Form.Item
                                        name="server_path"
                                        label="输入完整路径"
                                        rules={[{ required: true, message: "请输入服务器上的绝对路径" }]}
                                    >
                                        <Input
                                            prefix={<FolderOpenOutlined />}
                                        />
                                    </Form.Item>
                                    <Form.Item
                                        name="custom_name"
                                        label="(可选) 新命名"
                                    >
                                        <Input placeholder="" maxLength={40} />
                                    </Form.Item>
                                    <Form.Item name="switch_now" valuePropName="checked">
                                        <Checkbox>导入后立即切换</Checkbox>
                                    </Form.Item>
                                    <Form.Item style={{ textAlign: "right", marginBottom: 0 }}>
                                        <Space>
                                            <Button onClick={() => setImportModalOpen(false)}>取消</Button>
                                            <Button type="primary" htmlType="submit" loading={importing}>
                                                导入
                                            </Button>
                                        </Space>
                                    </Form.Item>
                                </Form>
                            ),
                        },
                    ]}
                />
            </Modal>
        </>
    );
}
