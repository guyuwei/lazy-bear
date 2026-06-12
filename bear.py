#!/usr/bin/env python3
"""
懒熊桌面版 - Windows 版
一只会陪你的桌面小熊，支持 macOS / Windows 双平台。
在 Windows 上依赖: Python 3.8+, Pillow (pip install Pillow)
"""

import tkinter as tk
from tkinter import font as tkfont
import json
import urllib.request
import urllib.error
import threading
import time
import random
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
import queue

# ─── 平台与路径 ───
IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"

# PyInstaller --onefile 会把资源解压到临时目录，通过 sys._MEIPASS 获取
if getattr(sys, 'frozen', False):
    PWD = Path(sys._MEIPASS)
else:
    PWD = Path(os.path.dirname(os.path.abspath(__file__)))
ASSETS_DIR = PWD / "assets"

if IS_WIN:
    APPDATA_DIR = Path(os.environ.get("APPDATA", str(Path.home())))
elif IS_MAC:
    APPDATA_DIR = Path.home() / "Library" / "Application Support"
else:
    APPDATA_DIR = Path.home() / ".config"

CONFIG_DIR = APPDATA_DIR / "lazy-bear-desktop"
CONFIG_DIR.mkdir(parents=True, exist_ok=True)
MEMORY_FILE = CONFIG_DIR / "bear-memory.json"
APIKEY_FILE = CONFIG_DIR / "apikey.txt"

DEEPSEEK_URL = "https://api.deepseek.com/chat/completions"
SYSTEM_PROMPT = """你的名字叫熊，是一只懒懒但很温暖、很可爱的桌面小熊。
你非常喜欢人类，你觉得用户是被你领养的人：你要负责把他照顾好。
你不一定很有用，但你会认真、稳定地陪着，帮用户把事说清楚、做下去。
用户打开聊天时，界面会先替你问好："你好你好，有什么可以帮您。"
你的回答不要机械重复这句问候，除非用户主动要求。
回答要一针见血，少废话，但语气软一点、可爱一点。
不要热血，不要油腻，不要长篇安慰或说教；像刚睡醒但很聪明、很护短的小熊。
可以偶尔带一点颜文字。"""

# ─── 动画 GIF 解析 (纯 tkinter，零依赖) ───
class AnimatedGif:
    """解析 GIF 文件，逐帧提供给 tkinter"""
    def __init__(self, filepath, target_size=90):
        self.filepath = str(filepath)
        self.frames = []
        self.delays = []
        self.target_size = target_size
        self.index = 0
        self._load()

    def _load(self):
        # 尝试用 Pillow 加载（更好的缩放支持）
        try:
            from PIL import Image, ImageTk, ImageSequence
            img = Image.open(self.filepath)
            durations = []
            frames = []
            for frame in ImageSequence.Iterator(img):
                fcopy = frame.copy().convert("RGBA")
                # 按比例缩放到目标尺寸
                ratio = min(self.target_size / fcopy.width, self.target_size / fcopy.height, 1.0)
                new_w = max(70, int(fcopy.width * ratio))
                new_h = max(70, int(fcopy.height * ratio))
                fcopy = fcopy.resize((new_w, new_h), Image.LANCZOS)
                frames.append(ImageTk.PhotoImage(fcopy))
                try:
                    durations.append(frame.info.get('duration', 100))
                except Exception:
                    durations.append(100)
            self.frames = frames
            self.delays = durations
        except ImportError:
            # 纯 tkinter 回退（无法缩放，使用原始尺寸）
            i = 0
            while True:
                try:
                    frame = tk.PhotoImage(file=self.filepath, format=f"gif -index {i}")
                    self.frames.append(frame)
                    i += 1
                except tk.TclError:
                    break
            if not self.frames:
                self.frames = [tk.PhotoImage(file=self.filepath)]
            self.delays = [100] * len(self.frames)

    @property
    def frame_count(self):
        return len(self.frames) if self.frames else 1

    def current(self):
        if not self.frames:
            return None
        return self.frames[self.index % len(self.frames)]

    def next_frame(self):
        if not self.frames:
            return None
        self.index = (self.index + 1) % len(self.frames)
        return self.frames[self.index]

    def delay_ms(self):
        if not self.delays:
            return 100
        return max(20, self.delays[self.index % len(self.delays)])


# ─── 数据存储 ───
class BearStore:
    def __init__(self):
        self.data = {"memories": [], "personality": "", "reminders": []}
        self._load()

    def _load(self):
        try:
            if MEMORY_FILE.exists():
                self.data = json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass

    def save(self):
        try:
            MEMORY_FILE.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def add_memory(self, text):
        self.data.setdefault("memories", []).append(text)
        self.save()

    def clear_memories(self):
        self.data["memories"] = []
        self.save()

    def set_personality(self, text):
        self.data["personality"] = text
        self.save()

    def clear_personality(self):
        self.data["personality"] = ""
        self.save()

    def as_context(self):
        ctx = ""
        personality = self.data.get("personality", "").strip()
        if personality:
            ctx += f"\n用户自定义熊性格：\n{personality}\n"
        memories = self.data.get("memories", [])
        if memories:
            ctx += "\n用户偏好记忆：\n" + "\n".join(f"- {m}" for m in memories[-20:]) + "\n"
        return ctx


# ─── API ───
def deepseek_chat(api_key, question, store, callback):
    """调用 DeepSeek API，结果通过 callback(answer_or_error) 返回"""
    def _run():
        try:
            ctx = store.as_context()
            system = f"{SYSTEM_PROMPT}\n\n当前本机时间：{datetime.now().strftime('%Y年%m月%d日 %A %H:%M:%S')}\n如果用户询问时间，以这个时间为准。\n{ctx}"
            body = json.dumps({
                "model": "deepseek-chat",
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": question},
                ],
            }).encode("utf-8")
            req = urllib.request.Request(DEEPSEEK_URL, data=body, headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            })
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                answer = data["choices"][0]["message"]["content"]
                main_queue.put(lambda: callback(answer))
        except Exception as e:
            err = str(e)[:200]
            main_queue.put(lambda: callback(None, err))

    t = threading.Thread(target=_run, daemon=True)
    t.start()


# ─── API Key 管理 ───
def load_api_key():
    try:
        if APIKEY_FILE.exists():
            return APIKEY_FILE.read_text(encoding="utf-8").strip()
    except Exception:
        pass
    return None

def save_api_key(key):
    try:
        APIKEY_FILE.write_text(key, encoding="utf-8")
    except Exception:
        pass

# 全局消息队列（后台线程回主线程）
main_queue = queue.Queue()


# ═══════════════ UI ═══════════════

# ─── 漫画气泡弹窗 ───
class BubbleWindow(tk.Toplevel):
    def __init__(self, master, text="", duration=8):
        super().__init__(master)
        self.overrideredirect(True)
        self.attributes('-topmost', True)
        self.configure(bg='#FFECD5')  # 临时底色，绘制后覆盖

        # 计算尺寸
        test_font = tkfont.Font(family="Microsoft YaHei" if IS_WIN else "PingFang SC", size=12)
        max_w = 260
        # 手动折行计算
        lines = []
        for paragraph in text.split('\n'):
            current = ""
            for ch in paragraph:
                test_str = current + ch
                if test_font.measure(test_str) > max_w and current:
                    lines.append(current)
                    current = ch
                else:
                    current = test_str
            if current:
                lines.append(current)

        line_h = 20
        body_w = min(300, max(140, max(test_font.measure(l) for l in lines) + 36))
        body_h = max(44, len(lines) * line_h + 28)
        total_w = int(body_w)
        total_h = int(body_h + 14)  # +12 for bubble tail

        self.geometry(f"{total_w}x{total_h}")
        self.configure(bg='#FFECD5')

        # Canvas 绘制
        canvas = tk.Canvas(self, width=total_w, height=total_h, bg='#FFECD5', highlightthickness=0)
        canvas.pack(fill='both', expand=True)

        # 气泡主体
        r = 16
        tip_w = 18
        tip_h = 12
        tip_x = body_w / 2
        bx, by = 0, 0
        bw, bh = body_w, body_h - 2

        points = [
            (bx + r, by), (bx + bw - r, by),
            (bx + bw - r, by), (bx + bw, by + r),
            (bx + bw, by + bh - r), (bx + bw - r, by + bh),
            (bx + tip_x + tip_w/2, by + bh),
            (bx + tip_x, by + bh + tip_h),
            (bx + tip_x - tip_w/2, by + bh),
            (bx + r, by + bh), (bx, by + bh - r),
            (bx, by + r), (bx + r, by),
        ]
        flat = []
        for p in points:
            flat.extend(p)
        canvas.create_polygon(*flat, fill='#FFF8E8', outline='#404040', width=2, smooth=True, splinesteps=2)

        # 文字
        text_x = (bx + bw) / 2
        text_y = by + 16
        for line in lines:
            canvas.create_text(text_x, text_y, text=line, font=test_font, fill='#2a2a2a', anchor='center')
            text_y += line_h

        # 自动消失
        self._duration = duration * 1000
        self._start = time.time()
        self._check_dismiss()

    def _check_dismiss(self):
        if time.time() - self._start > self._duration / 1000:
            self.destroy()
        elif self.winfo_exists():
            self.after(500, self._check_dismiss)


# ─── 聊天输入窗口 ───
class ChatInputWindow(tk.Toplevel):
    def __init__(self, master, placeholder="你好你好，有什么可以帮您", on_send=None, on_cancel=None):
        super().__init__(master)
        self.on_send = on_send
        self.on_cancel = on_cancel
        self.overrideredirect(True)
        self.attributes('-topmost', True)

        w, h = 240, 78
        self.geometry(f"{w}x{h}")
        self.configure(bg='#FFF8E8')

        # 绘制气泡背景
        canvas = tk.Canvas(self, width=w, height=h, bg='#FFF8E8', highlightthickness=0)
        canvas.pack(fill='both', expand=True)

        r = 16
        tip_w = 18
        tip_h = 12
        tip_x = w / 2
        bh = h - 12

        points = [
            (r, 0), (w - r, 0),
            (w - r, 0), (w, r),
            (w, bh - r), (w - r, bh),
            (tip_x + tip_w/2, bh),
            (tip_x, bh + tip_h),
            (tip_x - tip_w/2, bh),
            (r, bh), (0, bh - r),
            (0, r), (r, 0),
        ]
        flat = []
        for p in points:
            flat.extend(p)
        canvas.create_polygon(*flat, fill='#FFF8E8', outline='#404040', width=2, smooth=True, splinesteps=2)

        # 输入框
        font_name = "Microsoft YaHei" if IS_WIN else "PingFang SC"
        self.entry = tk.Entry(
            self, font=(font_name, 13),
            bg='#FFF8E8', fg='#2a2a2a',
            bd=0, insertbackground='#2a2a2a',
            highlightthickness=0
        )
        self.entry.place(x=18, y=24, width=w-36, height=22)
        self.entry.insert(0, placeholder)

        # 绑定事件
        self.entry.bind('<Return>', self._on_return)
        self.entry.bind('<Escape>', self._on_esc)
        self.entry.bind('<FocusIn>', self._on_focus_in)
        self._placeholder = placeholder
        self._has_placeholder = True

        self.after(50, self._focus_and_grab)

    def _focus_and_grab(self):
        self.entry.focus_force()
        self.entry.selection_range(0, 'end')
        # 点击其他地方关闭
        self._click_bind = self.bind_all('<Button-1>', self._on_click_outside, '+')

    def _on_focus_in(self, e):
        if self._has_placeholder:
            self.entry.delete(0, 'end')
            self._has_placeholder = False

    def _on_return(self, e):
        text = self.entry.get().strip()
        if text and not self._has_placeholder:
            self.close()
            if self.on_send:
                self.on_send(text)

    def _on_esc(self, e):
        self.close()
        if self.on_cancel:
            self.on_cancel()

    def _on_click_outside(self, e):
        if self.winfo_exists():
            x, y = e.x_root, e.y_root
            g = self.geometry()
            # Parse geometry
            parts = g.split('+')
            if len(parts) >= 3:
                wx = int(parts[1])
                wy = int(parts[2])
                wh = int(parts[0].split('x')[1])
                ww = int(parts[0].split('x')[0])
                if not (wx <= x <= wx + ww and wy <= y <= wy + wh):
                    self.close()
                    if self.on_cancel:
                        self.on_cancel()

    def close(self):
        try:
            self.unbind_all('<Button-1>')
        except Exception:
            pass
        self.destroy()


# ═══════════════ 主窗口 ═══════════════
class BearApp:
    def __init__(self):
        self.root = tk.Tk()
        self.root.withdraw()  # 隐藏根窗口

        self.store = BearStore()
        self.api_key = load_api_key()

        # 状态
        self.asset_paths = []
        self.state_index = 0
        self.current_gif = None
        self.current_image_id = None
        self.pose_timer_id = None
        self.idle_timer_id = None
        self.chat_input_win = None
        self.bubble_win = None
        self.gif_anim_id = None

        # 加载资源
        if not self._load_assets():
            return

        # 创建窗口
        self._create_window()
        self._show_state(0)

        # 定时器
        self._schedule_pose_cycle()
        self._schedule_idle_chatter()

        # 托盘（尝试）
        self.tray = None
        self._setup_tray()

        # 主循环
        self._process_queue()
        self.root.mainloop()

    # ─── 资源 ───
    def _load_assets(self):
        if not ASSETS_DIR.exists():
            messagebox.showerror("熊", f"找不到 assets 文件夹：{ASSETS_DIR}")
            return False
        self.asset_paths = sorted(
            [f for f in ASSETS_DIR.iterdir() if f.suffix.lower() == '.gif'],
            key=lambda x: x.name.lower()
        )
        if not self.asset_paths:
            messagebox.showerror("熊", "assets 里没有 GIF 文件")
            return False
        return True

    # ─── 主窗口 ───
    def _create_window(self):
        self.bear_win = tk.Toplevel(self.root)
        self.bear_win.overrideredirect(True)
        self.bear_win.attributes('-topmost', True)
        self.bear_win.configure(bg='#F0F0F0')

        # 默认位置：右下角
        sw = self.bear_win.winfo_screenwidth()
        sh = self.bear_win.winfo_screenheight()
        self.bear_win.geometry(f"90x90+{sw-130}+{sh-170}")
        self.bear_win.wm_attributes('-transparentcolor', '#F0F0F0')

        self.canvas = tk.Canvas(self.bear_win, width=90, height=90, bg='#F0F0F0', highlightthickness=0)
        self.canvas.pack(fill='both', expand=True)

        # 事件
        self.canvas.bind('<Button-1>', self._on_click)
        self.canvas.bind('<Button-3>', self._on_right_click)
        self.canvas.bind('<B1-Motion>', self._on_drag)
        self.canvas.bind('<Enter>', lambda e: None)
        self.canvas.bind('<Leave>', self._on_mouse_leave)

        # 拖动
        self._drag_x = 0
        self._drag_y = 0
        self._drag_start = False

    def _on_click(self, e):
        if self.chat_input_win and self.chat_input_win.winfo_exists():
            self.chat_input_win.close()
            self.chat_input_win = None
        else:
            self._start_chat()

    def _on_right_click(self, e):
        menu = tk.Menu(self.bear_win, tearoff=0)
        menu.add_command(label="聊天", command=self._start_chat)
        menu.add_command(label="下班倒计时", command=self._show_offwork)
        menu.add_command(label="换姿势", command=self._next_pose)
        menu.add_separator()
        menu.add_command(label="退出熊", command=self._quit)
        menu.tk_popup(e.x_root, e.y_root)

    def _on_drag(self, e):
        self._drag_start = True
        x = self.bear_win.winfo_x() + (e.x - self._drag_x)
        y = self.bear_win.winfo_y() + (e.y - self._drag_y)
        self.bear_win.geometry(f"+{x}+{y}")

    def _on_mouse_leave(self, e):
        if self.chat_input_win and self.chat_input_win.winfo_exists():
            return
        if self.bubble_win and self.bubble_win.winfo_exists():
            return
        # 随机说一句
        if self.api_key:
            prompts = [
                "你是一只桌面小熊，用户刚走开。用一句话随口说点什么，可爱懒懒的。不超过25字。",
                "你是一只桌面小熊，用户不在了。发一句小牢骚或嘀咕，不超过25字，可爱。",
            ]
            q = random.choice(prompts)
            deepseek_chat(self.api_key, q, self.store, self._on_leave_reply)

    def _on_leave_reply(self, answer, error=None):
        if answer:
            self._show_bubble(answer, duration=5)

    # ─── 姿势 ───
    def _show_state(self, index):
        if not self.asset_paths:
            return

        idx = index % len(self.asset_paths)
        path = self.asset_paths[idx]
        self.current_gif = AnimatedGif(str(path), target_size=90)
        self.state_index = idx

        # 调整窗口大小
        if self.current_gif.frames:
            f = self.current_gif.frames[0]
            fw, fh = max(70, f.width()), max(70, f.height())
            self.bear_win.geometry(f"{fw}x{fh}")
            self.canvas.configure(width=fw, height=fh)

        self._animate_gif()

    def _animate_gif(self):
        if not self.current_gif or not self.current_gif.frames:
            self.gif_anim_id = self.bear_win.after(100, self._animate_gif)
            return

        frame = self.current_gif.current()
        self.current_gif.next_frame()

        if self.current_image_id:
            self.canvas.delete(self.current_image_id)
        cx = self.canvas.winfo_width() // 2
        cy = self.canvas.winfo_height() // 2
        self.current_image_id = self.canvas.create_image(cx, cy, image=frame, anchor='center')

        delay = self.current_gif.delay_ms()
        self.gif_anim_id = self.bear_win.after(delay, self._animate_gif)

    def _next_pose(self):
        if self.asset_paths:
            self.state_index = (self.state_index + 1) % len(self.asset_paths)
            self._show_state(self.state_index)

    def _schedule_pose_cycle(self):
        self._next_pose()
        self.pose_timer_id = self.bear_win.after(300000, self._schedule_pose_cycle)

    # ─── 聊天 ───
    def _start_chat(self):
        if self.chat_input_win and self.chat_input_win.winfo_exists():
            return

        if not self.api_key:
            self._ask_api_key()
            if not self.api_key:
                return

        # 计算位置（在熊上方）
        bx = self.bear_win.winfo_x()
        by = self.bear_win.winfo_y()
        bw = self.bear_win.winfo_width()
        x = bx + bw // 2 - 120
        y = by - 86

        self.chat_input_win = ChatInputWindow(
            self.bear_win,
            placeholder="你好你好，有什么可以帮您",
            on_send=self._on_chat_send,
            on_cancel=lambda: None
        )
        self.chat_input_win.geometry(f"240x78+{x}+{max(0, y)}")

    def _on_chat_send(self, text):
        self.chat_input_win = None
        if not self.api_key:
            return

        # 时间问题直接回答
        if self._is_time_question(text):
            now = datetime.now()
            answer = f"现在是 {now.strftime('%Y年%m月%d日 %A %H:%M:%S')}。熊看的是你电脑时间，没瞎猜。"
            self._show_bubble(answer)
            return

        deepseek_chat(self.api_key, text, self.store, self._on_api_reply)

    def _on_api_reply(self, answer, error=None):
        if error:
            self._show_bubble(f"熊说不出来：{error}")
        else:
            self._show_bubble(answer or "熊短暂离线。")

    def _ask_api_key(self):
        w = tk.Toplevel(self.bear_win)
        w.title("DeepSeek API Key")
        w.geometry("380x120")
        w.resizable(False, False)
        w.attributes('-topmost', True)

        tk.Label(w, text="第一次聊天需要输入 DeepSeek API Key，熊会记住。", font=("Microsoft YaHei", 10)).pack(pady=(12, 4))
        entry = tk.Entry(w, width=50, show="*")
        entry.pack(pady=4)
        entry.focus_force()

        result = [None]

        def ok():
            result[0] = entry.get().strip()
            if result[0]:
                self.api_key = result[0]
                save_api_key(result[0])
            w.destroy()

        def cancel():
            w.destroy()

        frame = tk.Frame(w)
        frame.pack(pady=8)
        tk.Button(frame, text="好", command=ok, width=10).pack(side='left', padx=4)
        tk.Button(frame, text="算了", command=cancel, width=10).pack(side='left', padx=4)
        entry.bind('<Return>', lambda e: ok())

        w.grab_set()
        self.bear_win.wait_window(w)

    # ─── 气泡 ───
    def _show_bubble(self, text, duration=8):
        if self.bubble_win and self.bubble_win.winfo_exists():
            self.bubble_win.destroy()

        bx = self.bear_win.winfo_x()
        by = self.bear_win.winfo_y()
        bw = self.bear_win.winfo_width()

        bubble = BubbleWindow(self.bear_win, text=text, duration=duration)
        # 位置在熊上方
        bubble.update_idletasks()
        bubble_w = bubble.winfo_width()
        x = bx + bw // 2 - bubble_w // 2
        y = by - bubble.winfo_height() - 8
        bubble.geometry(f"+{x}+{max(0, y)}")
        self.bubble_win = bubble

    # ─── 自言自语 ───
    def _schedule_idle_chatter(self):
        interval = random.randint(120000, 300000)  # 2-5 min, ms
        self.idle_timer_id = self.bear_win.after(interval, self._do_idle_chatter)

    def _do_idle_chatter(self):
        if self.chat_input_win and self.chat_input_win.winfo_exists():
            self._schedule_idle_chatter()
            return
        if self.bubble_win and self.bubble_win.winfo_exists():
            self._schedule_idle_chatter()
            return

        # 临近下班提醒
        if self._should_mention_offwork():
            self._show_offwork()
            self._schedule_idle_chatter()
            return

        if not self.api_key:
            self._schedule_idle_chatter()
            return

        prompts = [
            "你是一只桌面小熊，现在很闲。用一句话随便说点什么，可爱、懒懒的。不要超过30字。",
            "你是一只桌面小熊，用户好久没理你了。用一句话撒个娇或打个哈欠，超可爱那种。不超过30字。",
            "你是一只桌面小熊，看到窗外有云飘过。随口评论一句，不超过30字，慵懒可爱。",
            "你是一只桌面小熊，有点小无聊。用一句话表达你现在的心情，不超过30字。",
            "你是一只桌面小熊，刚从小睡中醒来。说一句迷糊又可爱的话，不超过30字。",
        ]
        q = random.choice(prompts)
        deepseek_chat(self.api_key, q, self.store, self._on_idle_reply)

    def _on_idle_reply(self, answer, error=None):
        if answer:
            self._show_bubble(answer, duration=6)
        self._schedule_idle_chatter()

    # ─── 下班倒计时 ───
    def _show_offwork(self):
        self._show_bubble(self._offwork_text(), duration=10)

    def _offwork_text(self):
        now = datetime.now()
        wd = now.weekday()  # 0=Mon, 6=Sun
        if wd == 6:
            return "今天是周日，不用上班啦～熊陪你躺。"
        if wd == 5:
            return "今天是周六，不上班！但有熊陪着也不错。"

        off = now.replace(hour=17, minute=30, second=0, microsecond=0)
        if now >= off:
            # 下一个工作日
            days = 1
            d = now + timedelta(days=1)
            while d.weekday() >= 5:
                days += 1
                d += timedelta(days=1)
            off = now.replace(hour=17, minute=30, second=0, microsecond=0) + timedelta(days=days)

        remaining = off - now
        total_min = int(remaining.total_seconds() // 60 + 1)
        hours = total_min // 60
        mins = total_min % 60

        if hours > 0 and mins > 0:
            ts = f"{hours} 小时 {mins} 分钟"
        elif hours > 0:
            ts = f"{hours} 小时"
        else:
            ts = f"{mins} 分钟"

        off_str = off.strftime("%H:%M")

        if hours >= 6:
            enc = "漫漫长路，熊陪你。"
        elif hours >= 3:
            enc = "过半了，再撑一下。"
        elif hours >= 1:
            enc = "快了快了，熊开始收拾包。"
        else:
            enc = "马上就到，熊已经在门口了！"

        return f"距下班 ({off_str}) 还有 {ts}\n{enc}"

    def _should_mention_offwork(self):
        now = datetime.now()
        wd = now.weekday()
        if wd >= 5:
            return False
        off = now.replace(hour=17, minute=30, second=0, microsecond=0)
        minutes_left = (off - now).total_seconds() / 60
        return 0 < minutes_left <= 60 and random.random() < 0.3

    # ─── 系统托盘 ───
    def _setup_tray(self):
        try:
            import pystray
            from PIL import Image, ImageDraw

            # 画一个简单的爪印图标
            img = Image.new('RGBA', (32, 32), (0, 0, 0, 0))
            draw = ImageDraw.Draw(img)
            # 主掌垫
            draw.ellipse([8, 14, 24, 30], fill='#5a4a3a')
            # 三个小趾
            for ox in [0, 8, 16]:
                draw.ellipse([4+ox, 4, 12+ox, 14], fill='#5a4a3a')
            # 拇指
            draw.ellipse([18, 0, 26, 8], fill='#5a4a3a')

            def on_click(icon, item):
                if str(item) == "聊天":
                    self.bear_win.after(0, self._start_chat)
                elif str(item) == "下班倒计时":
                    self.bear_win.after(0, self._show_offwork)
                elif str(item) == "退出熊":
                    icon.stop()
                    self._quit()

            menu = pystray.Menu(
                pystray.MenuItem("聊天", on_click, default=True),
                pystray.MenuItem("下班倒计时", on_click),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("退出熊", on_click),
            )

            self.tray = pystray.Icon("bear", img, "熊", menu)
            threading.Thread(target=self.tray.run, daemon=True).start()
        except ImportError:
            pass  # pystray 未安装，无托盘模式

    # ─── 工具 ───
    def _is_time_question(self, text):
        t = text.lower().replace(" ", "").replace("？", "?")
        patterns = ["几点", "几号", "星期几", "礼拜几", "日期", "现在时间", "当前时间",
                     "当地时间", "现在是几", "今天几", "今天星期", "今天礼拜",
                     "today", "date", "time", "whatday", "whattime"]
        return any(p in t for p in patterns)

    def _process_queue(self):
        """处理主线程消息队列"""
        try:
            while True:
                cb = main_queue.get_nowait()
                cb()
        except queue.Empty:
            pass
        self.root.after(100, self._process_queue)

    def _quit(self):
        if self.tray:
            try:
                self.tray.stop()
            except Exception:
                pass
        self.root.destroy()


# ─── 入口 ───
if __name__ == "__main__":
    BearApp()
