@echo off
chcp 65001 >nul
echo === 懒熊桌面版 - 安装依赖 ===
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo 请先安装 Python：https://www.python.org/downloads/
    echo 安装时勾选 "Add Python to PATH"
    pause
    exit /b 1
)
echo 安装 Pillow（GIF支持）和 pystray（托盘图标）...
pip install -r requirements.txt
echo.
echo === 安装完成！===
echo 双击 bear.py 或运行 python bear.py 启动小熊。
pause
