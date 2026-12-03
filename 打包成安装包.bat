@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title USB 卡片 - 一键打包

echo ==========================================
echo    USB 卡片 - 一键打包
echo ==========================================
echo.

where python >nul 2>&1
if errorlevel 1 (
  echo [X] 找不到 python，请先装 Python 3.9+ 并勾选 Add to PATH
  pause
  exit /b 1
)

echo [1/4] 生成图标 icon.ico ...
python build_icon.py
if errorlevel 1 (
  echo [X] 图标生成失败，检查 Pillow： pip install pillow
  pause
  exit /b 1
)

echo [2/4] 检查 PyInstaller ...
python -m PyInstaller --version >nul 2>&1
if errorlevel 1 (
  echo      正在安装 pyinstaller ...
  python -m pip install --upgrade pyinstaller
)

echo [3/4] 打包主程序 dist\USB卡片.exe ...
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name "USB卡片" --icon "icon.ico" ^
  --hidden-import pystray._win32 ^
  usb_card.pyw
if errorlevel 1 goto :fail
if not exist "dist\USB卡片.exe" goto :fail

echo [4/4] 打包安装包 dist\USB卡片-安装包.exe ...
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name "USB卡片-安装包" --icon "icon.ico" ^
  --add-data "dist/USB卡片.exe;." ^
  --add-data "icon.ico;." ^
  installer_gui.py
if errorlevel 1 goto :fail
if not exist "dist\USB卡片-安装包.exe" goto :fail

echo.
echo 完成：
echo   绿色版   dist\USB卡片.exe
echo   安装包   dist\USB卡片-安装包.exe
echo.
pause
exit /b 0

:fail
echo.
echo [X] 打包失败，看上面的报错。
pause
exit /b 1
