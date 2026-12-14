#!/usr/bin/env bash
set -euo pipefail

# 红树林监测与互花米草识别系统 (mds-HI) WSL2/Linux 服务端一键启动脚本
# 用法示例：
#   ./scripts/start_server.sh
#   MHI_PORT=8765 MHI_DATA_ROOTS="/mnt/d/遥感数据,/mnt/e/外业影像" ./scripts/start_server.sh

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

export PYTHONMALLOC="malloc"
export PYTHONUNBUFFERED="1"

HOST="${MHI_SERVER_HOST:-0.0.0.0}"
PORT="${MHI_PORT:-${MHI_SERVER_PORT:-8765}}"
WORKSPACE="${MHI_WORKSPACE:-${HOME}/.mds-hi/server-workspace}"
MODEL_DIR="${MHI_MODEL_DIR:-${REPO_ROOT}/.4estDS/models}"

ARGS=(
  --host "${HOST}"
  --port "${PORT}"
  --workspace "${WORKSPACE}"
)

if [[ -d "${MODEL_DIR}" ]]; then
  ARGS+=(--model-dir "${MODEL_DIR}")
fi

# 支持逗号或分号分隔的多个共享数据目录
if [[ -n "${MHI_DATA_ROOTS:-}" ]]; then
  IFS=',;' read -ra ROOTS <<< "${MHI_DATA_ROOTS}"
  for r in "${ROOTS[@]}"; do
    trimmed="$(echo "${r}" | xargs)"
    if [[ -n "${trimmed}" ]]; then
      ARGS+=(--data-dir "${trimmed}")
    fi
  done
elif [[ -n "${1:-}" ]]; then
  for arg in "$@"; do
    ARGS+=(--data-dir "${arg}")
  done
fi

if command -v uv >/dev/null 2>&1; then
  exec uv run mhi-server "${ARGS[@]}"
elif [[ -x "${REPO_ROOT}/.venv/bin/mhi-server" ]]; then
  exec "${REPO_ROOT}/.venv/bin/mhi-server" "${ARGS[@]}"
else
  echo "[错误] 未找到 uv 或 .venv/bin/mhi-server，请先执行 uv sync 完成环境初始化。" >&2
  exit 1
fi
