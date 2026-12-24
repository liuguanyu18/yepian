# Task API 脱离式启动（Windows 本地生产）——阶段2b 上线版本
# 注意：本文件必须保存为 UTF-8 with BOM，否则 PowerShell 5 会把中文路径读成乱码。
# 背景：直接用 shell 启动的子进程会随启动会话一起结束，本地生产一律用 WMI 创建脱离进程：
#   $cmd = 'powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "<本文件>"'
#   ([wmiclass]"Win32_Process").Create($cmd, "D:\apps\叶片项目", $null)

$ErrorActionPreference = "Stop"
$env:THNL_IMAGE = "thnl:1.5-p1"          # 阶段2b 镜像（提示词外置 + K4 checkpoint 修复）
$env:THNL_RSI_ENABLED = "false"          # 治理面默认关闭；启用需另配 THNL_RSI_ADMIN_TOKEN
$root = "D:\apps\叶片项目\THNL_1D_1.1.0_source_and_image_20261109\Linux_Task_API"
$python = "D:\apps\miniforge3\envs\thnl_api311\python.exe"
$log = Join-Path $root "logs\api.p1.log"

Set-Location $root
New-Item -ItemType Directory -Force -Path (Join-Path $root "logs") | Out-Null

$occupied = Get-NetTCPConnection -LocalPort 8090 -State Listen -ErrorAction SilentlyContinue
if ($occupied) {
    "启动中止：8090 已被 PID $($occupied[0].OwningProcess) 占用" | Out-File -FilePath $log -Append -Encoding utf8
    exit 1
}

"==== $(Get-Date -Format o) 启动 Task API（thnl_api311 / thnl:1.5-p1 / RSI=false）====" | Out-File -FilePath $log -Append -Encoding utf8
& $python -m uvicorn app.main:app --host 0.0.0.0 --port 8090 --workers 1 *>> $log
"==== $(Get-Date -Format o) 进程退出，exit=$LASTEXITCODE ====" | Out-File -FilePath $log -Append -Encoding utf8
