@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

REM 启动本地服务并用浏览器打开 web/
title Viya 批量创作

where python >nul 2>nul
if %errorlevel%==0 (
    python -u -m api
    if errorlevel 1 goto :fail
    exit /b 0
)

where py >nul 2>nul
if %errorlevel%==0 (
    py -3 -u -m api
    if errorlevel 1 goto :fail
    exit /b 0
)

echo.
echo [错误] 未找到 Python，请先安装 Python 3.10+ 并勾选 "Add to PATH"
echo.
pause
exit /b 1

:fail
echo.
echo [错误] 启动失败。请确认已安装依赖:
echo   pip install -r api\requirements.txt
echo.
pause
exit /b 1
