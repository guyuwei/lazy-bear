懒熊桌面版 - Windows 版

=== 安装方法 ===

方式一：直接运行 Python 脚本（推荐）
1. 安装 Python 3.8+：https://www.python.org/downloads/
   安装时勾选 "Add Python to PATH"
2. 双击运行 install.bat（自动安装依赖）
3. 双击 bear.py 或运行：python bear.py

方式二：打包成 exe
1. 安装 Python（同上）
2. 双击 build.bat（自动打包成 exe）
3. 运行 dist\熊.exe

=== 功能 ===
- 桌面漂浮小熊，GIF 动画
- 点击熊 → 打开/关闭聊天
- 右键 → 菜单
- Enter 发送，Esc 取消
- 鼠标离开 → 熊随机嘀咕
- 自动自言自语（2-5分钟）
- 下班倒计时（17:30）
- 5 分钟自动换姿势
- 系统托盘图标（需 pystray）

=== 依赖 ===
pip install Pillow pystray
