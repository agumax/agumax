import sys

sys.dont_write_bytecode = True

import json
import os
import queue
import shutil
import socket
import subprocess
import threading
import time
import urllib.parse
import uuid
import webbrowser
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import download_engine  # noqa: E402

PORT_FILE = os.path.join(BASE_DIR, "gui_port.txt")
HISTORY_FILE = os.path.join(BASE_DIR, "history.json")
DEFAULT_PORT = 47831

# iLoad-inspired dark & orange palette
BG_APP = "#0B0D11"
BG_SIDEBAR = "#111318"
BG_CARD = "#14171E"
BG_HEADER = "#111318"
BG_ROW = "#111318"
BG_ROW_ALT = "#12151C"
BG_ROW_HOVER = "#181C24"
BG_ROW_SELECTED = "#261812"
BG_INPUT = "#0E1015"
BG_BTN = "#1B202C"
BG_BTN_HOVER = "#252B3B"
BG_BORDER = "#1F2430"
BG_PILL_MUTED = "#1D222D"

ACCENT_ORANGE = "#FF6A1A"
ACCENT_ORANGE_HOVER = "#FF8038"
ACCENT_ORANGE_SOFT = "#2D1A12"

COLOR_GREEN = "#22C55E"
COLOR_GREEN_DARK = "#143022"
COLOR_BLUE = "#38BDF8"
COLOR_BLUE_DARK = "#13293D"
COLOR_AMBER = "#F59E0B"
COLOR_AMBER_DARK = "#332510"
COLOR_RED = "#F87171"
COLOR_RED_DARK = "#38181D"
COLOR_GRAY_DARK = "#222733"

TEXT_PRIMARY = "#F3F4F6"
TEXT_SECONDARY = "#9CA3AF"
TEXT_MUTED = "#6B7280"

FONT_FAMILY = "Segoe UI" if sys.platform.startswith("win") else "DejaVu Sans"

VIDEO_EXTS = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".flv", ".ts", ".m4v", ".m3u8", ".mpd"}
AUDIO_EXTS = {".mp3", ".aac", ".flac", ".wav", ".ogg", ".m4a", ".opus", ".wma"}
DOC_EXTS = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".srt", ".vtt", ".ass", ".csv", ".md"}
ARCHIVE_EXTS = {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".iso"}
PROGRAM_EXTS = {".exe", ".msi", ".dmg", ".pkg", ".deb", ".rpm", ".appimage", ".apk", ".bat", ".cmd"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".bmp", ".ico", ".tiff"}

BADGE_COLORS = {
    "MP4": ("#38BDF8", "#13293D"),
    "HLS": ("#FF6A1A", "#2D1A12"),
    "MKV": ("#38BDF8", "#13293D"),
    "RAR": ("#A78BFA", "#231B38"),
    "ZIP": ("#A78BFA", "#231B38"),
    "7Z": ("#A78BFA", "#231B38"),
    "MP3": ("#F472B6", "#351728"),
    "M4A": ("#F472B6", "#351728"),
    "PDF": ("#F87171", "#38181D"),
    "SRT": ("#34D399", "#123228"),
    "EXE": ("#FB923C", "#2D1A12"),
    "PNG": ("#34D399", "#123228"),
    "JPG": ("#34D399", "#123228"),
}


def enable_windows_dpi_awareness():
    if sys.platform.startswith("win"):
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            try:
                import ctypes

                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def detect_category(filename: str, url: str = "", stream_type: str = "") -> str:
    ext = os.path.splitext((filename or "").strip().lower())[1]
    if not ext and url:
        path = urllib.parse.urlparse(url).path.lower()
        ext = os.path.splitext(path)[1]
    if stream_type in ("hls", "mpd") or ext in VIDEO_EXTS:
        return "video"
    if ext in AUDIO_EXTS:
        return "audio"
    if ext in DOC_EXTS:
        return "document"
    if ext in ARCHIVE_EXTS:
        return "archive"
    if ext in PROGRAM_EXTS:
        return "program"
    if ext in IMAGE_EXTS:
        return "image"
    if "m3u8" in (url or "").lower():
        return "video"
    return "other"


def extract_format_badge(filename: str, url: str = "", stream_type: str = "") -> str:
    ext = os.path.splitext((filename or "").strip())[1].lstrip(".").upper()
    if ext and len(ext) <= 5:
        return ext
    if stream_type == "hls" or "m3u8" in (url or "").lower():
        return "HLS"
    if url:
        path_ext = os.path.splitext(urllib.parse.urlparse(url).path)[1].lstrip(".").upper()
        if path_ext and len(path_ext) <= 5:
            return path_ext
    return "FILE"


def extract_domain(page_url: str = "", url: str = "") -> str:
    for candidate in (page_url, url):
        if not candidate:
            continue
        try:
            netloc = urllib.parse.urlparse(candidate).netloc
            if netloc:
                return netloc.lower()
        except Exception:
            pass
    return "trực tiếp"


def format_bytes_human(num_bytes: float) -> str:
    if not num_bytes or num_bytes <= 0:
        return "0 B"
    units = ["B", "KB", "MB", "GB", "TB"]
    val = float(num_bytes)
    idx = 0
    while val >= 1024.0 and idx < len(units) - 1:
        val /= 1024.0
        idx += 1
    if idx == 0:
        return f"{int(val)} B"
    if val >= 100:
        return f"{val:.1f} {units[idx]}"
    return f"{val:.2f} {units[idx]}"


def format_mb_human(mb_val: float) -> str:
    if not mb_val or mb_val <= 0:
        return "0 MB"
    return format_bytes_human(mb_val * 1024.0 * 1024.0)


def format_speed(speed_mb: float) -> str:
    if not speed_mb or speed_mb <= 0:
        return "—"
    if speed_mb < 1.0:
        kb = speed_mb * 1024.0
        return f"{kb:.0f} KB/s"
    return f"{speed_mb:.2f} MB/s"


def format_eta(seconds: float) -> str:
    if seconds is None or seconds < 0:
        return "—"
    sec = int(seconds)
    if sec >= 3600:
        h = sec // 3600
        m = (sec % 3600) // 60
        s = sec % 60
        return f"{h:d}:{m:02d}:{s:02d}"
    m = sec // 60
    s = sec % 60
    return f"{m:02d}:{s:02d}"


def open_path_in_os(path: str):
    if not path or not os.path.exists(path):
        return False
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
        return True
    except Exception:
        return False


def reveal_in_folder(path: str, fallback_dir: str = ""):
    try:
        if sys.platform.startswith("win"):
            if path and os.path.exists(path):
                subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
                return True
            target = fallback_dir or (os.path.dirname(path) if path else "")
            if target and os.path.exists(target):
                os.startfile(target)
                return True
        else:
            target = os.path.dirname(path) if path and os.path.exists(path) else (fallback_dir or os.path.dirname(path or ""))
            if target and os.path.exists(target):
                return open_path_in_os(target)
    except Exception:
        pass
    return False


class RoundedBadge(tk.Label):
    def __init__(self, parent, text="", fg=TEXT_PRIMARY, bg=BG_PILL_MUTED, font_size=8, bold=True, padx=7, pady=2, **kwargs):
        weight = "bold" if bold else "normal"
        super().__init__(
            parent,
            text=text,
            fg=fg,
            bg=bg,
            font=(FONT_FAMILY, font_size, weight),
            padx=padx,
            pady=pady,
            **kwargs,
        )


class AddLinkDialog(tk.Toplevel):
    def __init__(self, parent, cfg, on_submit):
        super().__init__(parent)
        self.cfg = cfg
        self.on_submit = on_submit
        self.title("Thêm link tải mới")
        self.configure(bg=BG_CARD)
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        self._parent = parent

        container = tk.Frame(self, bg=BG_CARD, padx=22, pady=18)
        container.pack(fill="both", expand=True)

        tk.Label(
            container,
            text="Thêm tác vụ tải xuống mới",
            fg=TEXT_PRIMARY,
            bg=BG_CARD,
            font=(FONT_FAMILY, 13, "bold"),
            anchor="w",
        ).pack(fill="x")
        tk.Label(
            container,
            text="Hỗ trợ link trực tiếp (MP4, RAR, ZIP, MP3, PDF...) và luồng HLS (.m3u8)",
            fg=TEXT_MUTED,
            bg=BG_CARD,
            font=(FONT_FAMILY, 9),
            anchor="w",
        ).pack(fill="x", pady=(2, 14))

        # URL
        tk.Label(container, text="URL tải xuống *", fg=TEXT_SECONDARY, bg=BG_CARD, font=(FONT_FAMILY, 9, "bold"), anchor="w").pack(fill="x")
        url_row = tk.Frame(container, bg=BG_CARD)
        url_row.pack(fill="x", pady=(4, 10))
        self.url_var = tk.StringVar()
        try:
            clip = parent.clipboard_get().strip()
            if clip.startswith(("http://", "https://")):
                self.url_var.set(clip)
        except Exception:
            pass
        self.url_entry = tk.Entry(
            url_row,
            textvariable=self.url_var,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BG_BORDER,
            highlightcolor=ACCENT_ORANGE,
            font=(FONT_FAMILY, 10),
        )
        self.url_entry.pack(side="left", fill="x", expand=True, ipady=6)

        paste_btn = tk.Button(
            url_row,
            text="Dán",
            command=self._paste_clipboard,
            bg=BG_BTN,
            fg=TEXT_PRIMARY,
            activebackground=BG_BTN_HOVER,
            activeforeground=TEXT_PRIMARY,
            relief="flat",
            font=(FONT_FAMILY, 9),
            padx=12,
            cursor="hand2",
        )
        paste_btn.pack(side="left", padx=(8, 0), ipady=3)

        # Filename
        tk.Label(container, text="Tên tệp (tuỳ chọn)", fg=TEXT_SECONDARY, bg=BG_CARD, font=(FONT_FAMILY, 9, "bold"), anchor="w").pack(fill="x")
        self.name_var = tk.StringVar()
        tk.Entry(
            container,
            textvariable=self.name_var,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BG_BORDER,
            highlightcolor=ACCENT_ORANGE,
            font=(FONT_FAMILY, 10),
        ).pack(fill="x", pady=(4, 10), ipady=6)

        # Page URL / Referer
        tk.Label(container, text="Trang nguồn / Referer (tuỳ chọn)", fg=TEXT_SECONDARY, bg=BG_CARD, font=(FONT_FAMILY, 9, "bold"), anchor="w").pack(fill="x")
        self.referer_var = tk.StringVar()
        tk.Entry(
            container,
            textvariable=self.referer_var,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BG_BORDER,
            highlightcolor=ACCENT_ORANGE,
            font=(FONT_FAMILY, 10),
        ).pack(fill="x", pady=(4, 10), ipady=6)

        # Output folder
        tk.Label(container, text="Lưu vào thư mục", fg=TEXT_SECONDARY, bg=BG_CARD, font=(FONT_FAMILY, 9, "bold"), anchor="w").pack(fill="x")
        dir_row = tk.Frame(container, bg=BG_CARD)
        dir_row.pack(fill="x", pady=(4, 10))
        self.dir_var = tk.StringVar(value=download_engine.get_output_dir(cfg))
        tk.Entry(
            dir_row,
            textvariable=self.dir_var,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BG_BORDER,
            highlightcolor=ACCENT_ORANGE,
            font=(FONT_FAMILY, 9),
        ).pack(side="left", fill="x", expand=True, ipady=6)
        tk.Button(
            dir_row,
            text="Chọn...",
            command=self._choose_dir,
            bg=BG_BTN,
            fg=TEXT_PRIMARY,
            activebackground=BG_BTN_HOVER,
            activeforeground=TEXT_PRIMARY,
            relief="flat",
            font=(FONT_FAMILY, 9),
            padx=12,
            cursor="hand2",
        ).pack(side="left", padx=(8, 0), ipady=3)

        # Quality + Type row
        opts_row = tk.Frame(container, bg=BG_CARD)
        opts_row.pack(fill="x", pady=(4, 14))

        q_frame = tk.Frame(opts_row, bg=BG_CARD)
        q_frame.pack(side="left", fill="x", expand=True, padx=(0, 8))
        tk.Label(q_frame, text="Chất lượng (HLS)", fg=TEXT_SECONDARY, bg=BG_CARD, font=(FONT_FAMILY, 9, "bold"), anchor="w").pack(fill="x")
        self.quality_map = {
            "Gốc (Tốt nhất)": 0,
            "2K (1440p)": 1440,
            "Full HD (1080p)": 1080,
            "HD (720p)": 720,
            "SD (480p)": 480,
        }
        cur_mh = int(cfg.get("max_height", 0) or 0)
        default_q = next((k for k, v in self.quality_map.items() if v == cur_mh), "Gốc (Tốt nhất)")
        self.quality_var = tk.StringVar(value=default_q)
        q_menu = ttk.Combobox(q_frame, textvariable=self.quality_var, values=list(self.quality_map.keys()), state="readonly")
        q_menu.pack(fill="x", pady=(4, 0))

        t_frame = tk.Frame(opts_row, bg=BG_CARD)
        t_frame.pack(side="left", fill="x", expand=True, padx=(8, 0))
        tk.Label(t_frame, text="Loại tải xuống", fg=TEXT_SECONDARY, bg=BG_CARD, font=(FONT_FAMILY, 9, "bold"), anchor="w").pack(fill="x")
        self.type_map = {
            "Tự động nhận diện": "auto",
            "HLS / M3U8 (24 luồng)": "hls",
            "Trực tiếp / HTTP Range": "direct",
        }
        self.type_var = tk.StringVar(value="Tự động nhận diện")
        t_menu = ttk.Combobox(t_frame, textvariable=self.type_var, values=list(self.type_map.keys()), state="readonly")
        t_menu.pack(fill="x", pady=(4, 0))

        # Action buttons
        btn_row = tk.Frame(container, bg=BG_CARD)
        btn_row.pack(fill="x", pady=(6, 0))
        tk.Button(
            btn_row,
            text="Bắt đầu tải xuống",
            command=self._submit,
            bg=ACCENT_ORANGE,
            fg="#FFFFFF",
            activebackground=ACCENT_ORANGE_HOVER,
            activeforeground="#FFFFFF",
            relief="flat",
            font=(FONT_FAMILY, 10, "bold"),
            padx=18,
            pady=7,
            cursor="hand2",
        ).pack(side="right")
        tk.Button(
            btn_row,
            text="Huỷ",
            command=self.destroy,
            bg=BG_BTN,
            fg=TEXT_SECONDARY,
            activebackground=BG_BTN_HOVER,
            activeforeground=TEXT_PRIMARY,
            relief="flat",
            font=(FONT_FAMILY, 10),
            padx=16,
            pady=7,
            cursor="hand2",
        ).pack(side="right", padx=(0, 10))

        self.update_idletasks()
        w = max(560, self.winfo_reqwidth() + 8)
        h = max(430, self.winfo_reqheight() + 8)
        px = self._parent.winfo_rootx() + max(20, (self._parent.winfo_width() - w) // 2)
        py = self._parent.winfo_rooty() + max(20, (self._parent.winfo_height() - h) // 2)
        self.geometry(f"{w}x{h}+{px}+{py}")

        self.url_entry.focus_set()
        self.bind("<Return>", lambda _e: self._submit())
        self.bind("<Escape>", lambda _e: self.destroy())

    def _paste_clipboard(self):
        try:
            clip = self.clipboard_get().strip()
            if clip:
                self.url_var.set(clip)
        except Exception:
            pass

    def _choose_dir(self):
        chosen = filedialog.askdirectory(parent=self, initialdir=self.dir_var.get() or BASE_DIR)
        if chosen:
            self.dir_var.set(chosen)

    def _submit(self):
        url = self.url_var.get().strip()
        if not url.startswith(("http://", "https://")):
            messagebox.showwarning("Link không hợp lệ", "Vui lòng nhập URL bắt đầu bằng http:// hoặc https://", parent=self)
            return
        name = self.name_var.get().strip()
        if not name:
            parsed_path = urllib.parse.urlparse(url).path
            guessed = os.path.basename(urllib.parse.unquote(parsed_path)) if parsed_path else ""
            name = guessed or f"download_{int(time.time())}"
        ref = self.referer_var.get().strip()
        stype = self.type_map.get(self.type_var.get(), "auto")
        if stype == "auto":
            stype = "hls" if "m3u8" in url.lower() else "direct"
        headers = {}
        if ref:
            headers["Referer"] = ref
        job = {
            "url": url,
            "audioUrl": "",
            "pageUrl": ref,
            "filename": name,
            "headers": headers,
            "streamType": stype,
            "subtitles": [],
            "threads": int(self.cfg.get("threads", 24) or 24),
            "max_height": self.quality_map.get(self.quality_var.get(), 0),
            "output_dir": self.dir_var.get().strip() or download_engine.get_output_dir(self.cfg),
        }
        self.destroy()
        self.on_submit(job)


class SettingsDialog(tk.Toplevel):
    def __init__(self, parent, cfg, on_saved):
        super().__init__(parent)
        self.cfg = dict(cfg)
        self.on_saved = on_saved
        self.title("Cài đặt StreamSniffer")
        self.configure(bg=BG_CARD)
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        self._parent = parent

        container = tk.Frame(self, bg=BG_CARD, padx=22, pady=18)
        container.pack(fill="both", expand=True)

        tk.Label(
            container,
            text="Cài đặt tải xuống & Công cụ",
            fg=TEXT_PRIMARY,
            bg=BG_CARD,
            font=(FONT_FAMILY, 13, "bold"),
            anchor="w",
        ).pack(fill="x", pady=(0, 14))

        # Output dir
        tk.Label(container, text="Thư mục lưu mặc định", fg=TEXT_SECONDARY, bg=BG_CARD, font=(FONT_FAMILY, 9, "bold"), anchor="w").pack(fill="x")
        d_row = tk.Frame(container, bg=BG_CARD)
        d_row.pack(fill="x", pady=(4, 10))
        self.out_var = tk.StringVar(value=download_engine.get_output_dir(self.cfg))
        tk.Entry(
            d_row,
            textvariable=self.out_var,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BG_BORDER,
            font=(FONT_FAMILY, 9),
        ).pack(side="left", fill="x", expand=True, ipady=6)
        tk.Button(
            d_row,
            text="Chọn...",
            command=self._pick_out,
            bg=BG_BTN,
            fg=TEXT_PRIMARY,
            relief="flat",
            padx=12,
            cursor="hand2",
        ).pack(side="left", padx=(8, 0), ipady=3)

        # Quality + threads
        mid_row = tk.Frame(container, bg=BG_CARD)
        mid_row.pack(fill="x", pady=(4, 10))

        q_col = tk.Frame(mid_row, bg=BG_CARD)
        q_col.pack(side="left", fill="x", expand=True, padx=(0, 8))
        tk.Label(q_col, text="Chất lượng HLS mặc định", fg=TEXT_SECONDARY, bg=BG_CARD, font=(FONT_FAMILY, 9, "bold"), anchor="w").pack(fill="x")
        self.q_map = {
            "Gốc (Tốt nhất)": 0,
            "2K (1440p)": 1440,
            "Full HD (1080p)": 1080,
            "HD (720p)": 720,
            "SD (480p)": 480,
        }
        cur_mh = int(self.cfg.get("max_height", 0) or 0)
        self.q_var = tk.StringVar(value=next((k for k, v in self.q_map.items() if v == cur_mh), "Gốc (Tốt nhất)"))
        ttk.Combobox(q_col, textvariable=self.q_var, values=list(self.q_map.keys()), state="readonly").pack(fill="x", pady=(4, 0))

        th_col = tk.Frame(mid_row, bg=BG_CARD)
        th_col.pack(side="left", fill="x", expand=True, padx=(8, 0))
        tk.Label(th_col, text="Số luồng tải đồng thời", fg=TEXT_SECONDARY, bg=BG_CARD, font=(FONT_FAMILY, 9, "bold"), anchor="w").pack(fill="x")
        self.threads_var = tk.StringVar(value=str(int(self.cfg.get("threads", 24) or 24)))
        ttk.Combobox(th_col, textvariable=self.threads_var, values=["8", "16", "24", "32"], state="readonly").pack(fill="x", pady=(4, 0))

        # FFmpeg path
        tk.Label(container, text="Đường dẫn FFmpeg (để trống = tự tìm)", fg=TEXT_SECONDARY, bg=BG_CARD, font=(FONT_FAMILY, 9, "bold"), anchor="w").pack(fill="x", pady=(4, 0))
        f_row = tk.Frame(container, bg=BG_CARD)
        f_row.pack(fill="x", pady=(4, 12))
        self.ffmpeg_var = tk.StringVar(value=self.cfg.get("ffmpeg_path", ""))
        tk.Entry(
            f_row,
            textvariable=self.ffmpeg_var,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BG_BORDER,
            font=(FONT_FAMILY, 9),
        ).pack(side="left", fill="x", expand=True, ipady=6)
        tk.Button(
            f_row,
            text="Chọn...",
            command=self._pick_ffmpeg,
            bg=BG_BTN,
            fg=TEXT_PRIMARY,
            relief="flat",
            padx=12,
            cursor="hand2",
        ).pack(side="left", padx=(8, 0), ipady=3)

        # Auto open checkbox
        self.auto_open_var = tk.BooleanVar(value=bool(self.cfg.get("auto_open", False)))
        tk.Checkbutton(
            container,
            text="Tự động mở file sau khi tải hoàn tất",
            variable=self.auto_open_var,
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            selectcolor=BG_INPUT,
            activebackground=BG_CARD,
            activeforeground=TEXT_PRIMARY,
            font=(FONT_FAMILY, 9),
        ).pack(anchor="w", pady=(2, 16))

        # Bottom buttons
        btn_row = tk.Frame(container, bg=BG_CARD)
        btn_row.pack(fill="x")
        tk.Button(
            btn_row,
            text="Dọn thư mục tạm",
            command=self._clean_temp,
            bg=BG_BTN,
            fg=TEXT_SECONDARY,
            relief="flat",
            padx=12,
            pady=6,
            cursor="hand2",
        ).pack(side="left")

        tk.Button(
            btn_row,
            text="Lưu cài đặt",
            command=self._save,
            bg=ACCENT_ORANGE,
            fg="#FFFFFF",
            activebackground=ACCENT_ORANGE_HOVER,
            activeforeground="#FFFFFF",
            relief="flat",
            font=(FONT_FAMILY, 10, "bold"),
            padx=18,
            pady=6,
            cursor="hand2",
        ).pack(side="right")
        tk.Button(
            btn_row,
            text="Huỷ",
            command=self.destroy,
            bg=BG_BTN,
            fg=TEXT_SECONDARY,
            relief="flat",
            padx=14,
            pady=6,
            cursor="hand2",
        ).pack(side="right", padx=(0, 8))

        self.update_idletasks()
        w = max(540, self.winfo_reqwidth() + 8)
        h = max(390, self.winfo_reqheight() + 8)
        px = self._parent.winfo_rootx() + max(20, (self._parent.winfo_width() - w) // 2)
        py = self._parent.winfo_rooty() + max(20, (self._parent.winfo_height() - h) // 2)
        self.geometry(f"{w}x{h}+{px}+{py}")
        self.bind("<Escape>", lambda _e: self.destroy())

    def _pick_out(self):
        chosen = filedialog.askdirectory(parent=self, initialdir=self.out_var.get() or BASE_DIR)
        if chosen:
            self.out_var.set(chosen)

    def _pick_ffmpeg(self):
        chosen = filedialog.askopenfilename(parent=self, title="Chọn ffmpeg.exe")
        if chosen:
            self.ffmpeg_var.set(chosen)

    def _clean_temp(self):
        removed = download_engine.cleanup_stale_temp_dirs(self.out_var.get().strip() or None)
        messagebox.showinfo("Dọn dẹp hoàn tất", f"Đã dọn {removed} mục tạm còn sót lại.", parent=self)

    def _save(self):
        out_dir = self.out_var.get().strip()
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
            self.cfg["output_dir"] = out_dir
        self.cfg["max_height"] = self.q_map.get(self.q_var.get(), 0)
        try:
            self.cfg["threads"] = int(self.threads_var.get())
        except Exception:
            self.cfg["threads"] = 24
        self.cfg["ffmpeg_path"] = self.ffmpeg_var.get().strip()
        self.cfg["auto_open"] = bool(self.auto_open_var.get())
        download_engine.save_config(self.cfg)
        self.destroy()
        self.on_saved(self.cfg)


class DownloadItem:
    def __init__(self, job: dict, item_id: str = None, restored: dict = None):
        self.id = item_id or uuid.uuid4().hex[:10]
        self.job = dict(job)
        self.url = self.job.get("url", "")
        self.page_url = self.job.get("pageUrl") or self.job.get("headers", {}).get("Referer", "")
        self.stream_type = self.job.get("streamType", "direct")
        self.is_hls = self.stream_type in ("hls", "mpd") or "m3u8" in self.url.lower()
        raw_name = self.job.get("filename") or f"video_{int(time.time())}"
        self.stem, self.final_name, self.staging_name = download_engine.resolve_output_names(raw_name, self.url, self.is_hls)
        self.out_dir = self.job.get("output_dir") or download_engine.get_output_dir()
        self.out_file = os.path.join(self.out_dir, self.final_name)
        self.staging_file = os.path.join(self.out_dir, self.staging_name)

        self.badge = extract_format_badge(self.final_name, self.url, self.stream_type)
        self.category = detect_category(self.final_name, self.url, self.stream_type)
        self.domain = extract_domain(self.page_url, self.url)
        self.threads = int(self.job.get("threads", 24) or 24)
        self.resumable = True

        self.status = "queued"  # queued, downloading, paused, completed, error, cancelled
        self.status_text = "Đang chờ"
        self.pct = 0.0
        self.downloaded_mb = 0.0
        self.total_mb = 0.0
        self.speed_mb = 0.0
        self.eta_sec = -1
        self.detail = "Đang chuẩn bị..."
        self.sub_files = []
        self.created_at = time.time()

        self.cancel_event = threading.Event()
        self.pause_event = threading.Event()  # set = paused, clear = running
        self.worker_thread = None
        self.run_seq = 0

        if restored:
            self.out_file = restored.get("out_file") or self.out_file
            self.out_dir = os.path.dirname(self.out_file) or self.out_dir
            self.final_name = os.path.basename(self.out_file) or self.final_name
            self.badge = extract_format_badge(self.final_name, self.url, self.stream_type)
            self.category = restored.get("category") or detect_category(self.final_name, self.url, self.stream_type)
            self.status = restored.get("status", "completed")
            size_bytes = restored.get("size_bytes", 0)
            if not size_bytes and os.path.exists(self.out_file):
                try:
                    size_bytes = os.path.getsize(self.out_file)
                except Exception:
                    size_bytes = 0
            self.total_mb = size_bytes / (1024.0 * 1024.0) if size_bytes else float(restored.get("total_mb", 0.0))
            self.downloaded_mb = self.total_mb if self.status == "completed" else float(restored.get("downloaded_mb", 0.0))
            self.pct = 100.0 if self.status == "completed" else float(restored.get("pct", 0.0))
            self.status_text = "Hoàn tất" if self.status == "completed" else ("Tạm dừng" if self.status == "paused" else "Lỗi")
            self.detail = restored.get("detail", "Hoàn tất")
            self.sub_files = restored.get("sub_files", [])

    def to_record(self) -> dict:
        size_bytes = 0
        if self.status == "completed" and os.path.exists(self.out_file):
            try:
                size_bytes = os.path.getsize(self.out_file)
            except Exception:
                size_bytes = 0
        elif self.total_mb > 0:
            size_bytes = int(self.total_mb * 1024 * 1024)
        return {
            "id": self.id,
            "job": self.job,
            "out_file": self.out_file,
            "url": self.url,
            "pageUrl": self.page_url,
            "category": self.category,
            "status": "paused" if self.status == "downloading" else self.status,
            "pct": self.pct,
            "downloaded_mb": self.downloaded_mb,
            "total_mb": self.total_mb,
            "size_bytes": size_bytes,
            "detail": self.detail,
            "sub_files": self.sub_files,
        }


class StreamSnifferApp:
    def __init__(self, root: tk.Tk, initial_job_file: str = None):
        self.root = root
        self.cfg = download_engine.load_config()
        self.items: list[DownloadItem] = []
        self.selected_id: str | None = None
        self.active_filter = ("scope", "all")  # ("scope", ...) or ("cat", ...)
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self._refresh_list_structure())

        self.ui_queue: queue.Queue = queue.Queue()
        self.row_widgets: dict[str, dict] = {}
        self.nav_buttons: dict[tuple[str, str], dict] = {}
        self.speed_history: list[float] = [0.0] * 36
        self.ipc_port = DEFAULT_PORT
        self.ctx_item_id: str | None = None
        self._running = True

        self._configure_ttk()
        self._build_window()
        self._build_context_menu()
        self._load_history()
        self._start_ipc_server()

        download_engine.cleanup_stale_temp_dirs(download_engine.get_output_dir(self.cfg))

        if initial_job_file and os.path.exists(initial_job_file):
            try:
                with open(initial_job_file, "r", encoding="utf-8") as f:
                    job = json.load(f)
                os.remove(initial_job_file)
                self.enqueue_job(job)
            except Exception:
                pass

        self._refresh_list_structure()
        self._refresh_counts_and_nav()
        self._refresh_detail_panel()
        self._poll_ui_queue()
        self._tick_sparkline()

        self.root.bind("<Control-f>", self._focus_search)
        self.root.bind("<Control-F>", self._focus_search)
        self.root.bind("<Delete>", self._on_delete_key)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _configure_ttk(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "TCombobox",
            fieldbackground=BG_INPUT,
            background=BG_BTN,
            foreground=TEXT_PRIMARY,
            bordercolor=BG_BORDER,
            arrowcolor=TEXT_SECONDARY,
        )
        style.configure(
            "Dark.Vertical.TScrollbar",
            background=BG_BTN,
            troughcolor=BG_APP,
            bordercolor=BG_APP,
            arrowcolor=TEXT_MUTED,
        )

    def _build_window(self):
        self.root.title("StreamSniffer — Trình quản lý tải xuống")
        self.root.configure(bg=BG_APP)
        self.root.geometry("1200x760")
        self.root.minsize(960, 640)

        # Root container: top content + bottom statusbar
        main_wrap = tk.Frame(self.root, bg=BG_APP)
        main_wrap.pack(fill="both", expand=True)

        # ── Left Sidebar ──────────────────────────────────────────────
        self.sidebar = tk.Frame(main_wrap, bg=BG_SIDEBAR, width=224, highlightthickness=1, highlightbackground=BG_BORDER)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)
        self._build_sidebar()

        # ── Right Main Workspace ──────────────────────────────────────
        self.workspace = tk.Frame(main_wrap, bg=BG_APP)
        self.workspace.pack(side="left", fill="both", expand=True)
        self._build_workspace()

        # ── Bottom Status Bar ─────────────────────────────────────────
        self.statusbar = tk.Frame(self.root, bg=BG_SIDEBAR, height=28, highlightthickness=1, highlightbackground=BG_BORDER)
        self.statusbar.pack(side="bottom", fill="x")
        self.statusbar.pack_propagate(False)
        self._build_statusbar()

    def _build_sidebar(self):
        # Brand header
        brand = tk.Frame(self.sidebar, bg=BG_SIDEBAR, padx=14, pady=8)
        brand.pack(fill="x")

        logo_box = tk.Canvas(brand, width=28, height=28, bg=BG_SIDEBAR, highlightthickness=0)
        logo_box.pack(side="left")
        logo_box.create_oval(1, 1, 27, 27, fill=ACCENT_ORANGE, outline="")
        logo_box.create_text(14, 14, text="↓", fill="#FFFFFF", font=(FONT_FAMILY, 12, "bold"))

        title_col = tk.Frame(brand, bg=BG_SIDEBAR, padx=10)
        title_col.pack(side="left", fill="x")
        tk.Label(title_col, text="StreamSniffer", fg=TEXT_PRIMARY, bg=BG_SIDEBAR, font=(FONT_FAMILY, 11, "bold"), anchor="w").pack(fill="x")
        tk.Label(title_col, text="Download Manager", fg=TEXT_MUTED, bg=BG_SIDEBAR, font=(FONT_FAMILY, 8), anchor="w").pack(fill="x")

        # Primary CTA button "+ Thêm link mới"
        cta_wrap = tk.Frame(self.sidebar, bg=BG_SIDEBAR, padx=14, pady=2)
        cta_wrap.pack(fill="x")
        self.add_btn = tk.Button(
            cta_wrap,
            text="+  Thêm link mới",
            command=self._open_add_dialog,
            bg=ACCENT_ORANGE,
            fg="#FFFFFF",
            activebackground=ACCENT_ORANGE_HOVER,
            activeforeground="#FFFFFF",
            relief="flat",
            font=(FONT_FAMILY, 10, "bold"),
            pady=5,
            cursor="hand2",
        )
        self.add_btn.pack(fill="x")

        # Pack bottom-left speed sparkline card FIRST so it is always pinned at bottom
        spark_card = tk.Frame(self.sidebar, bg=BG_CARD, padx=12, pady=7, highlightthickness=1, highlightbackground=BG_BORDER)
        spark_card.pack(side="bottom", fill="x", padx=12, pady=(2, 8))
        self.spark_card = spark_card

        spark_top = tk.Frame(spark_card, bg=BG_CARD)
        spark_top.pack(fill="x")
        tk.Label(spark_top, text="TỐC ĐỘ", fg=TEXT_MUTED, bg=BG_CARD, font=(FONT_FAMILY, 8, "bold")).pack(side="left")
        self.spark_speed_lbl = tk.Label(spark_top, text="0 B/s", fg=ACCENT_ORANGE, bg=BG_CARD, font=(FONT_FAMILY, 9, "bold"))
        self.spark_speed_lbl.pack(side="right")

        self.spark_canvas = tk.Canvas(spark_card, width=176, height=30, bg=BG_CARD, highlightthickness=0)
        self.spark_canvas.pack(fill="x", pady=(3, 0))

        # Stacked navigation sections
        nav_area = tk.Frame(self.sidebar, bg=BG_SIDEBAR, padx=10, pady=4)
        nav_area.pack(fill="both", expand=True)

        self._add_nav_section(nav_area, "TẢI XUỐNG", top_pad=1)
        self._add_nav_item(nav_area, "scope", "all", "◫", "Tất cả")
        self._add_nav_item(nav_area, "scope", "downloading", "↓", "Đang tải")
        self._add_nav_item(nav_area, "scope", "completed", "✓", "Hoàn tất")
        self._add_nav_item(nav_area, "scope", "incomplete", "⏸", "Chưa xong")

        self._add_nav_section(nav_area, "DANH MỤC", top_pad=5)
        self._add_nav_item(nav_area, "cat", "video", "🎬", "Video")
        self._add_nav_item(nav_area, "cat", "audio", "♪", "Nhạc")
        self._add_nav_item(nav_area, "cat", "document", "📄", "Tài liệu")
        self._add_nav_item(nav_area, "cat", "archive", "🗜", "File nén")
        self._add_nav_item(nav_area, "cat", "program", "⊞", "Chương trình")
        self._add_nav_item(nav_area, "cat", "image", "🖼", "Hình ảnh")
        self._add_nav_item(nav_area, "cat", "other", "📦", "Khác")

        self._add_nav_section(nav_area, "CÔNG CỤ", top_pad=5)

        ext_btn = tk.Frame(nav_area, bg=BG_SIDEBAR, padx=8, pady=2, cursor="hand2")
        ext_btn.pack(fill="x", pady=0)
        self.ext_btn = ext_btn
        dot = tk.Label(ext_btn, text="●", fg=COLOR_GREEN, bg=BG_SIDEBAR, font=(FONT_FAMILY, 8))
        dot.pack(side="left", padx=(0, 6))
        ext_lbl = tk.Label(ext_btn, text="Tiện ích trình duyệt", fg=TEXT_SECONDARY, bg=BG_SIDEBAR, font=(FONT_FAMILY, 9), anchor="w")
        ext_lbl.pack(side="left", fill="x", expand=True)
        for w in (ext_btn, dot, ext_lbl):
            w.bind("<Button-1>", lambda _e: self._show_extension_info())

        cfg_btn = tk.Frame(nav_area, bg=BG_SIDEBAR, padx=8, pady=2, cursor="hand2")
        cfg_btn.pack(fill="x", pady=0)
        self.cfg_btn = cfg_btn
        cfg_ico = tk.Label(cfg_btn, text="⚙", fg=TEXT_MUTED, bg=BG_SIDEBAR, font=(FONT_FAMILY, 9))
        cfg_ico.pack(side="left", padx=(0, 7))
        cfg_lbl = tk.Label(cfg_btn, text="Cài đặt", fg=TEXT_SECONDARY, bg=BG_SIDEBAR, font=(FONT_FAMILY, 9), anchor="w")
        cfg_lbl.pack(side="left", fill="x", expand=True)
        for w in (cfg_btn, cfg_ico, cfg_lbl):
            w.bind("<Button-1>", lambda _e: self._open_settings_dialog())

    def _add_nav_section(self, parent, title: str, top_pad: int = 4):
        tk.Label(
            parent,
            text=title,
            fg=TEXT_MUTED,
            bg=BG_SIDEBAR,
            font=(FONT_FAMILY, 7, "bold"),
            anchor="w",
            padx=8,
        ).pack(fill="x", pady=(top_pad, 1))

    def _add_nav_item(self, parent, kind: str, key: str, icon: str, label: str):
        row = tk.Frame(parent, bg=BG_SIDEBAR, padx=8, pady=2, cursor="hand2")
        row.pack(fill="x", pady=0)

        ico_lbl = tk.Label(row, text=icon, fg=TEXT_MUTED, bg=BG_SIDEBAR, font=(FONT_FAMILY, 9), width=2)
        ico_lbl.pack(side="left")
        txt_lbl = tk.Label(row, text=label, fg=TEXT_SECONDARY, bg=BG_SIDEBAR, font=(FONT_FAMILY, 9), anchor="w")
        txt_lbl.pack(side="left", fill="x", expand=True, padx=(4, 0))
        cnt_lbl = tk.Label(row, text="0", fg=TEXT_MUTED, bg=BG_PILL_MUTED, font=(FONT_FAMILY, 8, "bold"), padx=6, pady=0)
        cnt_lbl.pack(side="right")

        for widget in (row, ico_lbl, txt_lbl, cnt_lbl):
            widget.bind("<Button-1>", lambda _e, k=kind, v=key: self._set_filter(k, v))

        self.nav_buttons[(kind, key)] = {
            "row": row,
            "ico": ico_lbl,
            "txt": txt_lbl,
            "cnt": cnt_lbl,
            "label": label,
        }

    def _build_workspace(self):
        # 1. Header bar: Title + count + search bar
        top_bar = tk.Frame(self.workspace, bg=BG_APP, padx=18, pady=14)
        top_bar.pack(fill="x")

        title_wrap = tk.Frame(top_bar, bg=BG_APP)
        title_wrap.pack(side="left")
        self.header_title = tk.Label(title_wrap, text="Tất cả tải xuống", fg=TEXT_PRIMARY, bg=BG_APP, font=(FONT_FAMILY, 15, "bold"))
        self.header_title.pack(side="left")
        self.header_count = tk.Label(
            title_wrap,
            text="0 tệp",
            fg=TEXT_SECONDARY,
            bg=BG_PILL_MUTED,
            font=(FONT_FAMILY, 8, "bold"),
            padx=8,
            pady=2,
        )
        self.header_count.pack(side="left", padx=(10, 0), pady=(3, 0))

        # Search bar on right
        search_box = tk.Frame(top_bar, bg=BG_CARD, padx=10, pady=5, highlightthickness=1, highlightbackground=BG_BORDER)
        search_box.pack(side="right")
        tk.Label(search_box, text="🔍", fg=TEXT_MUTED, bg=BG_CARD, font=(FONT_FAMILY, 9)).pack(side="left", padx=(0, 6))
        self.search_entry = tk.Entry(
            search_box,
            textvariable=self.search_var,
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            relief="flat",
            font=(FONT_FAMILY, 9),
            width=30,
        )
        self.search_entry.pack(side="left")
        tk.Label(search_box, text="Ctrl+F", fg=TEXT_MUTED, bg=BG_PILL_MUTED, font=(FONT_FAMILY, 7, "bold"), padx=5, pady=1).pack(side="left", padx=(6, 0))

        # 2. Action Toolbar
        toolbar = tk.Frame(self.workspace, bg=BG_APP, padx=18, pady=4)
        toolbar.pack(fill="x")

        self._make_toolbar_btn(toolbar, "▶  Tiếp tục", self._action_resume_selected)
        self._make_toolbar_btn(toolbar, "⏸  Tạm dừng", self._action_pause_selected)
        self._make_toolbar_btn(toolbar, "🗑  Xoá", lambda: self._action_delete_selected(delete_files=True), fg=COLOR_RED)
        self._make_toolbar_btn(toolbar, "📂  Mở thư mục", self._action_open_selected_folder)

        tk.Frame(toolbar, bg=BG_BORDER, width=1, height=22).pack(side="left", padx=8)

        self._make_toolbar_btn(toolbar, "▶  Tải tất cả", self._action_resume_all)
        self._make_toolbar_btn(toolbar, "⏹  Dừng tất cả", self._action_pause_all)
        self._make_toolbar_btn(toolbar, "🧹  Dọn hoàn tất", self._action_clear_completed, side="right")

        # 3. Table container
        table_card = tk.Frame(self.workspace, bg=BG_SIDEBAR, highlightthickness=1, highlightbackground=BG_BORDER)
        table_card.pack(fill="both", expand=True, padx=18, pady=(8, 10))

        # Column headers
        hdr = tk.Frame(table_card, bg="#151821", height=34)
        hdr.pack(fill="x")
        hdr.pack_propagate(False)
        self._configure_grid_cols(hdr)

        cols = [
            (0, "TÊN TỆP", "w", (14, 6)),
            (1, "KÍCH THƯỚC", "e", (6, 10)),
            (2, "TIẾN ĐỘ", "w", (10, 10)),
            (3, "TỐC ĐỘ", "e", (6, 10)),
            (4, "CÒN LẠI", "e", (6, 10)),
            (5, "TRẠNG THÁI", "center", (6, 12)),
        ]
        for idx, text, anchor, pad in cols:
            tk.Label(
                hdr,
                text=text,
                fg=TEXT_MUTED,
                bg="#151821",
                font=(FONT_FAMILY, 8, "bold"),
                anchor=anchor,
                padx=pad[0],
            ).grid(row=0, column=idx, sticky="ew", pady=7)

        tk.Frame(table_card, bg=BG_BORDER, height=1).pack(fill="x")

        # Scrollable rows body
        body_wrap = tk.Frame(table_card, bg=BG_SIDEBAR)
        body_wrap.pack(fill="both", expand=True)

        self.rows_canvas = tk.Canvas(body_wrap, bg=BG_SIDEBAR, highlightthickness=0)
        self.rows_scrollbar = ttk.Scrollbar(body_wrap, orient="vertical", command=self.rows_canvas.yview, style="Dark.Vertical.TScrollbar")
        self.rows_inner = tk.Frame(self.rows_canvas, bg=BG_SIDEBAR)

        self.rows_window_id = self.rows_canvas.create_window((0, 0), window=self.rows_inner, anchor="nw")
        self.rows_canvas.configure(yscrollcommand=self.rows_scrollbar.set)

        self.rows_canvas.pack(side="left", fill="both", expand=True)
        self.rows_scrollbar.pack(side="right", fill="y")

        self.rows_inner.bind("<Configure>", lambda _e: self.rows_canvas.configure(scrollregion=self.rows_canvas.bbox("all")))
        self.rows_canvas.bind("<Configure>", lambda e: self.rows_canvas.itemconfigure(self.rows_window_id, width=e.width))
        self.rows_canvas.bind_all("<MouseWheel>", self._on_mousewheel)
        self.rows_canvas.bind_all("<Button-4>", self._on_mousewheel)
        self.rows_canvas.bind_all("<Button-5>", self._on_mousewheel)

        # 4. Selected item detail card
        self.detail_card = tk.Frame(self.workspace, bg=BG_CARD, padx=16, pady=12, highlightthickness=1, highlightbackground=BG_BORDER)
        self.detail_card.pack(fill="x", padx=18, pady=(0, 12))
        self._build_detail_card()

    def _configure_grid_cols(self, frame):
        frame.grid_columnconfigure(0, weight=5, minsize=280)
        frame.grid_columnconfigure(1, weight=2, minsize=125)
        frame.grid_columnconfigure(2, weight=3, minsize=175)
        frame.grid_columnconfigure(3, weight=1, minsize=95)
        frame.grid_columnconfigure(4, weight=1, minsize=75)
        frame.grid_columnconfigure(5, weight=2, minsize=115)

    def _make_toolbar_btn(self, parent, text, cmd, fg=TEXT_PRIMARY, side="left"):
        btn = tk.Button(
            parent,
            text=text,
            command=cmd,
            bg=BG_CARD,
            fg=fg,
            activebackground=BG_BTN_HOVER,
            activeforeground=fg,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BG_BORDER,
            font=(FONT_FAMILY, 9),
            padx=11,
            pady=5,
            cursor="hand2",
        )
        btn.pack(side=side, padx=(0, 6) if side == "left" else (6, 0))
        return btn

    def _build_detail_card(self):
        top = tk.Frame(self.detail_card, bg=BG_CARD)
        top.pack(fill="x")

        left_info = tk.Frame(top, bg=BG_CARD)
        left_info.pack(side="left", fill="x", expand=True)

        self.det_badge = RoundedBadge(left_info, text="MP4", fg="#38BDF8", bg="#13293D", font_size=8)
        self.det_badge.pack(side="left", padx=(0, 10))

        title_stack = tk.Frame(left_info, bg=BG_CARD)
        title_stack.pack(side="left", fill="x", expand=True)
        self.det_title = tk.Label(title_stack, text="Chưa chọn tệp nào", fg=TEXT_PRIMARY, bg=BG_CARD, font=(FONT_FAMILY, 10, "bold"), anchor="w")
        self.det_title.pack(fill="x")
        self.det_url = tk.Label(title_stack, text="Chọn một tệp ở danh sách trên hoặc bấm '+ Thêm link mới'", fg=TEXT_MUTED, bg=BG_CARD, font=(FONT_FAMILY, 8), anchor="w")
        self.det_url.pack(fill="x")

        right_btns = tk.Frame(top, bg=BG_CARD)
        right_btns.pack(side="right")
        self._make_detail_btn(right_btns, "Mở file", self._action_open_selected_file)
        self._make_detail_btn(right_btns, "Thư mục", self._action_open_selected_folder)
        self._make_detail_btn(right_btns, "Sao chép link", self._action_copy_selected_link)

        # Progress bar
        prog_row = tk.Frame(self.detail_card, bg=BG_CARD, pady=9)
        prog_row.pack(fill="x")
        self.det_bar = tk.Canvas(prog_row, height=7, bg="#1F2937", highlightthickness=0)
        self.det_bar.pack(side="left", fill="x", expand=True)
        self.det_bar.bind("<Configure>", lambda _e: self._redraw_detail_bar())
        self.det_pct_lbl = tk.Label(prog_row, text="0.0%", fg=COLOR_GREEN, bg=BG_CARD, font=(FONT_FAMILY, 9, "bold"), width=7, anchor="e")
        self.det_pct_lbl.pack(side="right", padx=(10, 0))

        # 6 stats row
        stats = tk.Frame(self.detail_card, bg=BG_CARD)
        stats.pack(fill="x")
        for i in range(6):
            stats.grid_columnconfigure(i, weight=1)

        self.det_stats = {}
        stat_defs = [
            ("downloaded", "ĐÃ TẢI"),
            ("speed", "TỐC ĐỘ"),
            ("eta", "CÒN LẠI"),
            ("connections", "KẾT NỐI"),
            ("resumable", "TẢI TIẾP"),
            ("save_dir", "LƯU TẠI"),
        ]
        for idx, (key, title) in enumerate(stat_defs):
            box = tk.Frame(stats, bg=BG_CARD)
            box.grid(row=0, column=idx, sticky="w", padx=(0, 12))
            tk.Label(box, text=title, fg=TEXT_MUTED, bg=BG_CARD, font=(FONT_FAMILY, 7, "bold"), anchor="w").pack(anchor="w")
            val_lbl = tk.Label(box, text="—", fg=TEXT_PRIMARY, bg=BG_CARD, font=(FONT_FAMILY, 9, "bold"), anchor="w")
            val_lbl.pack(anchor="w", pady=(1, 0))
            if key == "save_dir":
                val_lbl.configure(cursor="hand2", fg=TEXT_SECONDARY)
                val_lbl.bind("<Button-1>", lambda _e: self._action_open_selected_folder())
            self.det_stats[key] = val_lbl

    def _make_detail_btn(self, parent, text, cmd):
        tk.Button(
            parent,
            text=text,
            command=cmd,
            bg=BG_BTN,
            fg=TEXT_PRIMARY,
            activebackground=BG_BTN_HOVER,
            activeforeground=TEXT_PRIMARY,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BG_BORDER,
            font=(FONT_FAMILY, 8, "bold"),
            padx=10,
            pady=4,
            cursor="hand2",
        ).pack(side="left", padx=(6, 0))

    def _build_statusbar(self):
        left = tk.Frame(self.statusbar, bg=BG_SIDEBAR, padx=14)
        left.pack(side="left", fill="y")
        self.status_lbl = tk.Label(left, text="Sẵn sàng", fg=TEXT_SECONDARY, bg=BG_SIDEBAR, font=(FONT_FAMILY, 8))
        self.status_lbl.pack(side="left")
        self.status_speed_lbl = tk.Label(left, text="", fg=ACCENT_ORANGE, bg=BG_SIDEBAR, font=(FONT_FAMILY, 8, "bold"))
        self.status_speed_lbl.pack(side="left", padx=(14, 0))

        right = tk.Frame(self.statusbar, bg=BG_SIDEBAR, padx=14)
        right.pack(side="right", fill="y")
        self.ext_status_lbl = tk.Label(right, text="● Tiện ích: Đã kết nối", fg=COLOR_GREEN, bg=BG_SIDEBAR, font=(FONT_FAMILY, 8))
        self.ext_status_lbl.pack(side="right")

    def _build_context_menu(self):
        self.ctx_menu = tk.Menu(
            self.root,
            tearoff=0,
            bg="#181C26",
            fg=TEXT_PRIMARY,
            activebackground=ACCENT_ORANGE,
            activeforeground="#FFFFFF",
            borderwidth=1,
            relief="solid",
            font=(FONT_FAMILY, 9),
        )
        self.ctx_menu.add_command(label="Mở file", command=self._ctx_open_file)
        self.ctx_menu.add_command(label="Mở thư mục chứa", command=self._ctx_open_folder)
        self.ctx_menu.add_separator()
        self.ctx_menu.add_command(label="Tiếp tục", command=self._ctx_resume)
        self.ctx_menu.add_command(label="Tạm dừng", command=self._ctx_pause)
        self.ctx_menu.add_command(label="Tải lại từ đầu", command=self._ctx_restart)
        self.ctx_menu.add_separator()
        self.ctx_menu.add_command(label="Sao chép link", command=self._ctx_copy_link)
        self.ctx_menu.add_command(label="Mở trang nguồn", command=self._ctx_open_source)
        self.ctx_menu.add_separator()
        self.ctx_menu.add_command(label="Xoá khỏi danh sách", foreground=COLOR_RED, activeforeground="#FFFFFF", command=lambda: self._ctx_delete(delete_files=False))
        self.ctx_menu.add_command(label="Xoá kèm file", foreground=COLOR_RED, activeforeground="#FFFFFF", command=lambda: self._ctx_delete(delete_files=True))

    # ── Navigation & Filtering ────────────────────────────────────────
    def _set_filter(self, kind: str, value: str):
        self.active_filter = (kind, value)
        self._refresh_counts_and_nav()
        self._refresh_list_structure()

    def _item_matches_filter(self, item: DownloadItem, kind: str, value: str) -> bool:
        if kind == "scope":
            if value == "all":
                return True
            if value == "downloading":
                return item.status in ("downloading", "queued")
            if value == "completed":
                return item.status == "completed"
            if value == "incomplete":
                return item.status in ("paused", "error")
        elif kind == "cat":
            return item.category == value
        return True

    def _filtered_items(self) -> list[DownloadItem]:
        kind, val = self.active_filter
        q = self.search_var.get().strip().lower()
        result = []
        for item in self.items:
            if not self._item_matches_filter(item, kind, val):
                continue
            if q:
                hay = f"{item.final_name} {item.url} {item.page_url} {item.domain}".lower()
                if q not in hay:
                    continue
            result.append(item)
        return result

    def _refresh_counts_and_nav(self):
        counts = {
            ("scope", "all"): len(self.items),
            ("scope", "downloading"): sum(1 for x in self.items if x.status in ("downloading", "queued")),
            ("scope", "completed"): sum(1 for x in self.items if x.status == "completed"),
            ("scope", "incomplete"): sum(1 for x in self.items if x.status in ("paused", "error")),
            ("cat", "video"): sum(1 for x in self.items if x.category == "video"),
            ("cat", "audio"): sum(1 for x in self.items if x.category == "audio"),
            ("cat", "document"): sum(1 for x in self.items if x.category == "document"),
            ("cat", "archive"): sum(1 for x in self.items if x.category == "archive"),
            ("cat", "program"): sum(1 for x in self.items if x.category == "program"),
            ("cat", "image"): sum(1 for x in self.items if x.category == "image"),
            ("cat", "other"): sum(1 for x in self.items if x.category == "other"),
        }

        title_map = {
            ("scope", "all"): "Tất cả tải xuống",
            ("scope", "downloading"): "Đang tải xuống",
            ("scope", "completed"): "Đã hoàn tất",
            ("scope", "incomplete"): "Chưa hoàn thành",
            ("cat", "video"): "Danh mục: Video",
            ("cat", "audio"): "Danh mục: Nhạc",
            ("cat", "document"): "Danh mục: Tài liệu",
            ("cat", "archive"): "Danh mục: File nén",
            ("cat", "program"): "Danh mục: Chương trình",
            ("cat", "image"): "Danh mục: Hình ảnh",
            ("cat", "other"): "Danh mục: Khác",
        }
        self.header_title.configure(text=title_map.get(self.active_filter, "Tất cả tải xuống"))

        for key, widgets in self.nav_buttons.items():
            is_active = key == self.active_filter
            bg = "#1D222D" if is_active else BG_SIDEBAR
            fg_txt = ACCENT_ORANGE if is_active else TEXT_SECONDARY
            fg_ico = ACCENT_ORANGE if is_active else TEXT_MUTED
            cnt_bg = ACCENT_ORANGE_SOFT if is_active else BG_PILL_MUTED
            cnt_fg = ACCENT_ORANGE if is_active else TEXT_MUTED
            widgets["row"].configure(bg=bg)
            widgets["ico"].configure(bg=bg, fg=fg_ico)
            widgets["txt"].configure(bg=bg, fg=fg_txt, font=(FONT_FAMILY, 9, "bold" if is_active else "normal"))
            widgets["cnt"].configure(text=str(counts.get(key, 0)), bg=cnt_bg, fg=cnt_fg)

    # ── Table Rendering (In-Place Updates) ────────────────────────────
    def _refresh_list_structure(self):
        for child in self.rows_inner.winfo_children():
            child.destroy()
        self.row_widgets.clear()

        visible = self._filtered_items()
        self.header_count.configure(text=f"{len(visible)} tệp")

        if not visible:
            empty = tk.Frame(self.rows_inner, bg=BG_SIDEBAR, pady=60)
            empty.pack(fill="both", expand=True)
            tk.Label(empty, text="Chưa có tệp tải xuống nào", fg=TEXT_SECONDARY, bg=BG_SIDEBAR, font=(FONT_FAMILY, 11, "bold")).pack()
            tk.Label(
                empty,
                text="Bấm '+ Thêm link mới' hoặc tải trực tiếp từ extension StreamSniffer trên Chrome / Cốc Cốc",
                fg=TEXT_MUTED,
                bg=BG_SIDEBAR,
                font=(FONT_FAMILY, 9),
            ).pack(pady=(6, 0))
            return

        if self.selected_id and not any(x.id == self.selected_id for x in visible):
            self.selected_id = visible[0].id
        elif not self.selected_id and visible:
            self.selected_id = visible[0].id

        for idx, item in enumerate(visible):
            self._create_row_widget(item, idx)

        self._refresh_detail_panel()

    def _create_row_widget(self, item: DownloadItem, idx: int):
        is_sel = item.id == self.selected_id
        base_bg = BG_ROW_SELECTED if is_sel else (BG_ROW if idx % 2 == 0 else BG_ROW_ALT)

        row = tk.Frame(self.rows_inner, bg=base_bg, pady=7, highlightthickness=1, highlightbackground=ACCENT_ORANGE if is_sel else BG_SIDEBAR)
        row.pack(fill="x")
        self._configure_grid_cols(row)

        # Col 0: Format Badge + Name + Domain
        col0 = tk.Frame(row, bg=base_bg, padx=12)
        col0.grid(row=0, column=0, sticky="ew")

        b_fg, b_bg = BADGE_COLORS.get(item.badge, ("#9CA3AF", "#222733"))
        badge_lbl = tk.Label(col0, text=item.badge, fg=b_fg, bg=b_bg, font=(FONT_FAMILY, 7, "bold"), width=5, pady=3)
        badge_lbl.pack(side="left", padx=(0, 10))

        name_col = tk.Frame(col0, bg=base_bg)
        name_col.pack(side="left", fill="x", expand=True)
        name_lbl = tk.Label(name_col, text=item.final_name, fg=TEXT_PRIMARY, bg=base_bg, font=(FONT_FAMILY, 9, "bold"), anchor="w")
        name_lbl.pack(fill="x")
        dom_lbl = tk.Label(name_col, text=item.domain, fg=TEXT_MUTED, bg=base_bg, font=(FONT_FAMILY, 8), anchor="w")
        dom_lbl.pack(fill="x")

        # Col 1: Size
        size_lbl = tk.Label(row, text="—", fg=TEXT_SECONDARY, bg=base_bg, font=(FONT_FAMILY, 9), anchor="e", padx=8)
        size_lbl.grid(row=0, column=1, sticky="ew")

        # Col 2: Progress bar + %
        col2 = tk.Frame(row, bg=base_bg, padx=10)
        col2.grid(row=0, column=2, sticky="ew")
        bar_canvas = tk.Canvas(col2, height=6, width=105, bg="#1F2937", highlightthickness=0)
        bar_canvas.pack(side="left", fill="x", expand=True)
        pct_lbl = tk.Label(col2, text="0%", fg=TEXT_PRIMARY, bg=base_bg, font=(FONT_FAMILY, 8, "bold"), width=6, anchor="e")
        pct_lbl.pack(side="right", padx=(8, 0))

        # Col 3: Speed
        speed_lbl = tk.Label(row, text="—", fg=TEXT_SECONDARY, bg=base_bg, font=(FONT_FAMILY, 9), anchor="e", padx=8)
        speed_lbl.grid(row=0, column=3, sticky="ew")

        # Col 4: ETA
        eta_lbl = tk.Label(row, text="—", fg=TEXT_SECONDARY, bg=base_bg, font=(FONT_FAMILY, 9), anchor="e", padx=8)
        eta_lbl.grid(row=0, column=4, sticky="ew")

        # Col 5: Status Pill
        col5 = tk.Frame(row, bg=base_bg, padx=10)
        col5.grid(row=0, column=5, sticky="ew")
        status_pill = tk.Label(col5, text="● Đang chờ", fg=TEXT_SECONDARY, bg=COLOR_GRAY_DARK, font=(FONT_FAMILY, 8, "bold"), padx=9, pady=3)
        status_pill.pack(anchor="center")

        sep = tk.Frame(self.rows_inner, bg=BG_BORDER, height=1)
        sep.pack(fill="x")

        widgets = {
            "row": row,
            "idx": idx,
            "bg_widgets": [row, col0, name_col, name_lbl, dom_lbl, size_lbl, col2, pct_lbl, speed_lbl, eta_lbl, col5],
            "name_lbl": name_lbl,
            "dom_lbl": dom_lbl,
            "size_lbl": size_lbl,
            "bar_canvas": bar_canvas,
            "pct_lbl": pct_lbl,
            "speed_lbl": speed_lbl,
            "eta_lbl": eta_lbl,
            "status_pill": status_pill,
        }
        self.row_widgets[item.id] = widgets

        clickable = widgets["bg_widgets"] + [badge_lbl, bar_canvas, status_pill]
        for w in clickable:
            w.bind("<Button-1>", lambda _e, iid=item.id: self._select_item(iid))
            w.bind("<Double-Button-1>", lambda _e, iid=item.id: self._on_row_double_click(iid))
            w.bind("<Button-3>", lambda e, iid=item.id: self._show_context_menu(e, iid))

        self._update_row_visuals(item)

    def _update_row_visuals(self, item: DownloadItem):
        w = self.row_widgets.get(item.id)
        if not w:
            return

        is_sel = item.id == self.selected_id
        bg = BG_ROW_SELECTED if is_sel else (BG_ROW if w["idx"] % 2 == 0 else BG_ROW_ALT)
        w["row"].configure(highlightbackground=ACCENT_ORANGE if is_sel else BG_SIDEBAR)
        for bw in w["bg_widgets"]:
            bw.configure(bg=bg)

        # Size formatting
        if item.status == "completed":
            size_txt = format_mb_human(item.total_mb or item.downloaded_mb)
        elif item.total_mb > 0:
            size_txt = f"{format_mb_human(item.downloaded_mb)} / {format_mb_human(item.total_mb)}"
        elif item.downloaded_mb > 0:
            size_txt = format_mb_human(item.downloaded_mb)
        else:
            size_txt = "—"
        w["size_lbl"].configure(text=size_txt)

        # Progress bar
        pct = max(0.0, min(100.0, item.pct))
        bar = w["bar_canvas"]
        w_cur = bar.winfo_width()
        bw_px = w_cur if w_cur > 4 else 105
        bar.delete("all")
        fill_color = COLOR_GREEN
        if item.status == "paused":
            fill_color = COLOR_AMBER
        elif item.status == "error":
            fill_color = COLOR_RED
        fill_w = int(bw_px * (pct / 100.0))
        if fill_w > 0:
            bar.create_rectangle(0, 0, fill_w, 6, fill=fill_color, outline="")

        w["pct_lbl"].configure(text=f"{pct:.0f}%" if pct in (0.0, 100.0) else f"{pct:.1f}%")

        # Speed & ETA
        if item.status == "downloading":
            w["speed_lbl"].configure(text=format_speed(item.speed_mb), fg=COLOR_GREEN if item.speed_mb > 0 else TEXT_SECONDARY)
            w["eta_lbl"].configure(text=format_eta(item.eta_sec))
        else:
            w["speed_lbl"].configure(text="—", fg=TEXT_MUTED)
            w["eta_lbl"].configure(text="—")

        # Status pill
        dl_label = f"● {item.status_text or 'Đang tải'}"
        if len(dl_label) > 16:
            dl_label = "● Đang tải"
        pill_map = {
            "completed": ("● Hoàn tất", COLOR_GREEN, COLOR_GREEN_DARK),
            "downloading": (dl_label, COLOR_BLUE, COLOR_BLUE_DARK),
            "paused": ("● Tạm dừng", COLOR_AMBER, COLOR_AMBER_DARK),
            "error": ("● Lỗi", COLOR_RED, COLOR_RED_DARK),
            "queued": ("● Đang chờ", TEXT_SECONDARY, COLOR_GRAY_DARK),
            "cancelled": ("● Đã huỷ", TEXT_MUTED, COLOR_GRAY_DARK),
        }
        p_txt, p_fg, p_bg = pill_map.get(item.status, ("● Đang chờ", TEXT_SECONDARY, COLOR_GRAY_DARK))
        w["status_pill"].configure(text=p_txt, fg=p_fg, bg=p_bg)

    def _select_item(self, item_id: str):
        old_id = self.selected_id
        self.selected_id = item_id
        if old_id:
            old_item = self._find_item(old_id)
            if old_item:
                self._update_row_visuals(old_item)
        new_item = self._find_item(item_id)
        if new_item:
            self._update_row_visuals(new_item)
        self._refresh_detail_panel()

    def _on_row_double_click(self, item_id: str):
        item = self._find_item(item_id)
        if not item:
            return
        if item.status == "completed":
            open_path_in_os(item.out_file)
        elif item.status in ("paused", "error"):
            self._resume_item(item)

    def _show_context_menu(self, event, item_id: str):
        self._select_item(item_id)
        self.ctx_item_id = item_id
        item = self._find_item(item_id)
        if item:
            can_resume = item.status in ("paused", "error", "queued", "cancelled")
            can_pause = item.status == "downloading"
            can_open = item.status == "completed" and os.path.exists(item.out_file)
            self.ctx_menu.entryconfigure("Mở file", state="normal" if can_open else "disabled")
            self.ctx_menu.entryconfigure("Tiếp tục", state="normal" if can_resume else "disabled")
            self.ctx_menu.entryconfigure("Tạm dừng", state="normal" if can_pause else "disabled")
        try:
            self.ctx_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.ctx_menu.grab_release()

    def _refresh_detail_panel(self):
        item = self._find_item(self.selected_id) if self.selected_id else None
        if not item:
            self.det_badge.configure(text="FILE", fg=TEXT_MUTED, bg=COLOR_GRAY_DARK)
            self.det_title.configure(text="Chưa chọn tệp nào")
            self.det_url.configure(text="Chọn một tệp ở danh sách trên hoặc bấm '+ Thêm link mới'", fg=TEXT_MUTED)
            self.det_pct_lbl.configure(text="0%")
            for k in self.det_stats:
                self.det_stats[k].configure(text="—")
            self._redraw_detail_bar(0.0, COLOR_GREEN)
            return

        b_fg, b_bg = BADGE_COLORS.get(item.badge, ("#9CA3AF", "#222733"))
        self.det_badge.configure(text=item.badge, fg=b_fg, bg=b_bg)
        self.det_title.configure(text=item.final_name)
        if item.status == "error" and item.detail:
            err_preview = item.detail if len(item.detail) <= 115 else f"{item.detail[:112]}..."
            self.det_url.configure(text=f"Lỗi: {err_preview}", fg=COLOR_RED)
        else:
            url_preview = item.url if len(item.url) <= 95 else f"{item.url[:92]}..."
            self.det_url.configure(text=f"{item.domain}  •  {url_preview}", fg=TEXT_MUTED)

        pct = max(0.0, min(100.0, item.pct))
        self.det_pct_lbl.configure(text=f"{pct:.1f}%", fg=COLOR_AMBER if item.status == "paused" else (COLOR_RED if item.status == "error" else COLOR_GREEN))
        bar_col = COLOR_AMBER if item.status == "paused" else (COLOR_RED if item.status == "error" else COLOR_GREEN)
        self._redraw_detail_bar(pct, bar_col)

        dl_str = format_mb_human(item.downloaded_mb)
        tot_str = format_mb_human(item.total_mb) if item.total_mb > 0 else "?"
        self.det_stats["downloaded"].configure(text=f"{dl_str} / {tot_str}" if item.status != "completed" else format_mb_human(item.total_mb or item.downloaded_mb))
        self.det_stats["speed"].configure(text=format_speed(item.speed_mb) if item.status == "downloading" else "—")
        self.det_stats["eta"].configure(text=format_eta(item.eta_sec) if item.status == "downloading" else "—")
        self.det_stats["connections"].configure(text=f"{item.threads} luồng")
        self.det_stats["resumable"].configure(text="Có (HLS)" if item.is_hls else "Có (Range)", fg=COLOR_GREEN)

        save_dir = item.out_dir or os.path.dirname(item.out_file)
        if len(save_dir) > 28:
            save_dir = "..." + save_dir[-25:]
        self.det_stats["save_dir"].configure(text=save_dir)

    def _redraw_detail_bar(self, pct: float = None, color: str = None):
        if pct is None:
            item = self._find_item(self.selected_id) if self.selected_id else None
            pct = item.pct if item else 0.0
            color = COLOR_AMBER if (item and item.status == "paused") else (COLOR_RED if (item and item.status == "error") else COLOR_GREEN)
        self.det_bar.delete("all")
        w = max(self.det_bar.winfo_width(), 100)
        fill_w = int(w * (max(0.0, min(100.0, pct)) / 100.0))
        if fill_w > 0:
            self.det_bar.create_rectangle(0, 0, fill_w, 7, fill=color, outline="")

    # ── Job Queue & Download Execution ────────────────────────────────
    def _find_item(self, item_id: str | None) -> DownloadItem | None:
        if not item_id:
            return None
        for x in self.items:
            if x.id == item_id:
                return x
        return None

    def enqueue_job(self, job: dict):
        if not job.get("url"):
            return
        if "threads" not in job:
            job["threads"] = int(self.cfg.get("threads", 24) or 24)
        if "max_height" not in job:
            job["max_height"] = int(self.cfg.get("max_height", 0) or 0)
        if "output_dir" not in job:
            job["output_dir"] = download_engine.get_output_dir(self.cfg)

        item = DownloadItem(job)
        self.items.insert(0, item)
        self.selected_id = item.id
        self._save_history()
        self._refresh_counts_and_nav()
        self._refresh_list_structure()
        self._start_worker(item)

    def _start_worker(self, item: DownloadItem):
        item.run_seq += 1
        seq = item.run_seq
        cancel_ev = threading.Event()
        pause_ev = threading.Event()
        item.cancel_event = cancel_ev
        item.pause_event = pause_ev
        item.status = "downloading"
        item.status_text = "Đang tải"
        item.speed_mb = 0.0
        item.eta_sec = -1

        def progress_cb(pct=0.0, downloaded_mb=0.0, speed_mb=0.0, detail="", status="downloading", eta_sec=-1, total_mb=0.0):
            if item.run_seq != seq or cancel_ev.is_set():
                return
            self.ui_queue.put(("progress", item.id, seq, {
                "pct": pct,
                "downloaded_mb": downloaded_mb,
                "total_mb": total_mb,
                "speed_mb": speed_mb,
                "detail": detail,
                "status": status,
                "eta_sec": eta_sec,
            }))

        def runner():
            try:
                out_file, subs = download_engine.run_download_job(
                    item.job,
                    progress_cb=progress_cb,
                    cancel_event=cancel_ev,
                    pause_event=pause_ev,
                )
                size_mb = 0.0
                if out_file and os.path.exists(out_file):
                    size_mb = os.path.getsize(out_file) / (1024.0 * 1024.0)
                self.ui_queue.put(("done", item.id, seq, {
                    "out_file": out_file,
                    "sub_files": subs or [],
                    "total_mb": size_mb,
                }))
            except Exception as exc:
                if cancel_ev.is_set():
                    self.ui_queue.put(("cancelled", item.id, seq, {}))
                else:
                    self.ui_queue.put(("error", item.id, seq, {"detail": str(exc)}))

        t = threading.Thread(target=runner, daemon=True)
        item.worker_thread = t
        t.start()
        self._update_row_visuals(item)
        self._refresh_counts_and_nav()
        self._refresh_detail_panel()

    def _pause_item(self, item: DownloadItem):
        if item.status == "downloading":
            item.pause_event.set()
            item.status = "paused"
            item.status_text = "Tạm dừng"
            item.speed_mb = 0.0
            self._update_row_visuals(item)
            self._refresh_counts_and_nav()
            self._refresh_detail_panel()
            self._save_history()

    def _resume_item(self, item: DownloadItem):
        if item.status == "paused" and item.worker_thread and item.worker_thread.is_alive():
            item.pause_event.clear()
            item.status = "downloading"
            item.status_text = "Đang tải"
            self._update_row_visuals(item)
            self._refresh_counts_and_nav()
            self._refresh_detail_panel()
        elif item.status in ("paused", "error", "queued", "cancelled"):
            self._start_worker(item)

    def _restart_item(self, item: DownloadItem):
        old_thread = item.worker_thread
        item.run_seq += 1
        seq_token = item.run_seq
        if item.status in ("downloading", "paused"):
            item.cancel_event.set()
            item.pause_event.clear()

        item.status = "queued"
        item.status_text = "Đang chuẩn bị"
        item.pct = 0.0
        item.downloaded_mb = 0.0
        item.total_mb = 0.0
        item.speed_mb = 0.0
        item.eta_sec = -1
        self._update_row_visuals(item)
        self._refresh_counts_and_nav()
        self._refresh_detail_panel()

        def _prepare_and_start():
            if old_thread and old_thread.is_alive():
                old_thread.join(timeout=2.5)
            self._remove_item_files_sync(item, remove_final=True)
            if self._running and item.run_seq == seq_token and item in self.items:
                self.ui_queue.put(("restart_ready", item.id, seq_token, {}))

        threading.Thread(target=_prepare_and_start, daemon=True).start()

    def _delete_item(self, item: DownloadItem, delete_files: bool = False):
        item.run_seq += 1
        old_thread = item.worker_thread
        if item.status in ("downloading", "paused"):
            item.cancel_event.set()
            item.pause_event.clear()

        if delete_files or item.status != "completed":
            self._cleanup_item_files(item, remove_final=delete_files, wait_thread=old_thread)

        self.items = [x for x in self.items if x.id != item.id]
        if self.selected_id == item.id:
            self.selected_id = self.items[0].id if self.items else None
        self._save_history()
        self._refresh_counts_and_nav()
        self._refresh_list_structure()
        self._refresh_detail_panel()

    def _remove_item_files_sync(self, item: DownloadItem, remove_final: bool = True):
        targets = [item.staging_file]
        if remove_final:
            targets.append(item.out_file)
            targets.extend(item.sub_files or [])
            stem = os.path.splitext(item.out_file)[0]
            for ext in (".srt", ".vtt", ".ass"):
                targets.append(stem + ext)
        for p in targets:
            if p and os.path.exists(p):
                try:
                    os.remove(p)
                except Exception:
                    pass

    def _cleanup_item_files(self, item: DownloadItem, remove_final: bool = True, wait_thread=None):
        def _do_clean():
            if wait_thread and wait_thread.is_alive():
                wait_thread.join(timeout=2.0)
            else:
                time.sleep(0.15)
            self._remove_item_files_sync(item, remove_final=remove_final)

        threading.Thread(target=_do_clean, daemon=True).start()

    # ── Toolbar & Context Actions ─────────────────────────────────────
    def _action_resume_selected(self):
        item = self._find_item(self.selected_id)
        if item:
            self._resume_item(item)

    def _action_pause_selected(self):
        item = self._find_item(self.selected_id)
        if item:
            self._pause_item(item)

    def _action_delete_selected(self, delete_files: bool = False):
        item = self._find_item(self.selected_id)
        if not item:
            return
        if delete_files and item.status == "completed":
            if not messagebox.askyesno("Xác nhận xoá", f"Xoá tệp '{item.final_name}' khỏi ổ cứng và danh sách?", parent=self.root):
                return
        self._delete_item(item, delete_files=delete_files)

    def _action_open_selected_file(self):
        item = self._find_item(self.selected_id)
        if item and os.path.exists(item.out_file):
            open_path_in_os(item.out_file)
        else:
            messagebox.showinfo("Chưa sẵn sàng", "Tệp chưa hoàn tất hoặc không còn trên ổ đĩa.", parent=self.root)

    def _action_open_selected_folder(self):
        item = self._find_item(self.selected_id)
        if item:
            reveal_in_folder(item.out_file, item.out_dir)
        else:
            open_path_in_os(download_engine.get_output_dir(self.cfg))

    def _action_copy_selected_link(self):
        item = self._find_item(self.selected_id)
        if item and item.url:
            self.root.clipboard_clear()
            self.root.clipboard_append(item.url)
            self.status_lbl.configure(text=f"Đã sao chép link: {item.final_name}")

    def _action_resume_all(self):
        for item in self.items:
            if item.status in ("paused", "queued", "error"):
                self._resume_item(item)

    def _action_pause_all(self):
        for item in self.items:
            if item.status == "downloading":
                self._pause_item(item)

    def _action_clear_completed(self):
        self.items = [x for x in self.items if x.status != "completed"]
        if self.selected_id and not self._find_item(self.selected_id):
            self.selected_id = self.items[0].id if self.items else None
        self._save_history()
        self._refresh_counts_and_nav()
        self._refresh_list_structure()
        self._refresh_detail_panel()

    # Context menu helpers
    def _ctx_open_file(self):
        item = self._find_item(self.ctx_item_id)
        if item and os.path.exists(item.out_file):
            open_path_in_os(item.out_file)

    def _ctx_open_folder(self):
        item = self._find_item(self.ctx_item_id)
        if item:
            reveal_in_folder(item.out_file, item.out_dir)

    def _ctx_resume(self):
        item = self._find_item(self.ctx_item_id)
        if item:
            self._resume_item(item)

    def _ctx_pause(self):
        item = self._find_item(self.ctx_item_id)
        if item:
            self._pause_item(item)

    def _ctx_restart(self):
        item = self._find_item(self.ctx_item_id)
        if item:
            self._restart_item(item)

    def _ctx_copy_link(self):
        item = self._find_item(self.ctx_item_id)
        if item and item.url:
            self.root.clipboard_clear()
            self.root.clipboard_append(item.url)
            self.status_lbl.configure(text="Đã sao chép link vào clipboard")

    def _ctx_open_source(self):
        item = self._find_item(self.ctx_item_id)
        if item:
            target = item.page_url or item.url
            if target.startswith(("http://", "https://")):
                webbrowser.open(target)

    def _ctx_delete(self, delete_files: bool):
        item = self._find_item(self.ctx_item_id)
        if not item:
            return
        if delete_files and item.status == "completed":
            if not messagebox.askyesno("Xoá kèm file", f"Xoá vĩnh viễn tệp '{item.final_name}' trên đĩa?", parent=self.root):
                return
        self._delete_item(item, delete_files=delete_files)

    # ── UI Queue, Sparkline & Events ──────────────────────────────────
    def _poll_ui_queue(self):
        changed_nav = False
        selected_dirty = False
        while True:
            try:
                kind, item_id, seq, data = self.ui_queue.get_nowait()
            except queue.Empty:
                break

            if kind == "ipc_add_job":
                if isinstance(data, dict):
                    self.enqueue_job(data)
                    self._bring_to_front()
                continue
            if kind == "ipc_focus":
                self._bring_to_front()
                continue

            item = self._find_item(item_id)
            if not item or seq != item.run_seq:
                continue

            if kind == "restart_ready":
                self._start_worker(item)
                continue

            if kind == "progress":
                item.pct = float(data.get("pct", item.pct) or 0.0)
                item.downloaded_mb = float(data.get("downloaded_mb", item.downloaded_mb) or 0.0)
                explicit_total = float(data.get("total_mb", 0.0) or 0.0)
                if explicit_total > 0:
                    item.total_mb = explicit_total
                elif item.pct > 2.0 and item.downloaded_mb > 0:
                    item.total_mb = item.downloaded_mb / (item.pct / 100.0)
                item.speed_mb = float(data.get("speed_mb", 0.0) or 0.0)
                item.detail = data.get("detail", item.detail)
                eta_val = data.get("eta_sec")
                item.eta_sec = eta_val if eta_val is not None else -1
                raw_status = str(data.get("status") or "Đang tải").strip()
                low_s = raw_status.lower()
                if "tạm dừng" in low_s or low_s == "paused":
                    canon_status = "paused"
                elif "lỗi" in low_s or low_s == "error":
                    canon_status = "error"
                elif "hoàn tất" in low_s or low_s == "completed":
                    canon_status = "completed"
                else:
                    canon_status = "downloading"
                item.status_text = raw_status
                if item.status != canon_status:
                    changed_nav = True
                item.status = canon_status
                self._update_row_visuals(item)
                if item.id == self.selected_id:
                    selected_dirty = True

            elif kind == "done":
                item.status = "completed"
                item.pct = 100.0
                item.speed_mb = 0.0
                item.eta_sec = 0
                if data.get("out_file"):
                    item.out_file = data["out_file"]
                    item.final_name = os.path.basename(item.out_file)
                if data.get("total_mb"):
                    item.total_mb = float(data["total_mb"])
                    item.downloaded_mb = item.total_mb
                item.sub_files = data.get("sub_files", [])
                changed_nav = True
                self._update_row_visuals(item)
                self._save_history()
                if item.id == self.selected_id:
                    selected_dirty = True
                if self.cfg.get("auto_open") and os.path.exists(item.out_file):
                    open_path_in_os(item.out_file)

            elif kind == "error":
                item.status = "error"
                item.speed_mb = 0.0
                item.eta_sec = -1
                item.detail = data.get("detail", "Lỗi tải xuống")
                changed_nav = True
                self._update_row_visuals(item)
                self._save_history()
                if item.id == self.selected_id:
                    selected_dirty = True

            elif kind == "cancelled":
                item.status = "cancelled"
                item.speed_mb = 0.0
                changed_nav = True
                self._update_row_visuals(item)

        if changed_nav:
            self._refresh_counts_and_nav()
        if selected_dirty:
            self._refresh_detail_panel()

        if self._running:
            self.root.after(100, self._poll_ui_queue)

    def _tick_sparkline(self):
        active_items = [x for x in self.items if x.status == "downloading"]
        total_speed = sum(x.speed_mb for x in active_items)
        self.speed_history = self.speed_history[1:] + [total_speed]

        spd_text = format_speed(total_speed) if total_speed > 0 else "0 B/s"
        self.spark_speed_lbl.configure(text=spd_text)

        if active_items:
            self.status_lbl.configure(text=f"Đang tải {len(active_items)} tệp")
            self.status_speed_lbl.configure(text=f"↓ {spd_text}")
        else:
            self.status_lbl.configure(text="Sẵn sàng")
            self.status_speed_lbl.configure(text="")

        c = self.spark_canvas
        c.delete("all")
        w = max(c.winfo_width(), 176)
        h = max(c.winfo_height(), 36)
        max_v = max(max(self.speed_history), 1.0)
        step = w / max(len(self.speed_history) - 1, 1)
        pts = []
        for i, val in enumerate(self.speed_history):
            x = i * step
            y = h - 3 - int((val / max_v) * (h - 8))
            pts.append((x, y))

        # Baseline
        c.create_line(0, h - 2, w, h - 2, fill="#1F2430", width=1)
        # Subtle vertical bars under line
        for x, y in pts:
            if y < h - 3:
                c.create_line(x, y, x, h - 2, fill="#3D2014", width=2)
        # Orange waveform line
        flat = [coord for pt in pts for coord in pt]
        if len(flat) >= 4:
            c.create_line(*flat, fill=ACCENT_ORANGE, width=2, smooth=True)

        if self._running:
            self.root.after(350, self._tick_sparkline)

    # ── Dialogs & Helpers ─────────────────────────────────────────────
    def _open_add_dialog(self):
        AddLinkDialog(self.root, self.cfg, self.enqueue_job)

    def _open_settings_dialog(self):
        SettingsDialog(self.root, self.cfg, self._on_settings_saved)

    def _on_settings_saved(self, new_cfg: dict):
        self.cfg = new_cfg
        self.status_lbl.configure(text="Đã lưu cài đặt")

    def _show_extension_info(self):
        messagebox.showinfo(
            "Tiện ích trình duyệt",
            f"StreamSniffer Native Host đang hoạt động.\n"
            f"• Kết nối IPC cục bộ: 127.0.0.1:{self.ipc_port}\n"
            f"• Hỗ trợ: Google Chrome & Cốc Cốc\n"
            f"• Tự động bắt link M3U8/HLS, MP4 và phụ đề .srt",
            parent=self.root,
        )

    def _focus_search(self, _event=None):
        self.search_entry.focus_set()
        self.search_entry.select_range(0, "end")

    def _on_delete_key(self, event=None):
        focused = self.root.focus_get()
        if isinstance(focused, (tk.Entry, ttk.Entry)):
            return
        self._action_delete_selected(delete_files=False)

    def _on_mousewheel(self, event):
        try:
            if getattr(event, "num", None) == 4:
                self.rows_canvas.yview_scroll(-1, "units")
            elif getattr(event, "num", None) == 5:
                self.rows_canvas.yview_scroll(1, "units")
            elif getattr(event, "delta", 0):
                delta = int(-1 * (event.delta / 120))
                if delta == 0:
                    delta = -1 if event.delta > 0 else 1
                self.rows_canvas.yview_scroll(delta, "units")
        except Exception:
            pass

    # ── History Persistence ───────────────────────────────────────────
    def _load_history(self):
        if not os.path.exists(HISTORY_FILE):
            return
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                records = json.load(f)
            if not isinstance(records, list):
                return
            for rec in records:
                if isinstance(rec, dict) and rec.get("job"):
                    item = DownloadItem(rec["job"], item_id=rec.get("id"), restored=rec)
                    self.items.append(item)
        except Exception:
            pass

    def _save_history(self):
        try:
            data = [x.to_record() for x in self.items[:150]]
            with open(HISTORY_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    # ── Single-Instance TCP IPC Server ────────────────────────────────
    def _start_ipc_server(self):
        self._ipc_srv = None
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            srv.bind(("127.0.0.1", DEFAULT_PORT))
        except Exception:
            srv.bind(("127.0.0.1", 0))
        srv.listen(8)
        self._ipc_srv = srv
        self.ipc_port = srv.getsockname()[1]
        try:
            with open(PORT_FILE, "w", encoding="utf-8") as f:
                f.write(str(self.ipc_port))
        except Exception:
            pass
        self.ext_status_lbl.configure(text=f"● Tiện ích: Đã kết nối (Port {self.ipc_port})")

        def server_loop():
            while self._running:
                try:
                    srv.settimeout(0.5)
                    conn, _ = srv.accept()
                except socket.timeout:
                    continue
                except Exception:
                    break

                try:
                    raw = b""
                    while True:
                        chunk = conn.recv(65536)
                        if not chunk:
                            break
                        raw += chunk
                        if b"\n" in raw:
                            break
                    msg = json.loads(raw.decode("utf-8").strip() or "{}")
                    action = msg.get("action")
                    if action == "add_job" and isinstance(msg.get("job"), dict):
                        self.ui_queue.put(("ipc_add_job", None, 0, msg["job"]))
                    elif action == "focus":
                        self.ui_queue.put(("ipc_focus", None, 0, None))
                    conn.sendall(b'{"ok":true}\n')
                except Exception:
                    pass
                finally:
                    try:
                        conn.close()
                    except Exception:
                        pass

        threading.Thread(target=server_loop, daemon=True).start()

    def _bring_to_front(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def _on_close(self):
        self._running = False
        if getattr(self, "_ipc_srv", None):
            try:
                self._ipc_srv.close()
            except Exception:
                pass
        for item in self.items:
            if item.status in ("downloading", "paused"):
                item.cancel_event.set()
                item.pause_event.clear()
        self._save_history()
        try:
            if os.path.exists(PORT_FILE):
                os.remove(PORT_FILE)
        except Exception:
            pass
        self.root.destroy()


def main():
    try:
        enable_windows_dpi_awareness()
        job_file = sys.argv[1] if len(sys.argv) > 1 else None
        root = tk.Tk()
        StreamSnifferApp(root, initial_job_file=job_file)
        root.mainloop()
    except Exception:
        import tempfile
        import traceback

        err = traceback.format_exc()
        log_path = os.path.join(tempfile.gettempdir(), "streamsniffer_gui_error.log")
        try:
            with open(log_path, "w", encoding="utf-8") as f:
                f.write(err)
        except Exception:
            pass
        if sys.platform.startswith("win"):
            try:
                import ctypes

                ctypes.windll.user32.MessageBoxW(
                    0,
                    f"StreamSniffer GUI gap loi khoi tao:\n{err[-600:]}\n\nXem log: {log_path}",
                    "StreamSniffer Error",
                    0x10,
                )
            except Exception:
                pass
        raise


if __name__ == "__main__":
    main()
