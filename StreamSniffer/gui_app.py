import json
import os
import queue
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

sys.dont_write_bytecode = True

from download_engine import (
    cleanup_stale_temp_dirs,
    format_duration,
    get_output_dir,
    load_config,
    run_download_job,
    sanitize_filename,
    save_config,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PORT_FILE = os.path.join(BASE_DIR, "gui_port.txt")
HISTORY_FILE = os.path.join(BASE_DIR, "history.json")
DEFAULT_PORT = 47831


def make_text_bar(pct):
    filled = int(round(max(0.0, min(100.0, pct)) / 10.0))
    return f"[{'█' * filled}{'░' * (10 - filled)}] {pct:5.1f}%"


class StreamSnifferGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("StreamSniffer Downloader (24x HLS & HTTP)")
        self.root.geometry("940x620")
        self.root.minsize(780, 500)
        self.root.configure(bg="#14181f")

        self.cfg = load_config()
        cleanup_stale_temp_dirs(get_output_dir(self.cfg))
        self.ui_queue = queue.Queue()
        self.jobs = {}

        self._setup_styles()
        self._build_ui()
        self._load_history()
        self._start_ipc_server()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(100, self._poll_queue)

        if len(sys.argv) >= 2 and os.path.isfile(sys.argv[1]):
            try:
                with open(sys.argv[1], "r", encoding="utf-8") as f:
                    job = json.load(f)
                os.remove(sys.argv[1])
                self.add_download_job(job)
            except Exception:
                pass

    def _setup_styles(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass

        style.configure(
            "Treeview",
            background="#1b2029",
            foreground="#e6edf3",
            fieldbackground="#1b2029",
            borderwidth=0,
            rowheight=30,
            font=("Segoe UI", 10),
        )
        style.configure(
            "Treeview.Heading",
            background="#232934",
            foreground="#94a3b8",
            relief="flat",
            font=("Segoe UI", 9, "bold"),
        )
        style.map(
            "Treeview",
            background=[("selected", "#0e7490")],
            foreground=[("selected", "#ffffff")],
        )

    def _build_ui(self):
        # Top: Paste URL bar
        top_frame = tk.Frame(self.root, bg="#1b2029", padx=12, pady=10)
        top_frame.pack(fill=tk.X)

        tk.Label(
            top_frame,
            text="Link URL (.m3u8 / .mp4):",
            bg="#1b2029",
            fg="#94a3b8",
            font=("Segoe UI", 9, "bold"),
        ).pack(side=tk.LEFT, padx=(0, 8))

        self.url_var = tk.StringVar()
        self.url_entry = tk.Entry(
            top_frame,
            textvariable=self.url_var,
            bg="#0f1318",
            fg="#e6edf3",
            insertbackground="#38bdf8",
            relief=tk.FLAT,
            font=("Segoe UI", 10),
        )
        self.url_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=5, padx=(0, 8))
        self.url_entry.bind("<Return>", lambda _e: self._on_manual_add())

        tk.Label(
            top_frame,
            text="Tên file:",
            bg="#1b2029",
            fg="#94a3b8",
            font=("Segoe UI", 9),
        ).pack(side=tk.LEFT, padx=(0, 5))

        self.name_var = tk.StringVar()
        self.name_entry = tk.Entry(
            top_frame,
            textvariable=self.name_var,
            width=22,
            bg="#0f1318",
            fg="#e6edf3",
            insertbackground="#38bdf8",
            relief=tk.FLAT,
            font=("Segoe UI", 10),
        )
        self.name_entry.pack(side=tk.LEFT, ipady=5, padx=(0, 8))

        tk.Button(
            top_frame,
            text="⬇ Tải ngay",
            command=self._on_manual_add,
            bg="#06b6d4",
            fg="#06202a",
            activebackground="#22d3ee",
            relief=tk.FLAT,
            font=("Segoe UI", 9, "bold"),
            padx=14,
            pady=5,
            cursor="hand2",
        ).pack(side=tk.LEFT)

        # Settings bar
        cfg_frame = tk.Frame(self.root, bg="#14181f", padx=12, pady=8)
        cfg_frame.pack(fill=tk.X)

        self.path_var = tk.StringVar(value=f"Lưu tại: {get_output_dir(self.cfg)}")
        tk.Label(
            cfg_frame,
            textvariable=self.path_var,
            bg="#14181f",
            fg="#cbd5e1",
            font=("Segoe UI", 9),
            anchor="w",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)

        tk.Button(
            cfg_frame,
            text="📁 Đổi thư mục",
            command=self._choose_folder,
            bg="#262d38",
            fg="#38bdf8",
            relief=tk.FLAT,
            font=("Segoe UI", 9, "bold"),
            padx=10,
            pady=3,
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=(8, 6))

        tk.Label(
            cfg_frame,
            text="Chất lượng:",
            bg="#14181f",
            fg="#94a3b8",
            font=("Segoe UI", 9),
        ).pack(side=tk.LEFT, padx=(6, 4))

        self._quality_map = {
            "Tốt nhất (4K/2K)": 0,
            "Tối đa 2K (1440p)": 1440,
            "Tối đa 1080p": 1080,
            "Tối đa 720p": 720,
            "Tối đa 480p": 480,
        }
        cur_mh = int(self.cfg.get("max_height", 0))
        cur_q_label = next(
            (k for k, v in self._quality_map.items() if v == cur_mh),
            "Tốt nhất (4K/2K)",
        )
        self.quality_var = tk.StringVar(value=cur_q_label)
        quality_cb = ttk.Combobox(
            cfg_frame,
            textvariable=self.quality_var,
            values=list(self._quality_map.keys()),
            width=16,
            state="readonly",
        )
        quality_cb.pack(side=tk.LEFT, padx=(0, 8))
        quality_cb.bind("<<ComboboxSelected>>", lambda _e: self._save_ui_settings())

        tk.Label(
            cfg_frame,
            text="Luồng:",
            bg="#14181f",
            fg="#94a3b8",
            font=("Segoe UI", 9),
        ).pack(side=tk.LEFT, padx=(4, 4))

        self.threads_var = tk.StringVar(value=str(self.cfg.get("threads", 24)))
        threads_cb = ttk.Combobox(
            cfg_frame,
            textvariable=self.threads_var,
            values=["8", "16", "24", "32"],
            width=4,
            state="readonly",
        )
        threads_cb.pack(side=tk.LEFT, padx=(0, 10))
        threads_cb.bind("<<ComboboxSelected>>", lambda _e: self._save_ui_settings())

        self.auto_open_var = tk.BooleanVar(value=bool(self.cfg.get("auto_open", True)))
        tk.Checkbutton(
            cfg_frame,
            text="Tự mở khi xong",
            variable=self.auto_open_var,
            command=self._save_ui_settings,
            bg="#14181f",
            fg="#cbd5e1",
            selectcolor="#0f1318",
            activebackground="#14181f",
            activeforeground="#ffffff",
            font=("Segoe UI", 9),
        ).pack(side=tk.LEFT)

        # Download table
        table_frame = tk.Frame(self.root, bg="#14181f", padx=12)
        table_frame.pack(fill=tk.BOTH, expand=True)

        cols = ("name", "status", "progress", "speed", "detail")
        self.tree = ttk.Treeview(table_frame, columns=cols, show="headings", selectmode="browse")
        self.tree.heading("name", text="Tên file")
        self.tree.heading("status", text="Trạng thái")
        self.tree.heading("progress", text="Tiến độ")
        self.tree.heading("speed", text="Tốc độ")
        self.tree.heading("detail", text="Dung lượng / Chi tiết")

        self.tree.column("name", width=290, anchor="w")
        self.tree.column("status", width=110, anchor="center")
        self.tree.column("progress", width=145, anchor="center")
        self.tree.column("speed", width=95, anchor="center")
        self.tree.column("detail", width=240, anchor="w")

        vsb = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vsb.pack(side=tk.RIGHT, fill=tk.Y)

        self.tree.bind("<Double-1>", lambda _e: self._open_selected_file())
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._refresh_idm_panel())

        # IDM-Style Live Progress Panel
        idm_frame = tk.Frame(
            self.root,
            bg="#191f28",
            padx=14,
            pady=10,
            highlightbackground="#2d3748",
            highlightthickness=1,
        )
        idm_frame.pack(fill=tk.X, padx=12, pady=(8, 4))

        idm_top = tk.Frame(idm_frame, bg="#191f28")
        idm_top.pack(fill=tk.X)

        self.idm_title_var = tk.StringVar(value="Chưa có tác vụ nào đang chọn")
        tk.Label(
            idm_top,
            textvariable=self.idm_title_var,
            bg="#191f28",
            fg="#f1f5f9",
            font=("Segoe UI", 10, "bold"),
            anchor="w",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)

        self.idm_status_var = tk.StringVar(value="")
        tk.Label(
            idm_top,
            textvariable=self.idm_status_var,
            bg="#191f28",
            fg="#38bdf8",
            font=("Segoe UI", 9, "bold"),
            anchor="e",
        ).pack(side=tk.RIGHT)

        # Graphical IDM Progress Bar Canvas
        self.pbar_canvas = tk.Canvas(
            idm_frame,
            height=24,
            bg="#0d1117",
            highlightthickness=1,
            highlightbackground="#334155",
        )
        self.pbar_canvas.pack(fill=tk.X, pady=(7, 7))
        self.pbar_canvas.bind("<Configure>", lambda _e: self._draw_progress_bar())
        self._bar_pct = 0.0
        self._bar_color = "#06b6d4"

        # Real-time IDM stats row
        idm_stats = tk.Frame(idm_frame, bg="#191f28")
        idm_stats.pack(fill=tk.X)

        self.idm_speed_var = tk.StringVar(value="Tốc độ: 0.0 MB/s")
        self.idm_size_var = tk.StringVar(value="Đã tải: 0.0 MB")
        self.idm_eta_var = tk.StringVar(value="Còn lại: --:--")
        self.idm_detail_var = tk.StringVar(value="")

        tk.Label(
            idm_stats,
            textvariable=self.idm_speed_var,
            bg="#191f28",
            fg="#22d3ee",
            font=("Segoe UI", 9, "bold"),
            width=20,
            anchor="w",
        ).pack(side=tk.LEFT)

        tk.Label(
            idm_stats,
            textvariable=self.idm_size_var,
            bg="#191f28",
            fg="#cbd5e1",
            font=("Segoe UI", 9),
            width=18,
            anchor="w",
        ).pack(side=tk.LEFT)

        tk.Label(
            idm_stats,
            textvariable=self.idm_eta_var,
            bg="#191f28",
            fg="#fbbf24",
            font=("Segoe UI", 9),
            width=16,
            anchor="w",
        ).pack(side=tk.LEFT)

        tk.Label(
            idm_stats,
            textvariable=self.idm_detail_var,
            bg="#191f28",
            fg="#94a3b8",
            font=("Segoe UI", 9),
            anchor="e",
        ).pack(side=tk.RIGHT, fill=tk.X, expand=True)

        # Bottom action buttons
        bot_frame = tk.Frame(self.root, bg="#1b2029", padx=12, pady=10)
        bot_frame.pack(fill=tk.X)

        self.pause_btn = tk.Button(
            bot_frame,
            text="⏸ Tạm dừng",
            command=self._toggle_pause_resume,
            bg="#0284c7",
            fg="#ffffff",
            relief=tk.FLAT,
            font=("Segoe UI", 9, "bold"),
            padx=11,
            pady=5,
            cursor="hand2",
        )
        self.pause_btn.pack(side=tk.LEFT, padx=(0, 8))

        btn_specs = [
            ("▶ Mở phim", self._open_selected_file, "#10b981", "#03261b"),
            ("📂 Mở thư mục", self._open_selected_folder, "#262d38", "#e2e8f0"),
            ("⏹ Hủy tải", self._cancel_selected, "#f59e0b", "#2a1602"),
            ("🗑️ Xóa file", self._delete_selected, "#ef4444", "#ffffff"),
            ("🧹 Dọn danh sách", self._clear_finished, "#262d38", "#94a3b8"),
        ]
        for text, cmd, bg, fg in btn_specs:
            tk.Button(
                bot_frame,
                text=text,
                command=cmd,
                bg=bg,
                fg=fg,
                relief=tk.FLAT,
                font=("Segoe UI", 9, "bold"),
                padx=11,
                pady=5,
                cursor="hand2",
            ).pack(side=tk.LEFT, padx=(0, 8))

        self.footer_var = tk.StringVar(value="Sẵn sàng nhận link từ Chrome / Cốc Cốc hoặc dán trực tiếp ở trên.")
        tk.Label(
            bot_frame,
            textvariable=self.footer_var,
            bg="#1b2029",
            fg="#94a3b8",
            font=("Segoe UI", 9),
            anchor="e",
        ).pack(side=tk.RIGHT, fill=tk.X, expand=True)

    def _draw_progress_bar(self):
        c = self.pbar_canvas
        c.delete("all")
        w = max(c.winfo_width(), 10)
        h = max(c.winfo_height(), 20)
        pct = max(0.0, min(100.0, self._bar_pct))
        fill_w = int((w - 2) * (pct / 100.0))
        if fill_w > 0:
            c.create_rectangle(1, 1, 1 + fill_w, h - 1, fill=self._bar_color, width=0)
        c.create_text(
            w // 2,
            h // 2,
            text=f"{pct:.1f}%",
            fill="#ffffff",
            font=("Segoe UI", 9, "bold"),
        )

    def _sync_pause_button(self, rec):
        if rec and rec.get("status") == "running" and rec["pause_event"].is_set():
            self.pause_btn.config(text="▶ Tiếp tục", bg="#10b981", fg="#03261b")
        elif rec and rec.get("status") == "error" and rec.get("job", {}).get("url"):
            self.pause_btn.config(text="🔄 Tải lại", bg="#10b981", fg="#03261b")
        else:
            self.pause_btn.config(text="⏸ Tạm dừng", bg="#0284c7", fg="#ffffff")

    def _refresh_idm_panel(self):
        _, rec = self._get_selected_rec()
        self._sync_pause_button(rec)
        if not rec:
            self.idm_title_var.set("Chưa có tác vụ nào đang chọn")
            self.idm_status_var.set("")
            self.idm_speed_var.set("Tốc độ: 0.0 MB/s")
            self.idm_size_var.set("Đã tải: 0.0 MB")
            self.idm_eta_var.set("Còn lại: --:--")
            self.idm_detail_var.set("")
            self._bar_pct = 0.0
            self._bar_color = "#06b6d4"
            self._draw_progress_bar()
            return

        is_paused = rec.get("status") == "running" and rec["pause_event"].is_set()
        self.idm_title_var.set(f"{rec['filename']}.mp4")
        self.idm_status_var.set("Tạm dừng" if is_paused else rec.get("status_label", rec.get("status", "")))
        speed = 0.0 if is_paused else rec.get("speed_mb", 0.0)
        dl_mb = rec.get("downloaded_mb", 0.0)
        eta = rec.get("eta_sec")
        pct = rec.get("pct", 0.0)

        self.idm_speed_var.set(f"Tốc độ: {speed:.2f} MB/s" if speed > 0 else "Tốc độ: -")
        self.idm_size_var.set(f"Đã tải: {dl_mb:.1f} MB")
        if not is_paused and eta is not None and eta > 0 and rec.get("status") == "running":
            self.idm_eta_var.set(f"Còn lại: {format_duration(eta)}")
        elif rec.get("status") == "done":
            self.idm_eta_var.set("Còn lại: 00:00")
        else:
            self.idm_eta_var.set("Còn lại: --:--")
        self.idm_detail_var.set(rec.get("detail", ""))

        self._bar_pct = pct
        if rec.get("status") == "done":
            self._bar_color = "#10b981"
        elif rec.get("status") == "error":
            self._bar_color = "#ef4444"
        elif is_paused:
            self._bar_color = "#f59e0b"
        else:
            self._bar_color = "#06b6d4"
        self._draw_progress_bar()

    def _save_ui_settings(self):
        self.cfg["auto_open"] = bool(self.auto_open_var.get())
        self.cfg["max_height"] = self._quality_map.get(self.quality_var.get(), 0)
        try:
            self.cfg["threads"] = int(self.threads_var.get())
        except ValueError:
            self.cfg["threads"] = 24
        save_config(self.cfg)

    def _choose_folder(self):
        cur = get_output_dir(self.cfg)
        chosen = filedialog.askdirectory(initialdir=cur, title="Chọn thư mục lưu phim")
        if chosen:
            self.cfg["output_dir"] = os.path.abspath(chosen)
            save_config(self.cfg)
            self.path_var.set(f"Lưu tại: {self.cfg['output_dir']}")
            self.footer_var.set(f"Đã đổi thư mục lưu: {self.cfg['output_dir']}")

    def _on_manual_add(self):
        url = self.url_var.get().strip()
        if not url:
            messagebox.showwarning("Thiếu URL", "Hãy dán link .m3u8 hoặc .mp4 vào ô URL.")
            return
        name = self.name_var.get().strip() or f"video_{int(time.time())}"
        stream_type = "HLS" if ".m3u8" in url.lower() else "HTTP"
        self.url_var.set("")
        self.name_var.set("")
        self.add_download_job(
            {
                "url": url,
                "filename": name,
                "streamType": stream_type,
                "headers": {},
                "subtitles": [],
            }
        )

    def add_download_job(self, job):
        filename = sanitize_filename(job.get("filename", "video"))
        item_id = f"job_{int(time.time() * 1000)}_{len(self.jobs)}"
        cancel_event = threading.Event()
        pause_event = threading.Event()
        sub_tag = " (+sub)" if job.get("subtitles") else ""

        self.tree.insert(
            "",
            0,
            iid=item_id,
            values=(f"{filename}.mp4{sub_tag}", "Đang chờ...", make_text_bar(0.0), "-", "Đang khởi tạo"),
        )

        rec = {
            "id": item_id,
            "job": job,
            "filename": filename,
            "out_file": os.path.join(get_output_dir(self.cfg), f"{filename}.mp4"),
            "status": "running",
            "status_label": "Đang khởi tạo",
            "pct": 0.0,
            "downloaded_mb": 0.0,
            "speed_mb": 0.0,
            "eta_sec": None,
            "detail": "Đang kết nối...",
            "cancel_event": cancel_event,
            "pause_event": pause_event,
        }
        self.jobs[item_id] = rec
        self.tree.selection_set(item_id)
        self._refresh_idm_panel()
        self.footer_var.set(f"Đang tải: {filename}.mp4")

        t = threading.Thread(target=self._worker, args=(item_id,), daemon=True)
        rec["thread"] = t
        t.start()

    def _worker(self, item_id):
        rec = self.jobs[item_id]
        job = dict(rec["job"])
        job["threads"] = int(self.cfg.get("threads", 24))
        job.setdefault("max_height", int(self.cfg.get("max_height", 0)))
        cancel_event = rec["cancel_event"]
        pause_event = rec["pause_event"]

        def on_progress(pct, downloaded_mb, speed_mb, detail, status, eta_sec=None):
            self.ui_queue.put(
                ("progress", item_id, status, pct, downloaded_mb, speed_mb, detail, eta_sec)
            )

        try:
            out_file, saved_subs = run_download_job(
                job, progress_cb=on_progress, cancel_event=cancel_event, pause_event=pause_event
            )
            size_mb = os.path.getsize(out_file) / (1024 * 1024) if os.path.exists(out_file) else 0
            sub_info = f" + {len(saved_subs)} sub" if saved_subs else ""
            self.ui_queue.put(
                ("done", item_id, out_file, size_mb, f"{size_mb:.1f} MB{sub_info}")
            )
        except Exception as e:
            if cancel_event.is_set():
                self.ui_queue.put(("cancelled", item_id))
            else:
                self.ui_queue.put(("error", item_id, str(e)))

    def _poll_queue(self):
        selected_iid, _ = self._get_selected_rec()
        need_panel_refresh = False

        try:
            while True:
                msg = self.ui_queue.get_nowait()
                kind = msg[0]
                if kind == "add_job":
                    self.add_download_job(msg[1])
                    self._bring_to_front()
                elif kind == "focus":
                    self._bring_to_front()
                elif kind == "progress":
                    _, item_id, status, pct, dl_mb, speed_mb, detail, eta_sec = msg
                    rec = self.jobs.get(item_id)
                    if rec:
                        is_paused = rec["pause_event"].is_set()
                        is_deleting = rec.get("delete_after_cancel")
                        rec["status_label"] = "Đang xóa..." if is_deleting else ("Tạm dừng" if is_paused else status)
                        rec["pct"] = pct
                        rec["downloaded_mb"] = dl_mb
                        rec["speed_mb"] = 0.0 if (is_paused or is_deleting) else speed_mb
                        rec["detail"] = detail
                        rec["eta_sec"] = None if (is_paused or is_deleting) else eta_sec
                    if self.tree.exists(item_id):
                        vals = list(self.tree.item(item_id, "values"))
                        vals[1] = rec["status_label"] if rec else status
                        vals[2] = make_text_bar(pct)
                        vals[3] = "-" if (rec and (rec["pause_event"].is_set() or rec.get("delete_after_cancel"))) or speed_mb <= 0 else f"{speed_mb:5.2f} MB/s"
                        vals[4] = detail
                        self.tree.item(item_id, values=vals)
                    if item_id == selected_iid:
                        need_panel_refresh = True
                elif kind == "done":
                    _, item_id, out_file, size_mb, detail = msg
                    rec = self.jobs.get(item_id)
                    if rec:
                        rec["status"] = "done"
                        rec["status_label"] = "Hoàn tất"
                        rec["pct"] = 100.0
                        rec["downloaded_mb"] = size_mb
                        rec["speed_mb"] = 0.0
                        rec["eta_sec"] = 0
                        rec["detail"] = detail
                        rec["out_file"] = out_file
                    if self.tree.exists(item_id):
                        vals = list(self.tree.item(item_id, "values"))
                        vals[1], vals[2], vals[3], vals[4] = "Hoàn tất", make_text_bar(100.0), "-", detail
                        self.tree.item(item_id, values=vals)
                    self.footer_var.set(f"Hoàn tất: {os.path.basename(out_file)}")
                    self._save_history()
                    if item_id == selected_iid:
                        need_panel_refresh = True
                    if self.auto_open_var.get() and os.path.isfile(out_file):
                        self._open_path(out_file)
                elif kind == "cancelled":
                    _, item_id = msg
                    rec = self.jobs.get(item_id)
                    self._cleanup_job_disk_files(rec)
                    if rec and rec.get("delete_after_cancel"):
                        if self.tree.exists(item_id):
                            self.tree.delete(item_id)
                        self.jobs.pop(item_id, None)
                        self.footer_var.set("Đã dừng và xóa sạch file đang tải dở!")
                        need_panel_refresh = True
                    else:
                        if rec:
                            rec["status"] = "error"
                            rec["status_label"] = "Đã hủy"
                            rec["speed_mb"] = 0.0
                            rec["pct"] = 0.0
                            rec["detail"] = "Đã hủy & tự xóa file tạm"
                        if self.tree.exists(item_id):
                            vals = list(self.tree.item(item_id, "values"))
                            vals[1], vals[2], vals[3], vals[4] = "Đã hủy", make_text_bar(0.0), "-", "Đã hủy & tự xóa file tạm"
                            self.tree.item(item_id, values=vals)
                        self.footer_var.set("Đã hủy tải và tự xóa sạch file tạm.")
                        if item_id == selected_iid:
                            need_panel_refresh = True
                    self._save_history()
                elif kind == "error":
                    _, item_id, err = msg
                    rec = self.jobs.get(item_id)
                    if rec:
                        rec["status"] = "error"
                        rec["status_label"] = "Lỗi"
                        rec["speed_mb"] = 0.0
                        rec["detail"] = err
                    if self.tree.exists(item_id):
                        vals = list(self.tree.item(item_id, "values"))
                        vals[1], vals[3], vals[4] = "Lỗi", "-", err[:70]
                        self.tree.item(item_id, values=vals)
                    self.footer_var.set(f"Lỗi: {err[:80]}")
                    self._save_history()
                    if item_id == selected_iid:
                        need_panel_refresh = True
        except queue.Empty:
            pass

        if need_panel_refresh:
            self._refresh_idm_panel()
        self.root.after(100, self._poll_queue)

    def _cleanup_job_disk_files(self, rec):
        if not rec:
            return
        out_file = rec.get("out_file")
        candidates = []
        if out_file:
            base, _ = os.path.splitext(out_file)
            candidates.extend([out_file, f"{base}.downloading.mp4", f"{base}.srt"])
            for idx in range(2, 6):
                candidates.append(f"{base}.{idx}.srt")
        for p in candidates:
            try:
                if p and os.path.isfile(p):
                    os.remove(p)
            except Exception:
                pass

    def _bring_to_front(self):
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.attributes("-topmost", True)
            self.root.after(200, lambda: self.root.attributes("-topmost", False))
        except Exception:
            pass

    def _get_selected_rec(self):
        sel = self.tree.selection()
        if not sel:
            return None, None
        iid = sel[0]
        return iid, self.jobs.get(iid)

    def _toggle_pause_resume(self):
        iid, rec = self._get_selected_rec()
        if not rec:
            return
        if rec.get("status") == "running":
            if rec["pause_event"].is_set():
                rec["pause_event"].clear()
                rec["status_label"] = "Đang tiếp tục..."
                if self.tree.exists(iid):
                    vals = list(self.tree.item(iid, "values"))
                    vals[1] = "Đang tiếp tục..."
                    self.tree.item(iid, values=vals)
                self.footer_var.set(f"Tiếp tục tải: {rec['filename']}.mp4")
            else:
                rec["pause_event"].set()
                rec["status_label"] = "Tạm dừng"
                rec["speed_mb"] = 0.0
                if self.tree.exists(iid):
                    vals = list(self.tree.item(iid, "values"))
                    vals[1] = "Tạm dừng"
                    vals[3] = "-"
                    self.tree.item(iid, values=vals)
                self.footer_var.set(f"Đã tạm dừng: {rec['filename']}.mp4")
            self._refresh_idm_panel()
        elif rec.get("status") == "error" and rec.get("job", {}).get("url"):
            rec["cancel_event"] = threading.Event()
            rec["pause_event"] = threading.Event()
            rec["delete_after_cancel"] = False
            rec["status"] = "running"
            rec["status_label"] = "Đang tải lại..."
            rec["pct"] = 0.0
            rec["speed_mb"] = 0.0
            rec["detail"] = "Đang kết nối..."
            if self.tree.exists(iid):
                vals = list(self.tree.item(iid, "values"))
                vals[1], vals[2], vals[3], vals[4] = "Đang tải lại...", make_text_bar(0.0), "-", "Đang kết nối..."
                self.tree.item(iid, values=vals)
            self._refresh_idm_panel()
            t = threading.Thread(target=self._worker, args=(iid,), daemon=True)
            rec["thread"] = t
            t.start()

    def _open_path(self, path):
        try:
            if sys.platform == "win32":
                os.startfile(path)
            else:
                subprocess.Popen(["xdg-open", path])
        except Exception as e:
            messagebox.showerror("Không mở được", str(e))

    def _open_selected_file(self):
        _, rec = self._get_selected_rec()
        if not rec:
            return
        path = rec.get("out_file")
        if path and os.path.isfile(path):
            self._open_path(path)
        else:
            messagebox.showinfo("Chưa sẵn sàng", "File chưa tải xong hoặc đã bị xóa.")

    def _open_selected_folder(self):
        _, rec = self._get_selected_rec()
        path = rec.get("out_file") if rec else None
        if sys.platform == "win32" and path and os.path.isfile(path):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        else:
            self._open_path(get_output_dir(self.cfg))

    def _cancel_selected(self):
        iid, rec = self._get_selected_rec()
        if rec and rec.get("status") == "running":
            rec["cancel_event"].set()
            rec["pause_event"].clear()
            rec["status_label"] = "Đang hủy & xóa tạm..."
            if self.tree.exists(iid):
                vals = list(self.tree.item(iid, "values"))
                vals[1] = "Đang hủy..."
                self.tree.item(iid, values=vals)
            self.footer_var.set("Đang dừng và tự xóa dữ liệu tạm...")
            self._refresh_idm_panel()

    def _delete_selected(self):
        iid, rec = self._get_selected_rec()
        if not iid:
            return
        if rec and rec.get("status") == "running":
            if not messagebox.askyesno(
                "Xóa file đang tải",
                f"Hủy tải và xóa sạch dữ liệu đang tải dở của:\n{rec['filename']}.mp4 ?",
            ):
                return
            rec["delete_after_cancel"] = True
            rec["cancel_event"].set()
            rec["pause_event"].clear()
            rec["status_label"] = "Đang xóa..."
            if self.tree.exists(iid):
                vals = list(self.tree.item(iid, "values"))
                vals[1] = "Đang xóa..."
                self.tree.item(iid, values=vals)
            self.footer_var.set("Đang dừng và xóa sạch file đang tải dở...")
            self._refresh_idm_panel()
            return

        path = rec.get("out_file") if rec else None
        if path and os.path.isfile(path):
            if not messagebox.askyesno("Xóa file", f"Xóa file khỏi ổ đĩa?\n{path}"):
                return
        self._cleanup_job_disk_files(rec)
        if self.tree.exists(iid):
            self.tree.delete(iid)
        self.jobs.pop(iid, None)
        self._save_history()
        self._refresh_idm_panel()
        self.footer_var.set("Đã xóa file khỏi danh sách và ổ đĩa.")

    def _clear_finished(self):
        for iid in list(self.tree.get_children()):
            rec = self.jobs.get(iid)
            if not rec or rec.get("status") != "running":
                self.tree.delete(iid)
                self.jobs.pop(iid, None)
        self._save_history()
        self._refresh_idm_panel()

    def _load_history(self):
        if not os.path.isfile(HISTORY_FILE):
            return
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                items = json.load(f)
            for idx, it in enumerate(items[:25]):
                out_file = it.get("out_file", "")
                if not out_file or not os.path.isfile(out_file):
                    continue
                iid = f"hist_{idx}_{int(time.time())}"
                size_mb = os.path.getsize(out_file) / (1024 * 1024)
                self.tree.insert(
                    "",
                    tk.END,
                    iid=iid,
                    values=(os.path.basename(out_file), "Hoàn tất", make_text_bar(100.0), "-", f"{size_mb:.1f} MB"),
                )
                self.jobs[iid] = {
                    "id": iid,
                    "job": {},
                    "filename": os.path.splitext(os.path.basename(out_file))[0],
                    "out_file": out_file,
                    "status": "done",
                    "status_label": "Hoàn tất",
                    "pct": 100.0,
                    "downloaded_mb": size_mb,
                    "speed_mb": 0.0,
                    "eta_sec": 0,
                    "detail": f"{size_mb:.1f} MB",
                    "cancel_event": threading.Event(),
                    "pause_event": threading.Event(),
                }
        except Exception:
            pass

    def _save_history(self):
        items = []
        for iid in self.tree.get_children():
            rec = self.jobs.get(iid)
            if rec and rec.get("status") == "done" and os.path.isfile(rec.get("out_file", "")):
                items.append({"out_file": rec["out_file"]})
        try:
            with open(HISTORY_FILE, "w", encoding="utf-8") as f:
                json.dump(items[:25], f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _start_ipc_server(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            srv.bind(("127.0.0.1", DEFAULT_PORT))
        except OSError:
            srv.bind(("127.0.0.1", 0))
        port = srv.getsockname()[1]
        srv.listen(8)

        with open(PORT_FILE, "w", encoding="utf-8") as f:
            f.write(str(port))

        def accept_loop():
            while True:
                try:
                    conn, _ = srv.accept()
                    with conn:
                        data = b""
                        while True:
                            chunk = conn.recv(65536)
                            if not chunk:
                                break
                            data += chunk
                            if b"\n" in data:
                                break
                        msg = json.loads(data.decode("utf-8").strip())
                        act = msg.get("action")
                        if act == "add_job":
                            self.ui_queue.put(("add_job", msg.get("job") or {}))
                            conn.sendall(b'{"ok":true}\n')
                        elif act == "focus":
                            self.ui_queue.put(("focus",))
                            conn.sendall(b'{"ok":true}\n')
                        else:
                            conn.sendall(b'{"ok":true}\n')
                except Exception:
                    pass

        threading.Thread(target=accept_loop, daemon=True).start()

    def _on_close(self):
        running_recs = [r for r in self.jobs.values() if r.get("status") == "running"]
        if running_recs:
            if not messagebox.askyesno(
                "Đang tải",
                "Vẫn còn file đang tải (hoặc tạm dừng).\nĐóng app sẽ hủy và tự xóa toàn bộ dữ liệu tải dở?",
            ):
                return
            for r in running_recs:
                r["cancel_event"].set()
                r["pause_event"].clear()
            for r in running_recs:
                th = r.get("thread")
                if th and th.is_alive():
                    th.join(timeout=1.5)
                self._cleanup_job_disk_files(r)
        try:
            if os.path.exists(PORT_FILE):
                os.remove(PORT_FILE)
        except Exception:
            pass
        self.root.destroy()


def main():
    root = tk.Tk()
    StreamSnifferGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
