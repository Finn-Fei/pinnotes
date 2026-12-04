# -*- coding: utf-8 -*-
"""
钉子便签 PinNotes
类似 Windows 便签 + 真正钉在桌面最上层。
版本号单一来源见下方 APP_VERSION（面板标题/找窗串/打包名均引用它）。
• 选区级富文本（B/I/U 只作用于选中文本）
• 标题栏任意区域可拖动（含图钉标签）
• 右键菜单：撤销/剪切/复制/粘贴/全选
• 字体族 / 字号 / 颜色可调
• 数据保存在 exe/脚本同目录 notes_data.json
"""
import json
import os
import re
import shutil
import sys
import time
import tkinter as tk
from tkinter import font as tkfont

# 版本号单一来源：面板标题、FindWindowW 找窗串、打包产物名均引用此常量，
# 发版时只改这一处（审查 01-L1/03-W14/04-M1：原先三处硬编码 v3.0 与对外 v4.0 漂移）。
APP_VERSION = "4.2.0"

# DPI 感知（必须在创建 Tk 之前）：避免 125%/150% 缩放下文字发虚、跨屏坐标漂移
try:
    import ctypes
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

APP_DIR = os.path.dirname(os.path.abspath(sys.argv[0]))
DATA_FILE = os.path.join(APP_DIR, "notes_data.json")
LOG_FILE = os.path.join(APP_DIR, "notes_error.log")


def resource_path(name):
    """资源查找：onefile 打包后资源在 _MEIPASS 临时目录，开发态在同目录。"""
    for base in (getattr(sys, "_MEIPASS", None), APP_DIR):
        if base:
            p = os.path.join(base, name)
            if os.path.exists(p):
                return p
    return None

# 单实例互斥锁：两个进程同时写 notes_data.json 会互相覆盖导致丢便签。
# 03-W05：Local\ + 数据目录哈希 → 同会话同目录互斥（保数据），跨会话/跨目录放行（保可用）。
_MUTEX_HANDLE = None
import hashlib as _hashlib
MUTEX_NAME = "Local\\PinNotes_%s" % _hashlib.sha1(
    os.path.abspath(APP_DIR).encode("utf-8")).hexdigest()[:16]


def acquire_single_instance():
    """返回 True 表示拿到锁（本进程是唯一实例）。
    已存在实例时返回 False，调用方应提示用户并退出。"""
    global _MUTEX_HANDLE
    try:
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
        err = ctypes.get_last_error()
        if not handle:
            return True      # 拿不到句柄时不阻断用户使用
        if err == 183:       # ERROR_ALREADY_EXISTS
            kernel32.CloseHandle(handle)
            return False
        _MUTEX_HANDLE = handle
        return True
    except Exception:
        return True          # 非 Windows 或 API 不可用时放行，不做硬阻断


def focus_existing_instance():
    """尝试把已运行的窗口提到前台（尽力而为，不保证成功）。
    03-W04：标题去版本号前缀匹配；类名兜底只取可见窗口，避免唤出隐藏便签/它程序。"""
    try:
        import ctypes
        u = ctypes.windll.user32
        u.FindWindowW.restype = ctypes.c_void_p
        hwnd = u.FindWindowW(None, "便签列表 · v%s" % APP_VERSION)
        if not hwnd:
            # 枚举本类名窗口，仅取可见者（隐藏便签/tooltip 不唤出）
            found = []
            EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
            def cb(h, l):
                buf = ctypes.create_unicode_buffer(64)
                u.GetClassNameW(h, buf, 64)
                if buf.value == "TkTopLevel" and u.IsWindowVisible(h):
                    found.append(h)
                return True
            u.EnumWindows(EnumWindowsProc(cb), 0)
            hwnd = found[0] if found else None
        if hwnd:
            u.ShowWindow(hwnd, 9)       # SW_RESTORE
            if not u.SetForegroundWindow(hwnd):
                u.FlashWindow(hwnd, True)   # 前台锁失败时闪烁提示
    except Exception:
        pass


def log(msg):
    """轻量错误日志：.pyw 无控制台，异常必须落到文件才有迹可循。"""
    try:
        if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > 256 * 1024:
            os.replace(LOG_FILE, LOG_FILE + ".old")
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass

COLORS = {
    "黄色": {"bg": "#fff7ae", "fg": "#3d3a2a", "bar": "#f5e98c",
             "border": "#8a7a2e", "hover": "#eee394"},
    "绿色": {"bg": "#c9f2c7", "fg": "#2e4630", "bar": "#a8e3a4",
             "border": "#4f7a52", "hover": "#98d697"},
    "蓝色": {"bg": "#c3e0f9", "fg": "#2a3d4d", "bar": "#9fcdf2",
             "border": "#4a6f8f", "hover": "#8fc0e8"},
    "粉色": {"bg": "#fbd1e0", "fg": "#4d2f3d", "bar": "#f2aec9",
             "border": "#8f5570", "hover": "#ec98bc"},
    "深色": {"bg": "#2d3238", "fg": "#e8e8e8", "bar": "#22262b",
             "border": "#7d858d", "hover": "#353b42"},
}
FONT_SIZES = [9, 10, 11, 12, 14, 16, 18, 20]
CANDIDATE_FONTS = ["微软雅黑", "等线", "宋体", "黑体", "楷体", "仿宋",
                   "新宋体", "幼圆", "Segoe UI", "Consolas", "Arial"]
DEFAULT_W, DEFAULT_H = 520, 455   # 05-U5 冒烟：默认宽需≥WIDE_BAR_MIN(520)，否则新便签掉进紧凑模式，🎨/字体/字号被收进"···"；上调自480
NOTE_MIN_W, NOTE_MIN_H = 300, 220
# 无障碍：白字在 #4a90d9 上对比度仅 3.34:1（AA 需 4.5:1），改用更深蓝 5.17:1
ACTIVE_BG = "#2f6fb5"
ACTIVE_FG = "#ffffff"
WIDE_BAR_MIN = 520   # 宽版标题栏含长标题(12字≈101px)+全按钮实测需求≈495+边距；v3 修复上调自480，否则🎨/字体被裁到width=1；须与 DEFAULT_W 一致

# 局部格式 tag：bit = (bold, italic, underline)，7 种非空组合
FMT_KEYS = [(b, i, u) for b in (0, 1) for i in (0, 1) for u in (0, 1) if (b or i or u)]
FMT_TAG = {k: "fmt%d%d%d" % k for k in FMT_KEYS}
TAG_TO_KEY = {v: k for k, v in FMT_TAG.items()}
FMT_IDX = {"bold": 0, "italic": 1, "underline": 2}


def available_fonts():
    """返回系统真实存在的中文字体族（失败时回退）。"""
    try:
        have = set(tkfont.families())
    except Exception:
        return CANDIDATE_FONTS[:5]
    got = [f for f in CANDIDATE_FONTS if f in have]
    return got or ["微软雅黑"]


_CN_DIG = "零一二三四五六七八九"


def _cn2int(t):
    """中文数字(1–99)→int；无法解析返回 None。"""
    if not t or any(ch not in _CN_DIG[1:] + "十" for ch in t):
        return None
    if "十" in t:
        a, _, b = t.partition("十")
        tens = _CN_DIG.index(a) if a else 1
        ones = _CN_DIG.index(b) if b else 0
        return tens * 10 + ones
    if len(t) == 1:
        return _CN_DIG.index(t)
    return None


def _int2cn(n):
    """int(1–99)→中文数字。"""
    if n < 10:
        return _CN_DIG[n]
    tens, ones = divmod(n, 10)
    s = ("" if tens == 1 else _CN_DIG[tens]) + "十"
    if ones:
        s += _CN_DIG[ones]
    return s


def next_num(t):
    """序号递增纯函数（01-M1：支持1–99，消除十九/九十 IndexError，可离线单测）。"""
    if t.isdigit():
        return str(int(t) + 1)
    v = _cn2int(t)
    if v is None or v >= 99:
        return t
    return _int2cn(v + 1)


def virtual_screen_rect():
    """虚拟桌面总矩形 (vx, vy, vw, vh)，覆盖所有显示器（含负坐标副屏）。
    修复 03-W02/W03：原先只用主屏 winfo_screen* 判定越界/避让，副屏便签被误归位、菜单飞主屏。
    非 Windows 或 API 失败时回退主屏尺寸。"""
    try:
        import ctypes
        u = ctypes.windll.user32
        vx = u.GetSystemMetrics(76)   # SM_XVIRTUALSCREEN
        vy = u.GetSystemMetrics(77)   # SM_YVIRTUALSCREEN
        vw = u.GetSystemMetrics(78)   # SM_CXVIRTUALSCREEN
        vh = u.GetSystemMetrics(79)   # SM_CYVIRTUALSCREEN
        if vw > 0 and vh > 0:
            return vx, vy, vw, vh
    except Exception:
        pass
    return 0, 0, 1920, 1080


# ---------------------------------------------------------------- 应用管理器
class App:
    """集中管理便签生命周期、防抖持久化、退出。"""

    def __init__(self):
        self.root = tk.Tk()
        self.root.withdraw()
        # 01-H3：.pyw/冻结 exe 无控制台，Tk 回调异常默认走 stderr 不可见。
        # 重定向到 log()，让事件回调里的真实 bug 有落盘痕迹。
        self.root.report_callback_exception = self._on_callback_exception
        ico = resource_path("icon.ico")
        if ico:
            try:
                self.root.iconbitmap(ico)
            except Exception:
                pass
        self.notes = []
        self._save_job = None
        self._hard_job = None
        self._refresh_job = None
        self._list_panel = None
        self._changelog_win = None   # 更新记录窗口（单实例）
        self._dbl_times = []         # 标题栏连续双击时间戳（三连双击入口）
        self._warned = False
        self._load_degraded = False   # 02-D03/D10：加载不完整时禁止全量覆写
        self._merged_from_recovered = False   # 02-D2：.recovered 晋级标记，_load 尾段据此复位
        self._raw_records = []        # 原始存档记录，供降级时合并保留
        self.tray = None
        self._tray_thread = None     # 04-B1：托盘线程，_start_tray 里赋值；未启动时保持 None
        self.fonts = available_fonts()
        # 02-D14 + 02-D16 修复：孤儿 .tmp 不再无条件删除。
        # 崩溃窗口（fsync 完成、replace 之前被杀）内 .tmp 已是完整且可能比主档更新的数据，
        # 直接删会销毁已保存内容。改为：校验通过则转 .recovered 供 _load 合并晋级；失败才备份后删。
        for _t in (DATA_FILE + ".tmp", DATA_FILE + ".recovered.tmp"):
            try:
                if not os.path.exists(_t):
                    continue
                valid = False
                try:
                    with open(_t, "r", encoding="utf-8") as _f:
                        _d = json.load(_f)
                    valid = isinstance(_d, list)
                except Exception:
                    valid = False
                if valid:
                    # 转 .recovered，让 _load 的合并逻辑接管（它会再备份主档后晋级）
                    os.replace(_t, DATA_FILE + ".recovered")
                    log("检测到崩溃残留 .tmp（校验通过），转为 .recovered 待合并")
                else:
                    # 校验失败：备份留痕再删，不静默销毁
                    _bak = DATA_FILE + ".corrupt-%s" % time.strftime("%Y%m%d-%H%M%S")
                    try:
                        shutil.copy2(_t, _bak)
                        log("崩溃残留 .tmp 校验失败，已备份到 %s 后清理" % _bak)
                    except Exception:
                        pass
                    os.remove(_t)
            except Exception:
                pass
        self._load()
        # 用业务状态（visible 字段）判断，而非 winfo_viewable()：
        # mainloop 之前所有 Toplevel 都未映射，viewable 恒为 0，会导致每次都误弹面板。
        if self.notes and not any(n.visible for n in self.notes):
            self.toggle_list()

    def _on_callback_exception(self, exc, val, tb):
        import traceback
        log("回调异常: %r\n%s" % (val, "".join(traceback.format_exception(exc, val, tb))))

    # ---------- 数据 ----------
    def _backup_corrupt(self):
        """把当前存档另存为 .corrupt-时间戳（记录级损坏也备份，02-D02）。
        02-D3 修复：旧秒级时间戳 + copy2 无守卫，同秒两次备份互相覆盖（实测 collided 1→1）。
        现加毫秒 + 存在性守卫，保证每次备份生成唯一文件。"""
        try:
            if os.path.exists(DATA_FILE):
                base = DATA_FILE + ".corrupt-%s" % time.strftime("%Y%m%d-%H%M%S")
                bak = base
                seq = 0
                # 存在性守卫：同名则追加序号（.corrupt-<ts>-1/-2/...），永不覆盖旧快照
                while os.path.exists(bak):
                    seq += 1
                    bak = "%s-%d" % (base, seq)
                    if seq > 999:   # 极端保护：防死循环
                        break
                shutil.copy2(DATA_FILE, bak)
                log("存档已备份到 %s" % bak)
                return True
        except Exception as e:
            log("备份存档失败: %r" % (e,))
        return False

    @staticmethod
    def _valid_run(r):
        """runs 单条结构校验：[str, str, 三位0/1串]（02-D01/D16）。"""
        return (isinstance(r, (list, tuple)) and len(r) == 3
                and isinstance(r[0], str) and isinstance(r[1], str)
                and isinstance(r[2], str) and len(r[2]) == 3
                and set(r[2]) <= {"0", "1"})

    def _sanitize(self, d):
        """加载前结构校验：text 必须 str；runs 逐条校验，非法只丢该 run 保留 text。
        02-D1 修复：返回 (cleaned, degraded)。字段级损坏（text/runs 非 str/list）标记降级，
        由调用方 _load 走备份+降级通道，不再静默清空后无痕覆写原档。"""
        d = dict(d)
        degraded = False
        if not isinstance(d.get("text", ""), str):
            d["text"] = ""
            degraded = True        # text 类型异常→字段级损坏，需备份降级
        runs = d.get("runs") or []
        if not isinstance(runs, list):
            runs = []
            degraded = True        # runs 非列表→字段级损坏
        else:
            valid = [r for r in runs if self._valid_run(r)]
            if len(valid) != len(runs):
                degraded = True    # 有非法 run 被剔除→字段级损坏
            runs = valid
        d["runs"] = runs
        return d, degraded

    def _load(self):
        data = []
        read_ok = True
        # 02-D2 修复：启动时优先读取 .recovered 旁路（若比主档新），堵住跨重启丢编辑
        rec_path = DATA_FILE + ".recovered"
        if os.path.exists(rec_path) and os.path.exists(DATA_FILE):
            try:
                if os.path.getmtime(rec_path) >= os.path.getmtime(DATA_FILE):
                    with open(rec_path, "r", encoding="utf-8") as f:
                        rec_data = json.load(f)
                    if isinstance(rec_data, list) and rec_data:
                        log("检测到较新的恢复文件，优先加载 .recovered（%d 条）" % len(rec_data))
                        self._backup_corrupt()   # 先备份主档双保险
                        data = rec_data
                        read_ok = True
                        self._merged_from_recovered = True   # 02-D2：标记已合并，_load 尾段据此复位
            except Exception as e:
                log("读取 .recovered 失败，回退主档: %r" % (e,))
        if not data and os.path.exists(DATA_FILE):
            try:
                with open(DATA_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if not isinstance(data, list):
                    raise ValueError("存档根节点不是数组")
            except Exception as e:
                read_ok = False
                log("读取存档失败: %r" % (e,))
                if not self._backup_corrupt():
                    # 02-D03：读失败且备份失败→禁止后续全量覆写，避免覆盖可保全文件
                    self._load_degraded = True
                data = []
        self._raw_records = data if isinstance(data, list) else []
        skipped = 0
        field_degraded = False   # 02-D1：字段级损坏计数（text/runs 异常）
        for d in self._raw_records:
            if not isinstance(d, dict):
                skipped += 1
                log("跳过非对象记录（类型=%s，内容不记日志以防泄露）" % type(d).__name__)
                continue
            try:
                cleaned, deg = self._sanitize(d)
                if deg:
                    field_degraded = True
                self.spawn(cleaned)
            except Exception as e:
                skipped += 1
                log("跳过损坏便签记录: %r（text 不记日志）" % (e,))
        # merged 标志：数据源是否来自 .recovered 晋级（此时主档已 _backup_corrupt 保护）
        merged = bool(getattr(self, "_merged_from_recovered", False))
        self._merged_from_recovered = False
        if skipped or field_degraded:
            # 02-D02：记录级/字段级损坏先备份再兜底
            if not merged:               # 已因合并备份过则不重复备份（防 U13 同秒碰撞）
                self._backup_corrupt()
            self._load_degraded = True
            if field_degraded and not skipped:
                log("字段级损坏：已备份原档并置降级")
        if not self.notes:
            self.spawn(Note.default_state())
            if self._raw_records:
                self._load_degraded = True
        # 02-D2 修复：恢复晋级场景下主档已备份保护，可安全写主档并清理旁路（避免循环降级）
        if merged and skipped == 0 and not field_degraded:
            try:
                if os.path.exists(rec_path):
                    os.remove(rec_path)
                    log("恢复文件已晋级主档，删除 .recovered")
            except Exception:
                pass
            self._load_degraded = False   # 关键：复位，本次 _flush 写主档

    def save(self, delay_ms=500):
        """防抖保存：停止输入 500ms 后写盘；另有 5s 硬上限，避免长文连续输入永不落盘。"""
        if self._save_job:
            try:
                self.root.after_cancel(self._save_job)
            except Exception:
                pass
        self._save_job = self.root.after(delay_ms, self._flush)
        if not self._hard_job:
            self._hard_job = self.root.after(5000, self._flush)

    def _flush(self):
        for job in ("_save_job", "_hard_job"):
            h = getattr(self, job, None)
            if h:
                try:
                    self.root.after_cancel(h)
                except Exception:
                    pass
                setattr(self, job, None)
        try:
            payload = []
            for n in list(self.notes):
                if not n.alive():
                    continue
                try:
                    payload.append(n.state())
                except Exception as e:
                    log("序列化便签失败（保留在内存）: %r" % (e,))
                    continue
            # 02-D03/D10：加载降级时不覆写原档，改写到旁路 recovered 文件，保留原数据
            target = DATA_FILE + ".recovered" if self._load_degraded else DATA_FILE
            tmp = target + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=1)
                f.flush()
                os.fsync(f.fileno())   # 02-D05：刷到磁盘，断电不丢已写内容
            os.replace(tmp, target)   # 同卷原子替换
            if self._load_degraded and not self._warned:
                self._warned = True
                log("加载降级：本次保存写入旁路文件 %s，原档未覆盖" % target)
        except Exception as e:
            log("写盘失败: %r" % (e,))
            if not self._warned:
                self._warned = True
                try:
                    from tkinter import messagebox
                    messagebox.showwarning(
                        "钉子便签 · 保存失败",
                        "无法写入数据文件：\n%s\n\n请检查目录是否只读（Program Files 等）\n"
                        "或文件是否被其他程序占用。" % DATA_FILE,
                        parent=self.root)
                except Exception:
                    pass
        self.refresh_list()

    # ---------- 生命周期 ----------
    def spawn(self, state=None):
        if state is None:
            state = Note.default_state()
            # 级联偏移但夹取在虚拟桌面内，避免第 N 张便签跑到屏幕外（03-W03）
            vx, vy, vw, vh = virtual_screen_rect()
            ox = min(vx + 240 + 30 * len(self.notes), max(vx, vx + vw - 480))
            oy = min(vy + 200 + 30 * len(self.notes), max(vy, vy + vh - 400))
            state["x"], state["y"] = ox, oy
        n = Note(self, state)
        self.notes.append(n)
        n.win.after_idle(self.refresh_list)   # 延后到映射后，避免误显示"已隐藏"
        return n

    def hide(self, note):
        """✕：仅隐藏，数据保留在列表。"""
        log("便签被隐藏（✕ 点击或外部调用）")
        note.visible = False
        try:
            note.win.withdraw()
        except Exception:
            pass
        self.save(0)
        if all(not n.visible for n in self.notes):
            if not (self._list_panel and self._list_panel.winfo_exists()):
                self.toggle_list()
        self.refresh_list()

    def remove(self, note, confirmed=False):
        """列表中 🗑：真正删除。05-C2：默认先确认，防误触不可恢复损失。"""
        if not confirmed:
            from tkinter import messagebox
            preview = (note.preview_text() or "（空白便签）")[:30]
            parent = self._list_panel if (self._list_panel and
                                          self._list_panel.winfo_exists()) else self.root
            if not messagebox.askyesno(
                    "钉子便签 · 删除确认",
                    "确定永久删除这张便签？\n\n「%s」\n\n删除后不可恢复。" % preview,
                    parent=parent):
                return
        if note in self.notes:
            self.notes.remove(note)
        try:
            if note.win.winfo_exists():
                note.win.destroy()
        except Exception as e:
            log("销毁便签窗口失败: %r" % (e,))
        if not self.notes:
            self.quit(reason="remove_last_note")
        else:
            self.save(0)
            self.root.after_idle(self.refresh_list)   # 避开正在处理事件的控件被销毁

    # ---------- 列表 ----------
    def toggle_list(self):
        try:
            if self._list_panel and self._list_panel.winfo_exists():
                self._list_panel.destroy()
                self._list_panel = None
            else:
                self._list_panel = NoteListPanel(self)
        except Exception as e:
            log("打开列表失败: %r" % (e,))
            from tkinter import messagebox
            messagebox.showerror("钉子便签", "打开列表失败：%s" % e,
                                 parent=self._list_panel or self.root)

    def refresh_list(self):
        try:
            if self._list_panel and self._list_panel.winfo_exists():
                self._list_panel.refresh()
        except Exception as e:
            log("刷新列表失败: %r" % (e,))

    def _on_title_double_click(self, event=None):
        """标题栏连续三次双击 → 弹出更新记录。

        每次双击记一个时间戳，窗口 1.5s 内累积到 3 次即触发；
        超时重置。双击无位移，不会触发 _drag_move，与拖动不冲突。
        """
        now = time.time()
        times = [t for t in self._dbl_times if now - t < 1.5]
        times.append(now)
        self._dbl_times = times
        if len(self._dbl_times) >= 3:
            self._dbl_times = []
            self.show_changelog()

    def show_changelog(self):
        """弹出更新记录窗口（单实例：已开则提到前台）。

        内容取自随包分发的 CHANGELOG.md（resource_path 兼容打包 _MEIPASS）。
        轻量 markdown 渲染到单个 tk.Text：#/##/### 标题分级、> 引用、
        表格行、- 列表、--- 分隔线；只读但可选中复制。
        """
        # 单实例：窗口已存在则仅置前，避免堆叠多个
        try:
            if self._changelog_win and self._changelog_win.winfo_exists():
                self._changelog_win.deiconify()
                self._changelog_win.lift()
                self._changelog_win.focus_force()
                return
        except Exception:
            pass
        try:
            ChangelogWindow(self)
        except Exception as e:
            log("打开更新记录失败: %r" % (e,))
            from tkinter import messagebox
            messagebox.showerror("钉子便签", "打开更新记录失败：%s" % e,
                                 parent=self.root)

    def refresh_list_throttled(self):
        """输入时按 300ms 合并刷新，避免每敲一键重建整个面板。"""
        if self._refresh_job:
            return
        self._refresh_job = self.root.after(300, self._do_throttled_refresh)

    def _do_throttled_refresh(self):
        self._refresh_job = None
        self.refresh_list()

    def quit(self, reason="unknown"):
        """退出：先落盘，再延迟销毁。绝不在控件回调栈里同步 destroy 整个解释器。"""
        # 只记来源（便于排查"谁把我关了"），完整调用栈仅在诊断模式下记录
        log("退出程序，来源: %s" % reason)
        if os.environ.get("PINNOTES_TRACE_QUIT"):
            try:
                import traceback
                log("退出调用栈:\n" + "".join(traceback.format_stack()))
            except Exception:
                pass
        try:
            if self._save_job:
                self.root.after_cancel(self._save_job)
                self._save_job = None
            if self._hard_job:
                self.root.after_cancel(self._hard_job)
                self._hard_job = None
            self._flush()
        except Exception as e:
            log("退出前保存失败: %r" % (e,))
        try:
            if self._list_panel and self._list_panel.winfo_exists():
                self._list_panel.destroy()
            self._list_panel = None
            self.root.after_idle(self._destroy_root)
        except Exception:
            pass

    def _destroy_root(self):
        self._stop_tray()
        try:
            self.root.quit()
            self.root.destroy()
        except Exception:
            pass

    def run(self):
        self._start_tray()
        # 诊断：记录谁调用了 quit()（mainloop 无故返回时定位真凶）
        if os.environ.get("PINNOTES_TRACE_QUIT"):
            import traceback
            _orig_quit = self.root.quit

            def _traced_quit(*a, **k):
                log("quit() 被调用:\n" + "".join(traceback.format_stack()[-8:]))
                return _orig_quit(*a, **k)

            self.root.quit = _traced_quit
        try:
            log("进入 mainloop")
            if os.environ.get("PINNOTES_HEARTBEAT"):
                def beat(n=0):
                    log("heartbeat %d notes=%d" % (n, len(self.notes)))
                    self.root.after(1000, lambda: beat(n + 1))
                self.root.after(1000, beat)
            self.root.mainloop()
            log("mainloop 已返回（非正常情况）")
        except Exception as e:
            log("mainloop 异常: %r" % (e,))
        finally:
            # 04-B1：mainloop 无论正常返回还是抛异常，都要删掉托盘图标。
            # 托盘跑在守护线程里，pystray 的 NIM_DELETE 只在其 _mainloop 的
            # finally 块执行；若这里不显式 _stop_tray，守护线程被随进程掐死，
            # 旧图标残留成"幽灵"，用户下次启动看到两个钉子便签图标。
            try:
                self._stop_tray()
            except Exception as _e:
                log("run() 收尾清理托盘失败: %r" % (_e,))

    # ---------- 系统托盘 ----------
    @staticmethod
    def _draw_tray_icon(Image, ImageDraw):
        """用代码画一个 64x64 便签图标：黄色便签 + 红色图钉。
        不依赖任何图片文件/解码插件，打包后必然可用。"""
        S = 64
        img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        # 便签主体（留出边距，带一点卷角效果）
        d.rounded_rectangle([8, 12, 56, 56], radius=5, fill=(255, 247, 174, 255),
                            outline=(227, 210, 123, 255), width=2)
        # 三行文字示意线
        for i, y in enumerate((24, 33, 42)):
            d.rounded_rectangle([16, y, 48 - i * 6, y + 3], radius=1.5,
                                fill=(160, 150, 110, 255))
        # 红色图钉（顶部圆头 + 针尖）
        d.ellipse([26, 4, 38, 16], fill=(200, 60, 60, 255),
                  outline=(150, 35, 35, 255), width=1)
        d.polygon([(30, 14), (34, 14), (32, 22)], fill=(150, 35, 35, 255))
        return img

    def _start_tray(self):
        """托盘图标：便签可被窗口盖住，托盘是「随时找回来」的兜底入口。
        在独立线程里跑 pystray，所有 UI 操作都通过 root.after 回到主线程。"""
        if os.environ.get("PINNOTES_NO_TRAY"):
            log("托盘已按环境变量禁用")
            return
        try:
            import threading
            import pystray
            from PIL import Image
            # 关键：pystray 的 _win32 后端用 image.save(buf, 'ICO') 转 HICON，
            # 依赖 IcoImagePlugin 在被 import 时注册 save 处理器。
            # 冻结环境下它虽在 PYZ 里却未被自动加载，会抛 KeyError: 'ICO'。
            from PIL import IcoImagePlugin, PngImagePlugin  # noqa: F401
        except Exception as e:
            log("托盘不可用（依赖缺失）: %r" % (e,))
            return

        # 图标：程序化绘制，完全不依赖图片解码器。
        # （打包后 PIL 的插件自动注册在冻结环境里不可靠，Image.open 会报
        #   UnidentifiedImageError；直接画图最稳，且省掉把 png/ico 打进包里的体积。）
        try:
            from PIL import ImageDraw
            img = self._draw_tray_icon(Image, ImageDraw)
        except Exception as e:
            log("绘制托盘图标失败: %r" % (e,))
            return

        def ui(fn):
            """把操作切回 Tk 主线程。"""
            try:
                self.root.after(0, fn)
            except Exception:
                pass

        def show_all():
            for n in self.notes:
                n.visible = True
                try:
                    n.win.deiconify()
                    n.win.lift()
                except Exception:
                    pass
            self.save(0)
            self.refresh_list()

        def hide_all():
            for n in self.notes:
                n.visible = False
                try:
                    n.win.withdraw()
                except Exception:
                    pass
            self.save(0)

        menu = pystray.Menu(
            pystray.MenuItem("显示全部便签", lambda: ui(show_all), default=True),
            pystray.MenuItem("隐藏全部便签", lambda: ui(hide_all)),
            pystray.MenuItem("便签列表", lambda: ui(self.toggle_list)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("新建便签", lambda: ui(self.spawn)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出", lambda: ui(self.quit)),
        )

        try:
            self.tray = pystray.Icon("PinNotes", img, "钉子便签", menu)
            # 用守护线程跑 run()：run_detached 在 Windows 上会往主线程投递
            # WM_QUIT，把 Tk 的 mainloop 顶出来（实测 mainloop 2 秒后即返回）。
            import threading
            self._tray_thread = threading.Thread(target=self.tray.run, daemon=True)
            self._tray_thread.start()
            log("托盘已启动(thread)")
        except Exception as e:
            log("托盘启动失败: %r" % (e,))
            self.tray = None
            self._tray_thread = None

    def _stop_tray(self):
        try:
            if getattr(self, "tray", None):
                self.tray.stop()
                # 03-W07：等待托盘线程收尾（NIM_DELETE），防退出残留幽灵图标
                t = getattr(self, "_tray_thread", None)
                if t is not None:
                    t.join(timeout=1.0)
                self.tray = None
        except Exception:
            pass


# ---------------------------------------------------------------- 列表面板
class NoteListPanel(tk.Toplevel):
    """一览所有便签：点击定位/唤回，🗑 删除，＋ 新建，退出程序。"""

    W, H = 330, 420

    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.title("便签列表 · v%s" % APP_VERSION)
        self.configure(bg="#1e2126")
        self.attributes("-topmost", True)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        ico = resource_path("icon.ico")
        if ico:
            try:
                self.iconbitmap(ico)
            except Exception:
                pass

        head = tk.Frame(self, bg="#16181d", height=44)
        head.pack(fill="x")
        head.pack_propagate(False)
        self.head_lbl = tk.Label(head, text="📋 所有便签", bg="#16181d", fg="#e8e8e8",
                                 font=("微软雅黑", 11, "bold"))
        self.head_lbl.pack(side="left", padx=12)
        self._btn(head, "退出程序", "#a93226", self._confirm_quit).pack(side="right", padx=6, pady=8)
        self._btn(head, "＋ 新建", "#2f6fb5",
                  lambda: (self.app.spawn(), self.refresh())).pack(side="right", padx=6, pady=8)

        # 05-C1：滚动容器，便签再多也全部可达；高度随内容自适应（上限=工作区）
        wrap = tk.Frame(self, bg="#1e2126")
        wrap.pack(expand=True, fill="both", padx=8, pady=8)
        self.canvas = tk.Canvas(wrap, bg="#1e2126", highlightthickness=0, bd=0)
        self.vsb = tk.Scrollbar(wrap, orient="vertical", command=self.canvas.yview)
        self.body = tk.Frame(self.canvas, bg="#1e2126")
        self._body_id = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body.bind("<Configure>", lambda e: self.canvas.configure(
            scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(
            self._body_id, width=e.width))
        self.canvas.bind_all("<MouseWheel>", self._wheel)
        self.refresh()

    def _wheel(self, e):
        try:
            self.canvas.yview_scroll(int(-1 * (e.delta / 120)), "units")
        except Exception:
            pass

    def _confirm_quit(self):
        from tkinter import messagebox
        if messagebox.askyesno("钉子便签 · 退出", "保存并退出整个程序？", parent=self):
            self.app.quit(reason="list_panel_quit_button")

    def _btn(self, parent, text, bg, cmd):
        return tk.Button(parent, text=text, command=cmd, bg=bg, fg="#ffffff",
                         activebackground=bg, activeforeground="#ffffff",
                         relief="flat", font=("微软雅黑", 9), padx=10, cursor="hand2")

    def _on_close(self):
        try:
            self.canvas.unbind_all("<MouseWheel>")
        except Exception:
            pass
        self.app._list_panel = None
        self.destroy()

    def refresh(self):
        for w in self.body.winfo_children():
            w.destroy()
        n = len(self.app.notes)
        self.head_lbl.config(text="📋 所有便签 (%d)" % n)   # 05-C1：头部计数
        if not self.app.notes:
            tk.Label(self.body, text="（暂无便签）", bg="#1e2126",
                     fg="#a0a0a0").pack(pady=20)
        else:
            for i, note in enumerate(self.app.notes, 1):
                self._row(i, note)
        self.body.update_idletasks()
        req = self.body.winfo_reqheight()
        vx, vy, vw, vh = virtual_screen_rect()
        # 05-D1 修复：面板高度必须按本窗口实际 rooty 收敛，保证 bottom ≤ 屏幕；
        # 旧 vh-120 在 rooty=118 时 bottom=1138 超出 1080 屏 58px，末行不可达。
        # 保留 40px 余量给任务栏/边距。
        self.update_idletasks()
        rooty = self.winfo_rooty()
        avail = max(vy + vh - rooty - 40, 240)   # 至少 240，防极端小屏塌成 0
        max_h = avail
        h = min(max(req + 16, 120), max_h)
        need = req > max_h
        if need:
            # 05-D1 修复：滚动条显式 width=12，避免被 pack 竞争挤成 1px（旧实测 width=1/ismapped=0）
            self.vsb.configure(width=12)
            self.vsb.pack(side="right", fill="y")
        else:
            self.vsb.pack_forget()
        # 宽高按收敛后的 h 设置；位置保持首次打开的 +80+80（不强制重置用户拖动位置）
        cur_geo = self.geometry()
        try:
            cur_x = self.winfo_x()
            cur_y = self.winfo_y()
        except Exception:
            cur_x, cur_y = 80, 80
        self.geometry("%dx%d+%d+%d" % (self.W, h + 60, cur_x, cur_y))

    def _row(self, idx, note):
        c = COLORS.get(note.color_name, COLORS["黄色"])
        hidden = not note.visible
        preview = note.preview_text() or "（空白）"

        row = tk.Frame(self.body, bg="#262a31", cursor="hand2")
        row.pack(fill="x", pady=3)
        tk.Frame(row, bg=c["bg"], width=6).pack(side="left", fill="y")

        # 🗑 必须最先 pack，否则预览文字会把它的空间挤成 0 宽
        del_btn = tk.Label(row, text="🗑", bg="#262a31", fg="#e07a7a",
                           cursor="hand2", font=("Segoe UI", 10), width=3)
        del_btn.pack(side="right", padx=(0, 6))
        del_btn.bind("<Button-1>", lambda e, n=note: self.app.remove(n))

        pin = "📌" if note.pinned else "📍"
        state = "%s #%d%s" % (pin, idx, " · 隐藏" if hidden else "")
        tk.Label(row, text=state, bg="#262a31",
                 fg="#9a9a9a" if hidden else "#c8c8c8",
                 font=("微软雅黑", 9), anchor="w", width=10).pack(side="left", padx=4)
        tk.Label(row, text=preview, bg="#262a31", fg="#e8e8e8",
                 font=("微软雅黑", 9), anchor="w").pack(side="left", expand=True,
                                                        fill="x", padx=4)

        for w in row.winfo_children():
            if w is not del_btn:
                w.bind("<Button-1>", lambda e, n=note: self._focus(n))
        self._hover_row(row, del_btn)

    def _hover_row(self, row, del_btn=None):
        """整行 hover：子控件也要绑定，否则指针移到 Label 上会触发父 Frame 的 Leave。"""
        base, hover = "#262a31", "#2f343d"

        def paint(color):
            try:
                row.config(bg=color)
                for w in row.winfo_children():
                    if isinstance(w, tk.Label) and w is not del_btn:
                        w.config(bg=color)
            except Exception:
                pass

        for w in [row] + [x for x in row.winfo_children() if isinstance(x, tk.Label)]:
            w.bind("<Enter>", lambda e: paint(hover), add="+")
            w.bind("<Leave>", lambda e: paint(base), add="+")

    def _focus(self, note):
        note.visible = True
        try:
            note.win.deiconify()
            # 面板是置顶的：未置顶便签必须临时提层，否则 lift() 后仍在面板下方
            if not note.pinned:
                note.win.attributes("-topmost", True)
            note.win.lift()
            if not note.pinned:
                # 01-M3：回落前校验 pinned，避免 150ms 内用户置顶后被错误回落
                note.win.after(150, lambda: note.alive() and not note.pinned and
                               note.win.attributes("-topmost", False))
            note.text.focus_force()     # 焦点给正文，用户可直接打字
        except Exception as e:
            log("唤回便签失败: %r" % (e,))
        self.app.save(0)   # 01-L2：唤回即落盘 visible，崩溃不丢"已显示"状态
        self.refresh()


# ---------------------------------------------------------------- 更新记录
class ChangelogWindow(tk.Toplevel):
    """更新记录窗口：卡片式可折叠 UI 渲染随包 CHANGELOG.md。

    设计目标（取代旧版"整篇 markdown 平铺"的文本墙）：
      · 每个版本一张卡片，折叠态只显示 版本号·日期·一句话核心变化
      · 点击卡片展开才看该版本详情，默认全部折叠，只当前正式版展开
      · 暖色阅读主题呼应便签默认配色，版本号蓝色 chip，层次清晰
      · 滚动画布承载动态卡片；只读，正文可选中复制

    内容单一来源 = 仓库 CHANGELOG.md（打包时作为 data 捆绑），避免内嵌副本漂移。
    由 App.show_changelog 创建（单实例），标题栏三连双击触发。
    """

    W, H = 600, 640

    # 暖色阅读主题（呼应便签默认黄；对比度均按 AA 校核）
    C_WIN = "#faf7ef"      # 窗口底
    C_CARD = "#ffffff"     # 卡片底
    C_BORDER = "#e8e0cc"   # 卡片描边
    C_HEAD = "#f7f1de"     # 当前版本卡片头底色
    C_TITLE = "#3d3a2a"    # 主标题文字
    C_META = "#8d8778"     # 日期/次要文字
    C_BODY = "#4a4636"     # 正文文字
    C_ACCENT = "#2f6fb5"   # 版本号/强调（白字 5.17:1）
    C_ACCENT_FG = "#ffffff"
    C_WARN = "#b5852f"     # 负面记录标记
    C_QUOTE = "#7a7466"    # 引用/来源说明
    C_SEP = "#ece5d3"      # 分隔线

    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        app._changelog_win = self
        self.title("更新记录 · v%s" % APP_VERSION)
        self.configure(bg=self.C_WIN)
        self.attributes("-topmost", True)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        ico = resource_path("icon.ico")
        if ico:
            try:
                self.iconbitmap(ico)
            except Exception:
                pass

        # ── 顶部标题条 ──
        top = tk.Frame(self, bg=self.C_CARD, highlightthickness=0)
        top.pack(fill="x")
        tk.Frame(top, bg=self.C_ACCENT, width=4, height=26).pack(
            side="left", padx=(0, 10), pady=10)
        tk.Label(top, text="更新记录", bg=self.C_CARD, fg=self.C_TITLE,
                 font=("微软雅黑", 13, "bold")).pack(side="left", pady=10)
        tk.Label(top, text="v%s" % APP_VERSION, bg=self.C_ACCENT,
                 fg=self.C_ACCENT_FG, font=("Segoe UI", 8, "bold"),
                 padx=7, pady=2).pack(side="left", padx=10, pady=13)
        tk.Label(top, text="双击标题栏随时打开", bg=self.C_CARD, fg=self.C_META,
                 font=("微软雅黑", 8)).pack(side="right", padx=14)
        tk.Frame(self, bg=self.C_SEP, height=1).pack(fill="x")

        # ── 可滚动画布 ──
        self.canvas = tk.Canvas(self, bg=self.C_WIN, highlightthickness=0)
        self.vsb = tk.Scrollbar(self, orient="vertical", command=self.canvas.yview,
                                width=12)
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.vsb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=self.C_WIN)
        self._win_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", self._on_inner_cfg)
        self.canvas.bind("<Configure>", self._on_canvas_cfg)
        self.canvas.bind_all("<MouseWheel>", self._wheel)

        # 解析并构建卡片
        self._cards = []          # [(head, body, state, version)]
        self._build_cards()

        self.update_idletasks()
        self.geometry("%dx%d" % (self.W, self.H))
        self._center_on_parent()

    # ---------- 布局辅助 ----------
    def _on_inner_cfg(self, _e):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_cfg(self, e):
        self.canvas.itemconfigure(self._win_id, width=e.width)

    def _wheel(self, e):
        try:
            self.canvas.yview_scroll(int(-1 * (e.delta / 120)), "units")
        except Exception:
            pass

    def _center_on_parent(self):
        try:
            px = self.app.root.winfo_rootx()
            py = self.app.root.winfo_rooty()
            pw = self.app.root.winfo_width()
            ph = self.app.root.winfo_height()
            x = px + max((pw - self.W) // 2, 0)
            y = py + max((ph - self.H) // 2, 0)
            self.geometry("+%d+%d" % (x, y))
        except Exception:
            pass

    # ---------- CHANGELOG 解析 ----------
    def _parse_changelog(self, raw):
        """把 CHANGELOG.md 解析为结构化版本列表。

        返回 [(version, date, summary, body_lines)]：
          version    — "v4.2.0" 等
          date       — "2026-12-04" 或 ""
          summary    — 总览表"核心变化"那句（表格行优先）
          body_lines — 展开后显示的详细行
        """
        table_summaries = {}
        for line in raw.splitlines():
            m = re.match(
                r'^\|\s*\*{0,2}(v[\d.]+)\*{0,2}\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|',
                line)
            if m and m.group(1) not in table_summaries:
                table_summaries[m.group(1)] = m.group(3).strip().rstrip("|").strip()

        versions = []
        cur_ver = cur_date = None
        cur_body = []
        for line in raw.splitlines():
            h3 = re.match(r'^###\s+(v[\d.]+)', line)
            if h3:
                if cur_ver is not None:
                    versions.append((cur_ver, cur_date,
                                     table_summaries.get(
                                         cur_ver, cur_body[0].strip()
                                         if cur_body else ""),
                                     list(cur_body)))
                rest = line[4:].strip()
                date_m = re.search(r'(\d{4}-\d{2}-\d{2})', rest)
                cur_ver = h3.group(1)
                cur_date = date_m.group(1) if date_m else ""
                cur_body = []
                continue
            if cur_ver is not None:
                if line.strip() == "---":
                    continue
                if line.startswith("## "):
                    break
                cur_body.append(line)
        if cur_ver is not None:
            versions.append((cur_ver, cur_date,
                             table_summaries.get(
                                 cur_ver, cur_body[0].strip()
                                 if cur_body else ""),
                             list(cur_body)))
        return versions

    def _inline(self, s):
        """去掉行内 markdown 格式符号，保留纯文本。"""
        return re.sub(r'`([^`]*)`', r'\1',
                      re.sub(r'\*\*(.+?)\*\*', r'\1', s)).strip()

    # ---------- 卡片构建 ----------
    def _build_cards(self):
        text, err = self._load_text()
        if err:
            tk.Label(self.inner, text=err, bg=self.C_WIN, fg=self.C_WARN,
                     font=("微软雅黑", 10)).pack(padx=24, pady=30)
            return
        versions = self._parse_changelog(text)
        if not versions:
            tk.Label(self.inner, text="CHANGELOG.md 里没有版本节（### vX.Y.Z）",
                     bg=self.C_WIN, fg=self.C_WARN,
                     font=("微软雅黑", 10)).pack(padx=24, pady=30)
            return
        cur_ver_full = "v%s" % APP_VERSION
        for ver, date, summary, body_lines in versions:
            is_current = (ver == cur_ver_full)
            self._make_card(ver, date, summary, body_lines,
                            expanded=is_current, is_current=is_current)

    def _make_card(self, ver, date, summary, body_lines, expanded, is_current):
        """构造单张可折叠版本卡片。

        折叠态：[vX.Y.Z chip] [当前标] [一句话摘要] [日期] [▸]
        展开态：卡片头 + 详细正文（改了什么 / 为什么 / 怎么验证 / 负面记录）
        """
        card = tk.Frame(self.inner, bg=self.C_CARD, highlightthickness=1,
                        highlightbackground=self.C_BORDER)
        card.pack(fill="x", padx=18, pady=(0, 12))

        head_bg = self.C_HEAD if is_current else self.C_CARD
        head = tk.Frame(card, bg=head_bg)
        head.pack(fill="x", padx=1, pady=1)

        chip = tk.Label(head, text=ver, bg=self.C_ACCENT, fg=self.C_ACCENT_FG,
                        font=("Segoe UI", 8, "bold"), padx=7, pady=2)
        chip.pack(side="left", padx=(10, 8), pady=10)

        if is_current:
            tk.Label(head, text="当前", bg=self.C_WARN, fg="#ffffff",
                     font=("微软雅黑", 7, "bold"), padx=6, pady=2
                     ).pack(side="left", padx=(0, 8), pady=10)

        info = tk.Frame(head, bg=head_bg)
        info.pack(side="left", fill="x", expand=True, pady=10)
        smy = self._inline(summary) if summary else "详见展开内容"
        tk.Label(info, text=smy, bg=head_bg, fg=self.C_TITLE,
                 font=("微软雅黑", 9, "bold"), anchor="w",
                 wraplength=self.W - 210, justify="left").pack(fill="x")
        if date:
            tk.Label(info, text=date, bg=head_bg, fg=self.C_META,
                     font=("微软雅黑", 7), anchor="w").pack(fill="x")

        arrow_lbl = tk.Label(head, text="", bg=head_bg, fg=self.C_META,
                             font=("Segoe UI", 10))
        arrow_lbl.pack(side="right", padx=(0, 12))

        body = tk.Frame(card, bg=self.C_CARD)
        self._render_body(body, body_lines)

        state = {"expanded": expanded}

        def toggle(_e=None):
            state["expanded"] = not state["expanded"]
            if state["expanded"]:
                body.pack(fill="x", padx=1, pady=(0, 1))
                arrow_lbl.configure(text="▾")
            else:
                body.pack_forget()
                arrow_lbl.configure(text="▸")
            self.update_idletasks()

        for w in (head, chip, info, arrow_lbl):
            w.bind("<Button-1>", toggle)
            try:
                w.configure(cursor="hand2")
            except Exception:
                pass

        if expanded:
            body.pack(fill="x", padx=1, pady=(0, 1))
            arrow_lbl.configure(text="▾")
        else:
            arrow_lbl.configure(text="▸")

        self._cards.append((head, body, state, ver))

    # ---------- 正文渲染 ----------
    def _render_body(self, body, lines):
        """把一个版本分节的行渲染为分级正文块。"""
        in_neg = False
        for raw in lines:
            s = raw.rstrip()
            if not s.strip():
                continue
            if s.startswith("#### "):
                title = self._inline(s[5:])
                in_neg = ("负面" in title)
                fg = self.C_WARN if in_neg else self.C_ACCENT
                wrap = tk.Frame(body, bg=self.C_CARD)
                wrap.pack(fill="x", padx=14, pady=(10, 2))
                tk.Frame(wrap, bg=fg, width=3, height=14).pack(
                    side="left", padx=(0, 7))
                tk.Label(wrap, text=title, bg=self.C_CARD, fg=fg,
                         font=("微软雅黑", 9, "bold"), anchor="nw"
                         ).pack(side="left", anchor="nw")
                continue
            if s.startswith(">"):
                q = self._inline(s.lstrip("> ").strip())
                if q:
                    tk.Label(body, text="　" + q, bg=self.C_CARD, fg=self.C_QUOTE,
                             font=("微软雅黑", 8), anchor="w",
                             wraplength=self.W - 80,
                             justify="left").pack(fill="x", padx=18, pady=2)
                continue
            if s.strip().startswith(("- ", "* ")):
                self._bullet(body, self._inline(s.strip()[2:]), in_neg)
                continue
            plain = self._inline(s)
            if plain:
                tk.Label(body, text=plain, bg=self.C_CARD, fg=self.C_BODY,
                         font=("微软雅黑", 8), anchor="w",
                         wraplength=self.W - 60,
                         justify="left").pack(fill="x", padx=14, pady=2)

    def _bullet(self, body, content, in_neg):
        """渲染一条 bullet：圆点在最左，加粗小标题 + 详情正文上下堆叠在右侧。

        早期版本把标题与详情用 side="left" 并排 pack，详情文本被挤成右侧窄条
        （每行数字），并留下孤立圆点——已改为右侧 Frame 内上下堆叠占满宽度。
        """
        wrap = tk.Frame(body, bg=self.C_CARD)
        wrap.pack(fill="x", padx=14, pady=3)
        dot_fg = self.C_WARN if in_neg else self.C_ACCENT
        dot = tk.Label(wrap, text="●", bg=self.C_CARD, fg=dot_fg,
                       font=("Segoe UI", 7))
        dot.pack(side="left", anchor="nw", padx=(2, 8), pady=2)
        m = re.match(r'^(.+?)：(.+)$', content)
        col = tk.Frame(wrap, bg=self.C_CARD)
        col.pack(side="left", fill="x", expand=True, anchor="nw")
        if m:
            tk.Label(col, text=m.group(1).strip(), bg=self.C_CARD,
                     fg=self.C_TITLE, font=("微软雅黑", 8, "bold"),
                     anchor="w", wraplength=self.W - 110, justify="left"
                     ).pack(fill="x")
            tk.Label(col, text=m.group(2).strip(), bg=self.C_CARD,
                     fg=self.C_BODY, font=("微软雅黑", 8), anchor="w",
                     wraplength=self.W - 110, justify="left"
                     ).pack(fill="x")
        else:
            tk.Label(col, text=content, bg=self.C_CARD, fg=self.C_BODY,
                     font=("微软雅黑", 8), anchor="w", wraplength=self.W - 110,
                     justify="left").pack(fill="x")

    # ---------- 文本加载与关闭 ----------
    def _load_text(self):
        """读 CHANGELOG.md；缺失/异常时回退提示，绝不静默空白。"""
        p = resource_path("CHANGELOG.md")
        if not p:
            return None, "未找到更新记录文件（CHANGELOG.md）"
        try:
            with open(p, "r", encoding="utf-8") as f:
                return f.read(), None
        except Exception as e:
            return None, "更新记录读取失败：%s" % e

    def _on_close(self):
        try:
            self.canvas.unbind_all("<MouseWheel>")
        except Exception:
            pass
        self.app._changelog_win = None
        self.destroy()


# ---------------------------------------------------------------- 单张便签
class Note:
    """单张便签窗口。"""

    def __init__(self, app, s):
        self.app = app
        self.pinned = bool(s.get("pinned", True))
        self.visible = bool(s.get("visible", True))     # 业务真值，不用 winfo_viewable
        self.color_name = s.get("color", "黄色")
        if self.color_name not in COLORS:
            self.color_name = "黄色"
        fam = s.get("font_family", "微软雅黑")
        self.font_family = fam if fam in app.fonts else "微软雅黑"
        try:
            size = int(s.get("font_size", 11))
            self.font_size = size if 6 <= size <= 96 else 11
        except (TypeError, ValueError):
            self.font_size = 11
        self.bold = bool(s.get("bold", False))        # 无选区时的输入态
        self.italic = bool(s.get("italic", False))
        self.underline = bool(s.get("underline", False))
        self._font_cache = {}

        w = tk.Toplevel()
        self.win = w
        w.overrideredirect(True)
        w.attributes("-topmost", self.pinned)
        # 存档几何做范围校验：字段缺失/非法/超出屏幕时回退默认，避免 geometry 抛异常
        try:
            gw, gh = int(s.get("w", DEFAULT_W)), int(s.get("h", DEFAULT_H))
            gx, gy = int(s.get("x", 220)), int(s.get("y", 220))
        except (TypeError, ValueError):
            gw, gh, gx, gy = DEFAULT_W, DEFAULT_H, 220, 220
        gw = max(NOTE_MIN_W, min(gw, 4000))
        gh = max(NOTE_MIN_H, min(gh, 4000))
        vx, vy, vw, vh = virtual_screen_rect()
        # 完全在虚拟桌面外（拔掉副屏/历史异常坐标）才归位；副屏合法坐标保留（03-W02）
        if gx + 100 < vx or gy + 60 < vy or gx > vx + vw - 60 or gy > vy + vh - 40:
            gx, gy = 220, 200
        # 01-H1：加载即播种几何缓存，隐藏便签自动保存不再被重置为默认
        self._geo = (gx, gy, gw, gh)
        w.geometry("%dx%d+%d+%d" % (gw, gh, gx, gy))
        w.minsize(NOTE_MIN_W, NOTE_MIN_H)
        if not self.visible:
            w.withdraw()
        # 注册关闭协议：否则 Alt+F4 / wm close 会绕过 App 直接销毁窗口，
        # 留下"僵尸便签"污染保存与列表刷新（overrideredirect 并未屏蔽 WM_CLOSE）
        w.protocol("WM_DELETE_WINDOW", self.close)

        self._build_ui()
        self._restore(s)
        self._bind_text()

    def alive(self):
        try:
            return bool(self.win.winfo_exists())
        except Exception:
            return False

    # ---------- 取色 ----------
    def _c(self):
        return COLORS[self.color_name]

    # ---------- 构建 UI ----------
    def _build_ui(self):
        for child in self.win.winfo_children():
            child.destroy()
        c = self._c()
        self.win.configure(bg=c["border"])

        inner = tk.Frame(self.win, bg=c["bg"])
        inner.pack(expand=True, fill="both", padx=1, pady=1)

        bar = tk.Frame(inner, bg=c["bar"], height=36)
        bar.pack(fill="x", side="top")
        bar.pack_propagate(False)
        self.bar = bar
        self._mode = None

        tk.Frame(inner, bg=c["border"], height=1).pack(fill="x", side="top")

        # 左区：图钉（可单击切置顶，亦可按住拖动窗口）
        # 指针修正：操作按钮应显示手型 hand2，而非移动四箭头 fleur——
        # 四箭头是"拖动把手"的暗示，会让用户误以为它只能拖不能点（切置顶）。
        # 拖动能力改由 tooltip 告知，不牺牲可发现性。
        self.pin_btn = tk.Label(bar, bg=c["bar"], cursor="hand2",
                                font=("Segoe UI", 9), padx=2)
        self.pin_btn.bind("<ButtonPress-1>", self._press)
        self.pin_btn.bind("<B1-Motion>", self._drag_move)
        self.pin_btn.bind("<ButtonRelease-1>", self._release_pin)
        self._hover(self.pin_btn, c["bar"], c["hover"])
        self._tip(self.pin_btn, "单击切换置顶；按住可拖动窗口")
        self._refresh_pin()

        # 左区：列表
        self.list_btn = tk.Label(bar, text="☰", bg=c["bar"], fg=c["fg"],
                                 cursor="hand2", font=("Segoe UI", 12), padx=4)
        self.list_btn.bind("<ButtonPress-1>", self._press)
        self.list_btn.bind("<B1-Motion>", self._drag_move)
        self.list_btn.bind("<ButtonRelease-1>", self._release_list)
        self._hover(self.list_btn, c["bar"], c["hover"])
        self._tip(self.list_btn, "便签列表 (Ctrl+L)")

        self.title_lbl = tk.Label(bar, text="钉子便签", bg=c["bar"], fg=c["fg"],
                                  font=("微软雅黑", 8))

        bf = ("Segoe UI", 12, "bold")
        self.close_btn = tk.Label(bar, text="✕", bg=c["bar"], fg=c["fg"],
                                  cursor="hand2", font=bf, width=2)
        self.close_btn.bind("<Button-1>", lambda e: self.app.hide(self))
        self._hover(self.close_btn, c["bar"], c["hover"])
        self._tip(self.close_btn, "隐藏便签（内容保留在列表中）")

        self.new_btn = tk.Label(bar, text="＋", bg=c["bar"], fg=c["fg"],
                                cursor="hand2", font=bf, width=2)
        self.new_btn.bind("<Button-1>", lambda e: self.app.spawn())
        self._hover(self.new_btn, c["bar"], c["hover"])
        self._tip(self.new_btn, "新建便签")

        self.sep = tk.Frame(bar, bg=c["fg"], width=1)

        # 格式按钮
        self.fmt_btns = {}
        for tag, label in (("underline", "U"), ("italic", "I"), ("bold", "B")):
            slant = "italic" if tag == "italic" else "roman"
            weight = "bold" if tag == "bold" else "normal"
            b = tk.Label(bar, text=label, bg=c["bar"], fg=c["fg"], cursor="hand2",
                         font=("Segoe UI", 10, weight, slant),
                         width=2, relief="flat", padx=1)
            if tag == "underline":
                f = tkfont.Font(b, b.cget("font"))
                f.configure(underline=True)
                b.configure(font=f)
            b.bind("<Button-1>", lambda e, t=tag: self.toggle(t))
            self._hover(b, c["bar"], c["hover"])
            self._tip(b, {"bold": "加粗 (Ctrl+B)", "italic": "斜体 (Ctrl+I)",
                          "underline": "下划线 (Ctrl+U)"}[tag])
            self.fmt_btns[tag] = b

        # 字号
        self.font_menu = self._menu_btn(
            bar, "%d▾" % self.font_size, ["%dpt" % s for s in FONT_SIZES],
            lambda v: self.set_font_size(int(v[:-2])),
            current=lambda: "%dpt" % self.font_size,
            font=("Segoe UI", 10, "bold"), c=c, min_width=4)
        self._tip(self.font_menu, "字号（当前 %dpt）" % self.font_size)

        # 字体族（第4项：设置字体）
        self.family_menu = self._menu_btn(
            bar, "字体", self.app.fonts,
            lambda v: self.set_font_family(v),
            current=lambda: self.font_family,
            font=("微软雅黑", 8), c=c, pad=3, min_width=6)
        self._tip(self.family_menu, "字体")

        # 颜色
        self.color_menu = self._menu_btn(
            bar, "🎨", list(COLORS.keys()), self.set_color,
            current=lambda: self.color_name, c=c, min_width=4)
        self._tip(self.color_menu, "主题颜色")

        # 溢出菜单（窄布局收纳）
        self.more_btn = tk.Label(bar, text="···", bg=c["bar"], fg=c["fg"],
                                 cursor="hand2", font=("Segoe UI", 11, "bold"), padx=4)
        self.more_btn.bind("<Button-1>", self._overflow_menu)
        self._hover(self.more_btn, c["bar"], c["hover"])
        self._tip(self.more_btn, "更多格式选项")

        self._relayout(self.win.winfo_width())
        self.win.bind("<Configure>", self._on_configure)

        # 标题栏整体可拖动（第2项：任意空白与标签都能拖）
        for w in (bar, self.title_lbl):
            w.bind("<ButtonPress-1>", self._drag_start)
            w.bind("<B1-Motion>", self._drag_move)
            w.bind("<ButtonRelease-1>", self._drag_end)
        # 更新记录入口：标题栏连续三次双击（不与拖动冲突——双击无位移不触发 _drag_move）。
        # _on_title_double_click / show_changelog 定义在 App 上，故绑定到 self.app。
        for w in (bar, self.title_lbl):
            w.bind("<Double-Button-1>", self.app._on_title_double_click, add="+")
        # 提示手势，否则纯隐藏入口不可发现（挂在 bar 空白，不占用按钮）
        self._tip(bar, "双击三次标题栏查看更新记录")

        # 正文
        self.text = tk.Text(inner, bg=c["bg"], fg=c["fg"], insertbackground=c["fg"],
                            relief="flat", wrap="word", padx=12, pady=8,
                            highlightthickness=0, undo=True, autoseparators=True,
                            maxundo=200, spacing1=2, spacing3=2,
                            font=self._base_font(),
                            selectbackground=ACTIVE_BG, selectforeground=ACTIVE_FG,
                            inactiveselectbackground=ACTIVE_BG,
                            exportselection=False)
        self.text.pack(expand=True, fill="both", padx=2, pady=(0, 4))
        # 05-M1：空态占位提示（聚焦即消失）
        # 05-D1 修复：占位色按主题背景分组，保证对比度 ≥4.5:1（旧单一 #8a8a8a 在浅彩底 2.51–3.74 全部 AA 失败）
        self._ph = tk.Label(self.text, text="输入或粘贴内容…\n首行加粗可作为标题",
                            bg=c["bg"], fg=self._placeholder_fg(), font=self._base_font(),
                            anchor="nw", justify="left")
        self._ph.place(x=14, y=10)
        self._ph.bind("<Button-1>", lambda e: self.text.focus_set())
        self.text.bind("<FocusIn>", lambda e: self._update_placeholder(), add="+")
        self.text.bind("<FocusOut>", lambda e: self._update_placeholder(), add="+")
        self._init_tags()
        self.text.configure(font=self._base_font())   # 双保险：确保基准字体生效
        self._refresh_fmt_buttons()   # 必须在 text 创建后调用（此前依赖异常吞没）

        # 缩放手柄
        self.grip = tk.Label(inner, text="◢", bg=c["bg"], fg=c["fg"],
                             cursor="sizing", font=("Segoe UI", 12),
                             width=2, height=1, padx=2, pady=2)
        self.grip.place(relx=1.0, rely=1.0, anchor="se")
        self.grip.bind("<ButtonPress-1>", self._resize_start)
        self.grip.bind("<B1-Motion>", self._resize_move)
        self.grip.bind("<ButtonRelease-1>", self._resize_end)

    # ---------- 文本绑定与格式 tag ----------
    def _bind_text(self):
        t = self.text
        t.bind("<KeyRelease>", self._on_key)
        t.bind("<Button-3>", self._context_menu)
        t.bind("<<Selection>>", lambda e: self._refresh_fmt_buttons())
        t.bind("<ButtonRelease-1>", lambda e: self._refresh_fmt_buttons())
        t.bind("<Control-b>", lambda e: self.toggle("bold"))
        t.bind("<Control-i>", lambda e: self.toggle("italic"))
        t.bind("<Control-u>", lambda e: self.toggle("underline"))
        t.bind("<Control-l>", lambda e: (self.app.toggle_list(), "break")[1])
        # 05-H4：应用级快捷键，键盘用户可新建/隐藏/置顶/菜单
        t.bind("<Control-n>", lambda e: (self.app.spawn(), "break")[1])
        t.bind("<Control-h>", lambda e: (self.app.hide(self), "break")[1])
        t.bind("<Control-p>", lambda e: (self.toggle_pin(), "break")[1])
        t.bind("<Escape>", lambda e: (self._close_dropdown(), "break")[1])
        t.bind("<Return>", self._auto_number)
        t.bind("<Tab>", lambda e: (t.insert("insert", "    "), "break")[1])
        # 05-H4：键盘焦点环（≥3:1），焦点可见
        t.configure(highlightthickness=2, highlightbackground=self._c()["border"],
                    highlightcolor=ACTIVE_BG)

    def _init_tags(self):
        """为 7 种格式组合预建 tag。"""
        for key, name in FMT_TAG.items():
            try:
                self.text.tag_configure(name, font=self._font_for(*key))
            except Exception as e:
                log("配置格式 tag 失败 %s: %r" % (name, e))

    def _font_for(self, b, i, u):
        """带缓存的字体对象：避免每次重建标签都产生新的 Tcl 命名字体。"""
        key = (self.font_family, self.font_size, b, i, u)
        f = self._font_cache.get(key)
        if f is None:
            # 用 self.win 作宿主（而非 self.text）：Text 创建前就要量取基准字体
            f = tkfont.Font(self.win, family=self.font_family, size=self.font_size,
                            weight="bold" if b else "normal",
                            slant="italic" if i else "roman",
                            underline=bool(u))
            self._font_cache[key] = f
        return f

    def _base_font(self):
        """基准字体：只由字体族/字号决定。B/I/U 不再参与基准字体，
        否则会让"无格式"文字也跟着变粗，与 runs 记录的格式自相矛盾。"""
        return self._font_for(0, 0, 0)

    def _reconfigure_tags(self):
        self._font_cache.clear()      # 字体族/字号变了，旧缓存全部失效
        for key, name in FMT_TAG.items():
            self.text.tag_configure(name, font=self._font_for(*key))
        self.text.configure(font=self._base_font())

    # ---------- 选择级格式（第5项核心） ----------
    def _sel_range(self):
        try:
            if not self.text.tag_ranges("sel"):
                return None
            return (self.text.index("sel.first"), self.text.index("sel.last"))
        except Exception:
            return None

    def _sel_format(self):
        """返回选区首字符当前生效的 (b,i,u)，无选区返回输入态。"""
        rng = self._sel_range()
        if not rng:
            return (int(self.bold), int(self.italic), int(self.underline))
        pos = rng[0]
        cur = [0, 0, 0]
        for name in self.text.tag_names(pos):
            if name in TAG_TO_KEY:
                for idx, v in enumerate(TAG_TO_KEY[name]):
                    cur[idx] = v
        return tuple(cur)

    def toggle(self, tag):
        """有选区：仅改选中文本；无选区：切换「输入态」，只影响之后键入的字符。"""
        idx = FMT_IDX[tag]
        rng = self._sel_range()
        if rng:
            self._toggle_bit_in_range(rng[0], rng[1], idx)
        else:
            setattr(self, tag, not getattr(self, tag))
        self._refresh_fmt_buttons()
        self.app.save(0)
        return "break"

    def _toggle_bit_in_range(self, start, end, bit):
        """只翻转 bit 位，其余格式位逐段保留。
        避免 Ctrl+A 后点一次 Ctrl+B 把全文斜体/下划线一起清掉。"""
        segs = self._segments(start, end)
        # 判定这次是"加"还是"去"：看选区首字符该 bit 的状态
        base = [0, 0, 0]
        for name in self.text.tag_names(start):
            if name in TAG_TO_KEY:
                for j, v in enumerate(TAG_TO_KEY[name]):
                    base[j] = v
        target = 0 if base[bit] else 1

        for name in TAG_TO_KEY:
            self.text.tag_remove(name, start, end)
        for (s, e, old) in segs:
            new = list(old)
            new[bit] = target
            new = tuple(new)
            if any(new) and new in FMT_TAG:
                try:
                    self.text.tag_add(FMT_TAG[new], s, e)
                except Exception as e2:
                    log("应用格式失败 %r: %r" % (new, e2))

    def _segments(self, start, end):
        """把 [start,end) 按现有格式边界切成若干 (起, 止, (b,i,u)) 段。"""
        bounds = set()
        for name in TAG_TO_KEY:
            rs = self.text.tag_ranges(name)
            for i in range(0, len(rs), 2):
                for p in (str(rs[i]), str(rs[i + 1])):
                    if self.text.compare(p, ">", start) and self.text.compare(p, "<", end):
                        bounds.add(p)
        pts = [start] + sorted(bounds, key=self._pos_key) + [end]
        out = []
        for i in range(len(pts) - 1):
            a, b = pts[i], pts[i + 1]
            if self.text.compare(a, ">=", b):
                continue
            cur = [0, 0, 0]
            for name in self.text.tag_names(a):
                if name in TAG_TO_KEY:
                    for j, v in enumerate(TAG_TO_KEY[name]):
                        cur[j] = v
            out.append((a, b, tuple(cur)))
        return out

    @staticmethod
    def _pos_key(pos):
        line, col = pos.split(".")
        return (int(line), int(col))

    def set_font_size(self, size):
        self.font_size = size
        self._reconfigure_tags()   # 全局字号：基准字体 + 全部格式 tag 同步
        self._refresh_fmt_buttons()
        try:
            self.font_menu.config(text="%d▾" % size)   # 05-M3：按钮显示当前字号
        except Exception:
            pass
        self.app.save(0)

    def set_font_family(self, family):
        self.font_family = family
        self._reconfigure_tags()
        self.app.save(0)

    def _refresh_fmt_buttons(self):
        c = self._c()
        cur = self._sel_format()
        order = {"bold": 0, "italic": 1, "underline": 2}
        for tag, b in self.fmt_btns.items():
            on = cur[order[tag]]
            b.config(bg=ACTIVE_BG if on else c["bar"],
                     fg=ACTIVE_FG if on else c["fg"])

    def _on_key(self, event):
        """输入后校正刚键入字符的格式。

        权威来源是「输入态」(self.bold/italic/underline)，而不是前一个字符：
        选中一段后继续打字、行尾继续打字、IME 上屏，前字符继承都会断，
        所以这里直接按输入态覆写刚插入的区间。"""
        try:
            ch = getattr(event, "char", "") or ""
            if ch and ch.isprintable() and not self.text.tag_ranges("sel"):
                key = (int(self.bold), int(self.italic), int(self.underline))
                for name in TAG_TO_KEY:
                    self.text.tag_remove(name, "insert-1c", "insert")
                if any(key) and key in FMT_TAG:
                    self.text.tag_add(FMT_TAG[key], "insert-1c", "insert")
        except Exception as e:
            log("输入格式校正失败: %r" % (e,))
        self._update_placeholder()
        self._update_title()
        self.app.save()
        self.app.refresh_list_throttled()

    def _update_placeholder(self):
        try:
            empty = not self.text.get("1.0", "end-1c").strip()
            focused = self.text is self.win.focus_get()
            if empty and not focused:
                self._ph.place(x=14, y=10)
            else:
                self._ph.place_forget()
        except Exception:
            pass

    def _update_title(self):
        # 05-M4：标题栏中部显示首行（便签身份），而非恒定应用名
        try:
            first = self.text.get("1.0", "1.0 lineend").strip()
            self.title_lbl.config(text=(first[:12] + "…") if len(first) > 12
                                  else (first or "钉子便签"))
        except Exception:
            pass

    def _placeholder_fg(self):
        """05-D1 修复：按主题背景计算对比度，返回 ≥4.5:1 的占位前景色。
        浅色主题（黄/绿/蓝/粉）用深灰 #595959（≈7:1），深色主题用浅灰 #b0b6bf（≈6:1）。
        旧单一 #8a8a8a 在浅彩底上仅 2.51–3.74，五主题全部 AA 失败。"""
        bg = self._c()["bg"]
        # 简单判定：深色主题 bg 亮度 < 128，用浅灰；浅色主题用深灰
        try:
            r, g, b = int(bg[1:3], 16), int(bg[3:5], 16), int(bg[5:7], 16)
            luma = 0.299 * r + 0.587 * g + 0.114 * b
            return "#b0b6bf" if luma < 128 else "#595959"
        except Exception:
            return "#595959"   # 解析失败时默认用深灰（多数主题为浅色）

    # ---------- 自动编号（沿用） ----------
    def _auto_number(self, event):
        try:
            idx = self.text.index("insert linestart")
            line = self.text.get(idx, "insert lineend")
        except Exception:
            return None
        # 半角点号后必须跟空白（排除 "1.5米"），中文顿号/括号可直接跟内容
        m = re.match(r"^(\s*)([\(（]?)(\d+|[一二三四五六七八九十]+)([\.\、\)）])\s*", line)
        if not m:
            return None
        # 数字 + 半角句点：若后面紧跟数字（1.5），不视为列表
        if m.group(4) == "." and m.group(3).isdigit():
            nxt = line[m.end():m.end() + 1]
            if nxt.isdigit():
                return None
        indent, bracket, token, sep = m.group(1), m.group(2), m.group(3), m.group(4)
        rest = line[m.end():]

        if not rest.strip():
            self.text.delete(idx, "insert lineend")
            return "break"   # 已自行处理，阻止默认换行插入空行

        closing = ")" if bracket == "(" else ("）" if bracket == "（" else sep)
        self.text.insert("insert", "\n%s%s%s%s " % (indent, bracket, next_num(token), closing))
        return "break"

    # ---------- 右键菜单（第3项） ----------
    def _context_menu(self, event):
        t = self.text
        # 右键先把插入点移到点击处，否则"粘贴"会插到几十行外的旧光标位置
        try:
            t.mark_set("insert", "@%d,%d" % (event.x, event.y))
        except Exception:
            pass
        has_sel = bool(t.tag_ranges("sel"))

        # 02-D04：菜单编辑路径不产生 KeyRelease，须显式触发保存，否则崩溃窗口内丢失
        def ed(fn):
            def wrapper():
                fn()
                self.app.save(0)
            return wrapper

        items = [
            ("撤销  Ctrl+Z", ed(lambda: t.event_generate("<<Undo>>"))),
            ("重做  Ctrl+Y", ed(lambda: t.event_generate("<<Redo>>"))),
            (None, None),
            # 05-D1 修复：三元组格式 (label, callback, disabled)，避免旧写法把三元组
            # 当成回调嵌套导致 len(item)==2 → disabled 恒 False → 点击 TypeError
            ("剪切  Ctrl+X", ed(lambda: t.event_generate("<<Cut>>")), not has_sel),
            ("复制  Ctrl+C", ed(lambda: t.event_generate("<<Copy>>")), not has_sel),
            ("粘贴  Ctrl+V", ed(lambda: t.event_generate("<<Paste>>"))),
            ("删除  Del", ed(lambda: t.delete("sel.first", "sel.last")), not has_sel),
            (None, None),
            ("全选  Ctrl+A", lambda: t.tag_add("sel", "1.0", "end-1c")),
            (None, None),
            ("—— 便签颜色 ——", None),
        ]
        for name in COLORS:
            mark = " ●" if name == self.color_name else ""
            items.append(("    " + name + mark,
                          (lambda v=name: (self.set_color(v), self.app.save(0)))))
        items.extend([
            (None, None),
            ("便签列表", self.app.toggle_list),
            ("新建便签", self.app.spawn),
            (None, None),
            ("隐藏此便签", lambda: self.app.hide(self)),
        ])
        self._show_dropdown(items, event, min_w=190)
        return "break"

    @staticmethod
    def _alive_widget(w):
        try:
            return bool(w.winfo_exists())
        except Exception:
            return False

    # ---------- 工具：hover / tooltip / 下拉菜单 ----------
    def _hover(self, widget, base_bg, hover_bg):
        """悬停变色；处于激活态（ACTIVE_BG）的按钮不覆盖其底色。"""
        def enter(_):
            if widget.cget("bg") != ACTIVE_BG:
                widget.config(bg=hover_bg)

        def leave(_):
            if widget.cget("bg") != ACTIVE_BG:
                widget.config(bg=base_bg)

        widget.bind("<Enter>", enter, add="+")
        widget.bind("<Leave>", leave, add="+")

    def _tip(self, widget, text):
        """轻量 tooltip：弥补纯图标无文字标签。"""
        state = {"win": None}

        def show(_):
            if state["win"]:
                return
            x = widget.winfo_rootx() + 4
            y = widget.winfo_rooty() + widget.winfo_height() + 6
            w = tk.Toplevel(self.win)
            w.wm_overrideredirect(True)
            w.attributes("-topmost", True)
            w.geometry("+%d+%d" % (x, y))
            c = self._c()
            tk.Label(w, text=text, bg=c["bar"], fg=c["fg"],
                     font=("微软雅黑", 8), padx=6, pady=3,
                     highlightthickness=1, highlightbackground=c["border"]).pack()
            state["win"] = w

        def hide(_):
            if state["win"]:
                try:
                    state["win"].destroy()
                finally:
                    state["win"] = None

        widget.bind("<Enter>", show, add="+")
        widget.bind("<Leave>", hide, add="+")
        widget.bind("<Button-1>", hide, add="+")

    def _close_dropdown(self):
        d = getattr(self, "_dropdown", None)
        if d is not None:
            fn = getattr(self, "_dropdown_close", None)
            if fn:
                try:
                    fn()
                except Exception:
                    pass
            else:
                try:
                    d.destroy()
                except Exception:
                    pass
            self._dropdown = None

    def _show_dropdown(self, items, event, min_w=120):
        """自绘下拉面板（Toplevel 实现）。

        不使用 tk.Menu / tk_popup：本程序的便签窗口是 overrideredirect、
        root 长期处于 withdraw 状态，这种形态下 tk_popup 在 Windows 上
        不会进入模态事件循环（实测 0.0005 秒即返回），菜单随即失效或
        无法接收点击 —— 正是「菜单看得见、点了没反应」的根因。
        自绘 Toplevel 能完全掌控生命周期与点击响应。

        items: (文本, 回调) 或 (文本, 回调, 置灰)；文本为 None 表示分隔线；
               回调为 None 表示仅作标题（无动作）；置灰=True 显示为禁用灰项。
        01-M7：点击外部/Esc 关闭；05-H1：限高+内部滚动；03-W03：虚拟桌面避让。
        """
        self._close_dropdown()
        c = self._c()
        top = tk.Toplevel(self.win)
        top.overrideredirect(True)
        top.attributes("-topmost", True)
        top.configure(bg=c["border"])

        body = tk.Frame(top, bg=c["bar"])
        body.pack(fill="both", expand=True, padx=1, pady=1)

        # 内部滚动容器：内容超高时出滚动条，保证所有项可达（05-H1）
        canvas = tk.Canvas(body, bg=c["bar"], highlightthickness=0, bd=0)
        vsb = tk.Scrollbar(body, orient="vertical", command=canvas.yview)
        inner = tk.Frame(canvas, bg=c["bar"])
        inner_id = canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=vsb.set)
        nav = []   # (row, pick) 可键盘导航项

        def close(_e=None):
            try:
                canvas.unbind_all("<MouseWheel>")
                top.unbind_all("<Button-1>")
            except Exception:
                pass
            try:
                top.destroy()
            except Exception:
                pass
            if getattr(self, "_dropdown", None) is top:
                self._dropdown = None

        for item in items:
            disabled = False
            if len(item) == 3:
                label, cb, disabled = item
            else:
                label, cb = item
            if label is None:
                tk.Frame(inner, bg=c["border"], height=1).pack(fill="x", pady=3)
                continue
            fg = "#8a8a8a" if disabled else c["fg"]
            row = tk.Label(inner, text=label, bg=c["bar"], fg=fg,
                           font=("微软雅黑", 9), anchor="w", padx=10, pady=4)
            row.pack(fill="x")
            if disabled or cb is None:
                continue   # 置灰/标题项不绑定点击
            def pick(_e, f=cb):
                close()
                if f is not None:
                    try:
                        f()
                    except Exception as ex:
                        log("菜单项执行失败: %r" % (ex,))
            row.bind("<Button-1>", pick)
            row.bind("<Enter>", lambda e, r=row: r.config(bg=c["hover"]))
            row.bind("<Leave>", lambda e, r=row: r.config(bg=c["bar"]))
            nav.append((row, pick))

        inner.update_idletasks()
        req_h = inner.winfo_reqheight()
        req_w = inner.winfo_reqwidth()
        vx, vy, vw, vh = virtual_screen_rect()
        max_h = vh - 24                      # 限高：不超过虚拟桌面工作区
        h = min(req_h, max_h)
        need_scroll = req_h > max_h
        if need_scroll:
            vsb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        canvas.configure(scrollregion=(0, 0, req_w, req_h))
        canvas.itemconfigure(inner_id, width=max(req_w, min_w - 2))
        # 滚轮支持
        def _wheel(e):
            canvas.yview_scroll(int(-1 * (e.delta / 120)), "units")
        canvas.bind_all("<MouseWheel>", _wheel)

        w = max(min_w, req_w + (16 if need_scroll else 0)) + 2
        x, y = event.x_root, event.y_root
        if x + w > vx + vw - 4:
            x = max(vx + 4, vx + vw - w - 4)
        if y + h > vy + vh - 4:
            y = max(vy + 4, y - h - 4)       # 向上翻转，保证底部项可达
        top.geometry("%dx%d+%d+%d" % (w, h + 2, x, y))

        # 01-M7：Esc 与点击外部关闭（面板内不关闭；便签/桌面/它窗点击均关闭）
        top.bind("<Escape>", close)
        def _toplevel(w):
            try:
                return w.winfo_toplevel()
            except Exception:
                return None
        def _outside(e):
            tl = _toplevel(e.widget)
            if tl is top:
                return                      # 面板内点击不关闭
            close()
        top.bind_all("<Button-1>", _outside, add="+")
        # 05-H4：方向键移动高亮、Enter 触发、Esc 关闭（键盘可达）
        state = {"idx": -1}
        def _hl(i):
            for j, (r, _f) in enumerate(nav):
                r.config(bg=c["hover"] if j == i else c["bar"])
            if 0 <= i < len(nav):
                canvas.yview_moveto(max(0.0, (nav[i][0].winfo_y() - 4) /
                                        max(1, req_h)))
        def _key(e):
            if not nav:
                return
            if e.keysym in ("Down", "Up"):
                d = 1 if e.keysym == "Down" else -1
                state["idx"] = (state["idx"] + d) % len(nav)
                _hl(state["idx"])
                return "break"
            if e.keysym in ("Return", "space"):
                if 0 <= state["idx"] < len(nav):
                    nav[state["idx"]][1](None)
                return "break"
        top.bind("<Down>", _key)
        top.bind("<Up>", _key)
        top.bind("<Return>", _key)
        top.bind("<space>", _key)
        top.focus_set()
        self._dropdown = top
        self._dropdown_close = close
        return top

    def _menu_btn(self, parent, icon, options, on_pick, current,
                  font=("Segoe UI", 11), c=None, pad=4, min_width=None):
        """下拉按钮：点击后弹出「自绘」选项面板（不用 tk.Menu）。

        05-U5 修复：min_width 确保按钮在标题过长挤压时仍分配到可用宽度，
        不再被 pack 裁到 width=1（🎨 仅剩边框无法点击）。
        """
        c = c or self._c()
        lbl = tk.Label(parent, text=icon, bg=c["bar"], fg=c["fg"],
                       cursor="hand2", font=font, padx=pad + 3, pady=4)
        if min_width is not None:
            lbl.configure(width=min_width)
        self._hover(lbl, c["bar"], c["hover"])

        def popup(event):
            items = []
            for opt in options:
                mark = " ●" if opt == current() else ""
                items.append((opt + mark,
                              (lambda o=opt: (on_pick(o), self.app.save(0)))))
            self._show_dropdown(items, event, min_w=140)
            return "break"

        lbl.bind("<Button-1>", popup)
        return lbl

    # ---------- 响应式标题栏 ----------
    def _on_configure(self, event):
        if event.widget is self.win:
            self._relayout(event.width)

    def _relayout(self, width):
        mode = "wide" if width >= WIDE_BAR_MIN else "compact"
        if mode == self._mode:
            return
        self._mode = mode
        widgets = [self.pin_btn, self.list_btn, self.title_lbl, self.sep,
                   self.close_btn, self.new_btn, self.more_btn, self.font_menu,
                   self.family_menu, self.color_menu] + list(self.fmt_btns.values())
        for w in widgets:
            w.pack_forget()

        self.pin_btn.pack(side="left", padx=(8, 2), pady=4)
        self.list_btn.pack(side="left", padx=2, pady=4)
        self.close_btn.pack(side="right", padx=(2, 6), pady=4)
        self.new_btn.pack(side="right", padx=1, pady=4)

        if mode == "wide":
            self.title_lbl.pack(side="left", padx=8)
            # 05-U5 修复：反转右侧 pack 顺序——功能键（颜色/字体/字号）先 pack 靠安全侧，
            # 装饰性格式键后 pack，空间不足时先裁格式键而非把🎨挤到 width=1 无法点击。
            self.color_menu.pack(side="right", padx=1, pady=4)
            self.family_menu.pack(side="right", padx=1, pady=4)
            self.font_menu.pack(side="right", padx=1, pady=4)
            self.sep.pack(side="right", fill="y", padx=5, pady=8)
            for tag in ("underline", "italic", "bold"):
                self.fmt_btns[tag].pack(side="right", padx=1, pady=4)
        else:
            self.more_btn.pack(side="right", padx=1, pady=4)
        self._refresh_pin()

    def _overflow_menu(self, event):
        cur = self._sel_format()
        items = []
        for i, (tag, label) in enumerate((("bold", "加粗"), ("italic", "斜体"),
                                          ("underline", "下划线"))):
            items.append((("✓ " if cur[i] else "    ") + label,
                          (lambda t=tag: self.toggle(t))))
        items.append((None, None))

        # 字号
        items.append((("—— 字号（当前 %dpt）——" % self.font_size), None))
        for s in FONT_SIZES:
            mark = " ●" if s == self.font_size else ""
            items.append(("    %dpt%s" % (s, mark),
                          (lambda v=s: self.set_font_size(v))))
        items.append((None, None))

        # 字体
        items.append(("—— 字体（当前 %s）——" % self.font_family, None))
        for fam in self.app.fonts:
            mark = " ●" if fam == self.font_family else ""
            items.append(("    " + fam + mark,
                          (lambda v=fam: self.set_font_family(v))))
        items.append((None, None))

        # 便签颜色
        items.append(("—— 便签颜色 ——", None))
        for name in COLORS:
            mark = " ●" if name == self.color_name else ""
            items.append(("    " + name + mark,
                          (lambda v=name: self.set_color(v))))

        self._show_dropdown(items, event, min_w=170)
        return "break"

    # ---------- 状态刷新 ----------
    def _refresh_pin(self):
        c = self._c()
        if self._mode == "compact":
            self.pin_btn.config(text="📌" if self.pinned else "📍", fg=c["fg"],
                                font=("Segoe UI", 11, "bold" if self.pinned else "normal"))
        else:
            self.pin_btn.config(
                text="📌 已置顶" if self.pinned else "📍 未置顶", fg=c["fg"],
                font=("Segoe UI", 9, "bold" if self.pinned else "normal"))

    # ---------- 拖动 / 置顶 ----------
    def _press(self, event):
        """按下：记录窗口偏移与起点。有阈值 → 可用于同时承载单击、拖动的控件。"""
        self._dx = event.x_root - self.win.winfo_x()
        self._dy = event.y_root - self.win.winfo_y()
        self._press_xy = (event.x_root, event.y_root)
        self._moved = False

    def _drag_start(self, event):
        """标题栏空白：按下即跟手，无阈值。"""
        self._dx = event.x_root - self.win.winfo_x()
        self._dy = event.y_root - self.win.winfo_y()
        self._press_xy = None
        self._moved = False

    def _drag_move(self, event):
        if self._press_xy is not None and not self._moved:
            if abs(event.x_root - self._press_xy[0]) < 3 and \
               abs(event.y_root - self._press_xy[1]) < 3:
                return          # 抖动容差，避免单击被误判成拖动
            self._moved = True
        if not hasattr(self, "_dx"):
            return
        nx, ny = event.x_root - self._dx, event.y_root - self._dy
        self.win.geometry("+%d+%d" % (nx, ny))
        # 01-M2：拖动即更新几何缓存，隐藏/崩溃不丢位置
        g = self._geo
        self._geo = (nx, ny, g[2], g[3])

    def _drag_end(self, event):
        if getattr(self, "_moved", False):
            self.app.save(0)

    def _release_pin(self, event):
        """图钉松手：未拖动才算「单击」→ 切换置顶。"""
        if not getattr(self, "_moved", False):
            self.toggle_pin()
        else:
            self.app.save(0)
        self._press_xy = None
        self._moved = False

    def _release_list(self, event):
        """列表按钮松手：未拖动才打开列表（拖动时不应误触）。"""
        if not getattr(self, "_moved", False):
            self.app.toggle_list()
        else:
            self.app.save(0)
        self._press_xy = None
        self._moved = False

    def toggle_pin(self, event=None):
        self.pinned = not self.pinned
        self.win.attributes("-topmost", self.pinned)
        self._refresh_pin()
        self.app.save(0)

    def set_color(self, name):
        """换主题色：重建 UI 时必须完整保留正文、富文本格式、光标与滚动位置。"""
        if name == self.color_name:
            return
        runs = self._dump_runs()          # 关键：先快照格式，否则重建后全丢
        text = self.text.get("1.0", "end-1c")
        cursor = self.text.index("insert")
        sel = self._sel_range()
        yview = self.text.yview()[0]
        self.color_name = name
        self._build_ui()
        self.text.insert("1.0", text)
        self._pending_runs = runs
        self._restore_tags()
        self._bind_text()
        try:
            self.text.mark_set("insert", cursor)
            if sel:
                self.text.tag_add("sel", sel[0], sel[1])
            self.text.yview_moveto(yview)
        except Exception as e:
            log("换色恢复光标/选区/滚动失败: %r" % (e,))
        self.text.edit_reset()
        self._refresh_fmt_buttons()
        # 05-D1 修复：重建后必须重跑占位判断，否则 _ph 默认 place 会叠印非空正文
        self._update_placeholder()
        self.app.save(0)

    def _resize_start(self, event):
        self._rx, self._ry = event.x_root, event.y_root
        self._rw, self._rh = self.win.winfo_width(), self.win.winfo_height()

    def _resize_move(self, event):
        nw = max(NOTE_MIN_W, self._rw + event.x_root - self._rx)
        nh = max(NOTE_MIN_H, self._rh + event.y_root - self._ry)
        self.win.geometry("%dx%d" % (nw, nh))
        g = self._geo
        self._geo = (g[0], g[1], nw, nh)   # 01-M2：缩放即更新缓存

    def _resize_end(self, event):
        self.app.save(0)

    def close(self):
        self.app.hide(self)

    def preview_text(self):
        """列表中只取首行前 30 字做预览：不做全文 get，避免长文拖慢刷新。"""
        try:
            return self.text.get("1.0", "1.0 + 30c").replace("\n", " ").strip()
        except Exception:
            return ""

    # ---------- 序列化 ----------
    def state(self):
        # 几何优先取 winfo；窗口未映射时（隐藏便签）winfo 返回 0/1，回退到缓存值
        try:
            mapped = bool(self.win.winfo_ismapped())
        except Exception:
            mapped = False
        if mapped:
            geo = (self.win.winfo_x(), self.win.winfo_y(),
                   self.win.winfo_width(), self.win.winfo_height())
            self._geo = geo
        else:
            geo = getattr(self, "_geo", None) or (220, 200, DEFAULT_W, DEFAULT_H)
        return {
            "text": self.text.get("1.0", "end-1c"),
            "runs": self._dump_runs(),
            "color": self.color_name,
            "pinned": self.pinned,
            "font_family": self.font_family,
            "font_size": self.font_size,
            "bold": self.bold, "italic": self.italic, "underline": self.underline,
            "x": geo[0], "y": geo[1], "w": geo[2], "h": geo[3],
            "visible": self.visible,
        }

    def _dump_runs(self):
        """导出格式区间：(start, end, "b,i,u")。"""
        out = []
        for name, key in TAG_TO_KEY.items():
            try:
                ranges = self.text.tag_ranges(name)
            except Exception as e:
                log("导出格式 tag 失败 %s: %r" % (name, e))
                continue
            for i in range(0, len(ranges), 2):
                out.append([str(ranges[i]), str(ranges[i + 1]), "%d%d%d" % key])
        return out

    def _restore_tags(self):
        runs = getattr(self, "_pending_runs", None)
        if not runs:
            return
        for start, end, bits in runs:
            try:
                self.text.tag_add("fmt%s" % bits, start, end)
            except Exception as e:
                log("恢复格式 tag 失败 %s[%s:%s]: %r" % (bits, start, end, e))
        self._pending_runs = None

    def _restore(self, s):
        """恢复正文与全部格式（须在 _bind_text 前调用）。"""
        self.text.delete("1.0", "end")
        self.text.insert("1.0", s.get("text", ""))
        self._pending_runs = s.get("runs") or []
        self._restore_tags()
        self.text.edit_reset()
        self._update_placeholder()
        self._update_title()

    @staticmethod
    def default_state():
        return {"text": "", "color": "黄色", "pinned": True,
                "font_family": "微软雅黑", "font_size": 11,
                "x": 220, "y": 220}


if __name__ == "__main__":
    _got = acquire_single_instance()
    log("启动检查：单实例锁 = %r" % (_got,))
    if not _got:
        # 已有实例在跑：提示并退出，避免两个进程互相覆盖 notes_data.json
        log("检测到已有实例，本次退出")
        try:
            import tkinter.messagebox as mb
            root = tk.Tk()
            root.withdraw()
            mb.showinfo("钉子便签",
                        "便签已经在运行中。\n\n"
                        "为避免两个程序互相覆盖便签数据，本次启动将退出。\n"
                        "请查看桌面或任务栏中已有的便签窗口。")
            root.destroy()
        except Exception as e:
            log("提示框失败: %r" % (e,))
        focus_existing_instance()
        sys.exit(3)          # 用非 0 退出码区分"被互斥锁拦截"与"正常退出"

    # ---- 字体自检：PINNOTES_FONT_SELFTEST=1 时运行一次并退出 ----
    # 用于在【打包后的 exe 环境】里验证字体/字号是否真正生效（源码环境测不出差异）
    if os.environ.get("PINNOTES_FONT_SELFTEST"):
        # 01-H2：自检强制隔离数据源，绝不加载/写回用户真实存档
        import tempfile
        _iso = tempfile.mkdtemp(prefix="pinnotes_selftest_")
        DATA_FILE = os.path.join(_iso, "notes_data.json")
        LOG_FILE = os.path.join(_iso, "notes_error.log")
        with open(DATA_FILE, "w", encoding="utf-8") as _f:
            json.dump([Note.default_state()], _f, ensure_ascii=False)
        _fails = []
        try:
            _app = App()
            _n = _app.notes[0]
            _n.win.deiconify()          # 自检须映射窗口，否则按钮 rootx=0 点击落空
            _app.root.update()
            _n.win.update()
            _app.root.update_idletasks()

            def _report(tag):
                try:
                    import tkinter.font as _tf
                    wf = _tf.Font(font=_n.text.cget("font"))
                    line = "%-14s widget: family=%s size=%s | font_family=%s font_size=%s" % (
                        tag, wf.actual("family"), wf.actual("size"),
                        _n.font_family, _n.font_size)
                    # 逐个格式 tag 的字体
                    for _k, _name in list(FMT_TAG.items())[:2]:
                        try:
                            _t = _tf.Font(font=_n.text.tag_cget(_name, "font"))
                            line += " | tag%s=%s/%s" % (_name[-3:], _t.actual("family"), _t.actual("size"))
                        except Exception as _e:
                            line += " | tag%s=ERR:%r" % (_name[-3:], _e)
                    log(line)
                except Exception as _e:
                    log("%s 读取失败: %r" % (tag, _e))

            log("=== 字体自检开始 ===")
            log("可用字体数: %d -> %s" % (len(_app.fonts), _app.fonts))
            _report("初始")

            for _fam in ("宋体", "楷体"):
                if _fam not in _app.fonts:
                    log("跳过 %s（不可用）" % _fam)
                    continue
                try:
                    _n.set_font_family(_fam)
                    _app.root.update()
                    _report("切%s" % _fam)
                except Exception as _e:
                    log("set_font_family(%s) 异常: %r" % (_fam, _e))

            for _sz in (20, 28):
                try:
                    _n.set_font_size(_sz)
                    _app.root.update()
                    _report("字号%d" % _sz)
                except Exception as _e:
                    log("set_font_size(%d) 异常: %r" % (_sz, _e))

            # 关键：验证「带格式 tag 的文本」是否会跟随变化
            try:
                _n.text.tag_add(FMT_TAG[(1, 0, 0)], "1.0", "end")
                _n.set_font_family("黑体")
                _app.root.update()
                import tkinter.font as _tf2
                _tf3 = _tf2.Font(font=_n.text.tag_cget(FMT_TAG[(1, 0, 0)], "font"))
                log("全文本加粗后切黑体 -> fmt100 family=%s size=%s" % (
                    _tf3.actual("family"), _tf3.actual("size")))
            except Exception as _e:
                log("格式 tag 跟随测试异常: %r" % (_e,))

            log("=== 字体自检结束 ===")

            # ---- 下拉链路自检：完整走一遍 点击按钮 → 面板出现 → 点选项 → 生效 ----
            try:
                log("=== 下拉链路自检 ===")
                # 充分泵事件循环，确保标题栏按钮完成映射（否则 rootx=0 点击落空）
                for _ in range(10):
                    _app.root.update()
                    _n.win.update()
                    time.sleep(0.03)

                class _Ev(object):
                    pass

                def _open_and_pick(menu_widget, keyword, label_text):
                    """打开下拉并点选含 keyword 的项，返回 (面板是否出现, 选项文本, 是否命中)"""
                    ev = _Ev()
                    ev.x_root = menu_widget.winfo_rootx() + 5
                    ev.y_root = menu_widget.winfo_rooty() + 15
                    menu_widget.event_generate("<Button-1>", x=3, y=3,
                                               rootx=ev.x_root, rooty=ev.y_root)
                    _app.root.update()
                    dd = getattr(_n, "_dropdown", None)
                    appeared = bool(dd and dd.winfo_exists())
                    if not appeared:
                        log("%s: 面板未出现 -> FAIL" % label_text)
                        return False, None, False

                    rows = []

                    def _walk(w):
                        for ch in w.winfo_children():
                            if isinstance(ch, tk.Label) and ch.cget("text"):
                                rows.append(ch)
                            _walk(ch)

                    _walk(dd)
                    texts = [r.cget("text") for r in rows]
                    tgt = next((r for r in rows if keyword in r.cget("text")), None)
                    if tgt is None:
                        log("%s: 面板项=%r 未找到 %r -> FAIL" % (label_text, texts[:6], keyword))
                        return True, None, False

                    # 关键：先把文本取出来。点击会触发 destroy，之后 cget 会抛
                    # TclError: invalid command name（控件已销毁）
                    target_text = tgt.cget("text")
                    tx = tgt.winfo_rootx() + 5
                    ty = tgt.winfo_rooty() + 5
                    hit = _n.win.winfo_containing(tx, ty)
                    hit_ok = (hit is tgt)
                    tgt.event_generate("<Button-1>", x=5, y=5, rootx=tx, rooty=ty)
                    _app.root.update()
                    _n.win.update()
                    log("%s: 面板项数=%d 目标=%r 命中=%s" % (
                        label_text, len(rows), target_text,
                        "OK" if hit_ok else "被拦截:%r" % (hit,)))
                    return True, target_text, hit_ok

                # 颜色：必须选一个与当前不同的颜色，否则 set_color 会因“未变化”直接返回
                _before = _n.color_name
                _pick_name = next((c for c in COLORS if c != _before), None)
                _ok, _picked, _hit = _open_and_pick(_n.color_menu, _pick_name, "颜色下拉")
                _r = _n.color_name != _before
                log("颜色: %s -> %s（目标=%s）| 面板=%s 命中=%s | 结果=%s" % (
                    _before, _n.color_name, _pick_name, _ok, _hit,
                    "PASS" if _r else "FAIL"))
                if not (_r and _hit):
                    _fails.append("color")

                # 字体
                _before = _n.font_family
                _ok, _picked, _hit = _open_and_pick(_n.family_menu, "宋体", "字体下拉")
                _r = _n.font_family != _before
                log("字体: %s -> %s | 面板=%s 命中=%s | 结果=%s" % (
                    _before, _n.font_family, _ok, _hit,
                    "PASS" if _r else "FAIL"))
                if not (_r and _hit):
                    _fails.append("family")

                # 字号
                _before = _n.font_size
                _ok, _picked, _hit = _open_and_pick(_n.font_menu, "18pt", "字号下拉")
                _r = _n.font_size != _before
                log("字号: %s -> %s | 面板=%s 命中=%s | 结果=%s" % (
                    _before, _n.font_size, _ok, _hit,
                    "PASS" if _r else "FAIL"))
                if not (_r and _hit):
                    _fails.append("size")

                log("=== 下拉链路自检结束 ===")
            except Exception as _e:
                import traceback as _tb
                log("下拉链路自检异常: %r\n%s" % (_e, _tb.format_exc()))
                _fails.append("dropdown-crash")

            # ---- 更新记录入口自检：验证打包版能经 _MEIPASS 定位 CHANGELOG.md 并弹出 ----
            # 注：Tcl/Tk 不允许合成 <Double-Button-1>（Double modifier not allowed），
            # 故自检直接调用 App._on_title_double_click() 处理器三次（等同真实三连双击的回调路径）。
            try:
                log("=== 更新记录入口自检 ===")
                _cl_path = resource_path("CHANGELOG.md")
                _cl_found = _cl_path is not None and os.path.exists(_cl_path)
                log("CHANGELOG.md 定位: %s -> %s" % (_cl_path, _cl_found))
                if not _cl_found:
                    _fails.append("changelog-missing")
                _app._dbl_times = []
                for _ in range(3):
                    _app._on_title_double_click()
                    _app.root.update()
                for _ in range(8):
                    _app.root.update(); time.sleep(0.02)
                _cw = getattr(_app, "_changelog_win", None)
                _opened = bool(_cw and _cw.winfo_exists())
                # 新版卡片式 UI：遍历画布内所有 Label 收集文本，统计卡片数
                _texts = []
                _card_cnt = len(getattr(_cw, "_cards", [])) if _opened else 0
                if _opened:
                    def _collect(w):
                        for c in w.winfo_children():
                            if isinstance(c, tk.Label):
                                _texts.append(str(c.cget("text")))
                            _collect(c)
                    _collect(_cw.inner)
                _all = "\n".join(_texts)
                _chars = len(_all)
                _has_ver = ("v%s" % APP_VERSION) in _all
                # 当前版本卡片默认展开（state["expanded"]=True），其余折叠
                _cur_expanded = any(
                    st["expanded"] and ver == ("v%s" % APP_VERSION)
                    for (_h, _b, st, ver) in getattr(_cw, "_cards", [])) if _opened else False
                log("更新记录: 弹出=%s 卡片=%d 字符=%d 含版本=%s 当前版展开=%s | 结果=%s" % (
                    _opened, _card_cnt, _chars, _has_ver, _cur_expanded,
                    "PASS" if (_opened and _card_cnt >= 3 and _chars > 1000
                               and _has_ver and _cur_expanded) else "FAIL"))
                if not (_opened and _card_cnt >= 3 and _chars > 1000
                        and _has_ver and _cur_expanded):
                    _fails.append("changelog")
                if _opened:
                    _cw._on_close()
                    _app.root.update()
                log("=== 更新记录入口自检结束 ===")
            except Exception as _e:
                import traceback as _tb
                log("更新记录自检异常: %r\n%s" % (_e, _tb.format_exc()))
                _fails.append("changelog-crash")

            _app.root.destroy()
        except Exception as _e:
            import traceback
            log("自检崩溃: %r\n%s" % (_e, traceback.format_exc()))
            _fails.append("crash")
        # 01-M9：结构化摘要 + 退出码门禁（失败非0），供 CI/打包脚本判定
        log("SELFTEST_SUMMARY %s" % json.dumps(
            {"fails": _fails, "pass": not _fails}, ensure_ascii=False))
        sys.exit(1 if _fails else 0)

    try:
        App().run()
    except Exception as e:
        log("主程序异常: %r" % (e,))
        raise
