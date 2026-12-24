@echo off
setlocal EnableExtensions

set "ROOT=D:\apps\叶片项目\THNL_1D_1.1.0_source_and_image_20261109"
set "PY_EVAL=D:\apps\miniforge3\envs\thnl_eval\python.exe"
set "PY_API=D:\apps\miniforge3\envs\thnl_api311\python.exe"
set "PY_WEB=D:\apps\miniforge3\python.exe"

rem ---------- 阶段2b 上线参数 ----------
rem harness 治理面默认关闭；镜像切换为 p1（提示词外置 + K4 修复）
set "THNL_IMAGE=thnl:1.5-p1"
set "THNL_RSI_ENABLED=false"

echo ============================================================
echo    THNL 1D  本地服务启动
echo    Evaluator :8080   ^|  Task API :8090   ^|  WebUI :3000
echo ============================================================
echo.

rem ---------------- 前置文件检查 ----------------
for %%F in (
  "%PY_EVAL%"
  "%PY_API%"
  "%PY_WEB%"
  "%ROOT%\Windows_Evaluator\service\app\main.py"
  "%ROOT%\Linux_Task_API\app\main.py"
  "%ROOT%\WebUI\dist\index.html"
) do (
  if not exist %%F (
    echo [ERROR] 缺少文件: %%F
    echo         请确认解压路径与 Conda 环境名称未被改动
    goto :fail
  )
)
echo [OK] 路径自检通过
echo.

rem ---------------- 端口占用检查 ----------------
set "EVAL_RUN="
set "API_RUN="
set "WEB_RUN="
netstat -ano | findstr ":8080" | findstr "LISTENING" >nul && set "EVAL_RUN=1"
netstat -ano | findstr ":8090" | findstr "LISTENING" >nul && set "API_RUN=1"
netstat -ano | findstr ":3000" | findstr "LISTENING" >nul && set "WEB_RUN=1"

rem ---------------- 启动 Evaluator ----------------
if defined EVAL_RUN (
  echo [SKIP ] 8080 端口已监听，Evaluator 服务已在运行
) else (
  echo [START] Evaluator  ^-^>  http://127.0.0.1:8080
  start "THNL Evaluator 8080" /D "%ROOT%\Windows_Evaluator\service" powershell -NoExit -NoProfile -Command "& '%PY_EVAL%' -m uvicorn app.main:app --host 0.0.0.0 --port 8080"
)

rem ---------------- 启动 Task API ----------------
if defined API_RUN (
  echo [SKIP ] 8090 端口已监听，Task API 服务已在运行
) else (
  echo [START] Task API   ^-^>  http://127.0.0.1:8090/docs
  start "THNL Task API 8090" /D "%ROOT%\Linux_Task_API" powershell -NoExit -NoProfile -Command "& '%PY_API%' -m uvicorn app.main:app --host 0.0.0.0 --port 8090"
)

rem ---------------- 启动 WebUI ----------------
if defined WEB_RUN (
  echo [SKIP ] 3000 端口已监听，WebUI 服务已在运行
) else (
  echo [START] WebUI      ^-^>  http://127.0.0.1:3000
  start "THNL WebUI 3000" /D "%ROOT%\WebUI\dist" powershell -NoExit -NoProfile -Command "& '%PY_WEB%' -m http.server 3000"
)

echo.
echo 等待服务启动（最多 20 秒）...
powershell -NoProfile -Command "for($i=0;$i -lt 40;$i++){ Start-Sleep -Milliseconds 500; try{$e=(Invoke-RestMethod 'http://127.0.0.1:8080/health' -TimeoutSec 2).status}catch{$e=''}; try{$a=(Invoke-RestMethod 'http://127.0.0.1:8090/api/v1/health' -TimeoutSec 2).status}catch{$a=''}; try{$w=(Invoke-WebRequest 'http://127.0.0.1:3000/index.html' -UseBasicParsing -TimeoutSec 2).StatusCode}catch{$w=0}; if($e -eq 'ok' -and $a -and $w -eq 200){ Write-Host '  [OK] 服务全部就绪'; exit 0 } }; Write-Host '  [WARN] 有服务未就绪，请查看对应窗口的日志'; exit 1"

echo.
echo ============================================================
echo   访问地址：
echo     WebUI      http://127.0.0.1:3000
echo     API 文档   http://127.0.0.1:8090/docs
echo     Evaluator  http://127.0.0.1:8080/health
echo.
echo   关闭服务直接关闭对应命令行窗口即可
echo ============================================================
echo.

start "" http://127.0.0.1:3000
echo 已尝试打开浏览器访问 WebUI。
pause
exit /b 0

:fail
echo.
pause
exit /b 1
??????????????????д???
echo ============================================================
echo.

start "" http://127.0.0.1:3000
echo ?????????????? WebUI??
pause
exit /b 0

:fail
echo.
pause
exit /b 1
