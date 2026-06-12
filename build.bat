@echo off
chcp 65001 >nul
echo === 懒熊 Windows 版 - 一键构建 ===

:: 检查 Python
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo 请先安装 Python：https://www.python.org/downloads/
    echo 安装时勾选 "Add Python to PATH"
    pause
    exit /b 1
)

:: 安装依赖
echo.
echo === 安装依赖 ===
pip install -r requirements.txt PyInstaller

:: 构建 exe
echo.
echo === 构建 exe ===
pyinstaller --onefile --noconsole --name 熊 --add-data "assets;assets" bear.py

:: 完成
echo.
echo === 构建完成 ===
echo exe 位置：dist\熊.exe （单文件，已内置 assets，直接运行即可）
pause
