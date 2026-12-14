"""mds-HI 服务端启动命令行入口 (mhi-server)."""

from __future__ import annotations

import socket
from typing import List, Optional

import typer
import uvicorn

from .. import __system_name__, __system_short__, __version__
from ..log import setup_logger
from .app import create_app
from .settings import ServerSettings

cli_app = typer.Typer(name="mhi-server", add_completion=False, help=f"{__system_name__} ({__system_short__}) 服务端")


def _local_ips() -> list[str]:
    ips: list[str] = []
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("8.8.8.8", 80))
        ips.append(sock.getsockname()[0])
        sock.close()
    except OSError:
        pass
    return ips


@cli_app.command()
def serve(
    host: str = typer.Option("0.0.0.0", "--host", "-h", help="监听地址"),
    port: int = typer.Option(8765, "--port", "-p", help="监听端口"),
    workspace: Optional[str] = typer.Option(None, "--workspace", "-w", help="服务端任务工作区目录"),
    data_dir: Optional[List[str]] = typer.Option(None, "--data-dir", "-d", help="允许浏览的数据目录（可多次指定）"),
    model_dir: Optional[str] = typer.Option(None, "--model-dir", "-m", help="模型权重目录"),
    log_level: str = typer.Option("INFO", "--log-level", help="日志等级"),
):
    setup_logger(log_level=log_level)
    settings = ServerSettings.from_env(
        host=host,
        port=port,
        workspace_dir=workspace,
        data_dirs=data_dir,
        model_dir=model_dir,
    )
    print(f"=== {__system_name__} ({__system_short__} v{__version__}) 服务端 ===")
    print(f"监听地址: http://{settings.host}:{settings.port}")
    for ip in _local_ips():
        print(f"局域网参考地址: http://{ip}:{settings.port}")
    print(f"任务工作区: {settings.workspace_dir}")
    print(f"模型目录: {settings.model_dir or '按默认配置解析'}")
    print("可浏览数据目录:")
    for root in settings.data_roots:
        print(f"  - [{root.id}] {root.label}: {root.path}")

    app = create_app(settings)
    uvicorn.run(app, host=settings.host, port=settings.port, log_level=log_level.lower())


def main() -> None:
    cli_app()


if __name__ == "__main__":
    main()
