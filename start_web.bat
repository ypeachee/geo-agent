@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY=python"
where python >nul 2>nul
if errorlevel 1 (
  where py >nul 2>nul
  if errorlevel 1 (
    echo 需要先装 Python 3.10 或更新版本：https://www.python.org/downloads/
    echo 安装时勾选 "Add python.exe to PATH"，然后再双击本文件。
    pause
    exit /b 1
  )
  set "PY=py -3"
)
%PY% -c "import flask, obspy, numpy, scipy, matplotlib" >nul 2>nul
if errorlevel 1 (
  echo 首次运行，正在安装依赖（约 1-3 分钟）...
  %PY% -m pip install -r requirements.txt
  if errorlevel 1 (
    echo 依赖安装失败，请检查网络后重试。
    pause
    exit /b 1
  )
)
start "" cmd /c "timeout /t 2 >nul & start "" http://127.0.0.1:8770/"
%PY% web\server.py
pause
