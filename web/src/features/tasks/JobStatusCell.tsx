import { App, Button, Popconfirm, Space, Spin, Tag, Tooltip } from "antd";
import { CloseCircleOutlined } from "@ant-design/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { endpoints, queryKeys } from "../../shared/api";
import { useJob, type JobState } from "../../entities/run";

const META: Record<JobState, { color: string; text: string }> = {
  queued: { color: "default", text: "排队中" },
  running: { color: "processing", text: "推理中" },
  succeeded: { color: "success", text: "已完成" },
  failed: { color: "error", text: "失败" },
  canceled: { color: "warning", text: "已取消" },
};

// 单行作业状态: 自行轮询(useJob 在终态停止)。
export function JobStatusCell({ jobId }: { jobId: string }) {
  const { data } = useJob(jobId);
  const status: JobState = data?.status ?? "queued";
  const meta = META[status];
  const active = status === "queued" || status === "running";

  const queryClient = useQueryClient();
  const { message } = App.useApp();

  const cancelMutation = useMutation({
    mutationFn: () => endpoints.cancelJob(jobId),
    onSuccess: (res) => {
      message.success(res.message || "已取消排队");
      void queryClient.invalidateQueries({ queryKey: queryKeys.job(jobId) });
      void queryClient.invalidateQueries({ queryKey: queryKeys.jobsAll });
    },
    onError: (err) => {
      message.error(err instanceof Error ? err.message : "取消排队失败");
    },
  });

  return (
    <Space size={6} align="center">
      {active ? <Spin size="small" /> : null}
      {status === "failed" && data?.error ? (
        <Tooltip title={data.error}>
          <Tag color={meta.color}>{meta.text}</Tag>
        </Tooltip>
      ) : (
        <Tag color={meta.color}>{meta.text}</Tag>
      )}
      {status === "queued" ? (
        <Popconfirm
          title="取消排队"
          description="确定要取消该作业吗？"
          okText="确定"
          cancelText="放弃"
          okButtonProps={{ danger: true, size: "small" }}
          cancelButtonProps={{ size: "small" }}
          onConfirm={() => cancelMutation.mutate()}
        >
          <Tooltip title="取消">
            <Button
              type="text"
              size="small"
              danger
              icon={<CloseCircleOutlined />}
              loading={cancelMutation.isPending}
              style={{
                width: 22,
                height: 22,
                padding: 0,
                display: "inline-flex",
                alignItems: "center",
                justifyContent: "center",
              }}
            />
          </Tooltip>
        </Popconfirm>
      ) : null}
      {status === "succeeded" && typeof data?.duration_s === "number" ? (
        <span style={DURATION}>{data.duration_s.toFixed(1)}s</span>
      ) : null}
    </Space>
  );
}

const DURATION = {
  fontSize: 12,
  fontVariantNumeric: "tabular-nums" as const,
  color: "var(--color-text-muted, #5c6b66)",
};
