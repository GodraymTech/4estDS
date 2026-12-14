<#
.SYNOPSIS
    红树林监测与互花米草识别系统 (mds-HI) Windows + WSL2 局域网端口转发脚本
.DESCRIPTION
    请在运行服务端 WSL2 的 Windows 主机上，以“管理员身份”打开 PowerShell 执行本脚本。
    脚本会自动探测 WSL2 虚拟网卡 IP，将宿主机端口转发至 WSL2，并放行内网防火墙入站连接。
#>

param(
    [int]$Port = 8765,
    [string]$Distro = ""
)

$ErrorActionPreference = "Stop"

$currentPrincipal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $currentPrincipal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Error "请右键点击 PowerShell，选择“以管理员身份运行”后再执行本脚本。"
    exit 1
}

Write-Host "正在探测 WSL2 内部 IP 地址..." -ForegroundColor Cyan
$wslCmd = if ($Distro) { @("-d", $Distro, "hostname", "-I") } else { @("hostname", "-I") }
$rawIp = (& wsl.exe @wslCmd).Trim()
if (-not $rawIp) {
    Write-Error "未能获取到 WSL2 IP，请先确认 WSL2 已启动。"
    exit 1
}

$wslIp = ($rawIp -split "\s+")[0].Trim()
Write-Host "检测到 WSL2 IP: $wslIp" -ForegroundColor Green

# 清理旧转发并建立新转发
& netsh interface portproxy delete v4tov4 listenport=$Port listenaddress=0.0.0.0 2>$null | Out-Null
& netsh interface portproxy add v4tov4 listenport=$Port listenaddress=0.0.0.0 connectport=$Port connectaddress=$wslIp
if ($LASTEXITCODE -ne 0) {
    Write-Error "配置 netsh portproxy 失败。"
    exit 1
}

# 放行 Windows 防火墙端口
$ruleName = "mds-HI Server Port $Port"
Remove-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue | Out-Null
New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Protocol TCP -LocalPort $Port -Action Allow -Profile Any | Out-Null

Write-Host "`n端口转发与防火墙配置成功！" -ForegroundColor Green
Write-Host "映射关系: 0.0.0.0:$Port  -->  ${wslIp}:$Port"

# 列出本机局域网 IPv4 地址供业务员在桌面端填写
$lanIps = Get-NetIPAddress -AddressFamily IPv4 |
    Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" -and $_.InterfaceAlias -notlike "*WSL*" } |
    Select-Object -ExpandProperty IPAddress

Write-Host "`n请在局域网其他业务电脑的桌面客户端“服务器地址”中填入以下任一局域网地址：" -ForegroundColor Yellow
foreach ($ip in $lanIps) {
    Write-Host "  http://${ip}:${Port}" -ForegroundColor White
}
