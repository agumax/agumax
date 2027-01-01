import json
import os
import shutil
import socket
import struct
import subprocess
import sys

sys.dont_write_bytecode = True

if sys.platform == "win32":
    import msvcrt
    msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
    msvcrt.setmode(sys.stdout.fileno(), os.O_BINARY)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
shutil.rmtree(os.path.join(BASE_DIR, "__pycache__"), ignore_errors=True)
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
PORT_FILE = os.path.join(BASE_DIR, "gui_port.txt")


def load_config():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
            cfg.setdefault("auto_open", True)
            cfg.setdefault("threads", 24)
            return cfg
    except Exception:
        return {
            "iload_dir": r"C:\Program Files\iLoad",
            "iload_exe": "",
            "iload_args_template": ["{url}"],
            "output_dir": "~/Downloads/StreamSniffer",
            "auto_open": True,
            "threads": 24,
            "ffmpeg_path": "ffmpeg",
            "n_m3u8dl_re_path": "N_m3u8DL-RE",
        }


def save_config(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def find_iload_exe(cfg):
    explicit = cfg.get("iload_exe", "").strip()
    if explicit and os.path.isfile(explicit):
        return explicit

    iload_dir = cfg.get("iload_dir", r"C:\Program Files\iLoad")
    if os.path.isdir(iload_dir):
        for root_dir, _, files in os.walk(iload_dir):
            for name in files:
                lower = name.lower()
                if lower.endswith(".exe") and "unins" not in lower and "update" not in lower:
                    if lower == "iload.exe":
                        return os.path.join(root_dir, name)
        for root_dir, _, files in os.walk(iload_dir):
            for name in files:
                lower = name.lower()
                if lower.endswith(".exe") and "unins" not in lower and "update" not in lower:
                    return os.path.join(root_dir, name)
    return None


def read_message():
    raw_len = sys.stdin.buffer.read(4)
    if not raw_len or len(raw_len) < 4:
        return None
    msg_len = struct.unpack("<I", raw_len)[0]
    raw_msg = sys.stdin.buffer.read(msg_len)
    if not raw_msg:
        return None
    return json.loads(raw_msg.decode("utf-8"))


def send_message(obj):
    encoded = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    sys.stdout.buffer.write(struct.pack("<I", len(encoded)))
    sys.stdout.buffer.write(encoded)
    sys.stdout.buffer.flush()


def _pythonw_exe():
    if sys.platform == "win32":
        pw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        if os.path.isfile(pw):
            return pw
    return sys.executable


def spawn_detached(cmd, gui=False):
    kwargs = {}
    if sys.platform == "win32":
        if gui:
            kwargs["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            kwargs["creationflags"] = subprocess.CREATE_NEW_CONSOLE
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(cmd, cwd=BASE_DIR, **kwargs)


def _send_to_running_gui(payload):
    if not os.path.isfile(PORT_FILE):
        return False
    try:
        with open(PORT_FILE, "r", encoding="utf-8") as f:
            port = int(f.read().strip())
        with socket.create_connection(("127.0.0.1", port), timeout=1.5) as sock:
            sock.sendall((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
            sock.recv(1024)
        return True
    except Exception:
        try:
            os.remove(PORT_FILE)
        except Exception:
            pass
        return False


def _has_tkinter():
    try:
        import tkinter  # noqa: F401
        return True
    except Exception:
        return False


def _launch_gui_or_console(job):
    if _has_tkinter():
        if _send_to_running_gui({"action": "add_job", "job": job}):
            return "gui_ipc"
        job_file = os.path.join(BASE_DIR, f"job_{os.getpid()}.json")
        with open(job_file, "w", encoding="utf-8") as f:
            json.dump(job, f, ensure_ascii=False, indent=2)
        gui_script = os.path.join(BASE_DIR, "gui_app.py")
        spawn_detached([_pythonw_exe(), "-B", gui_script, job_file], gui=True)
        return "gui_new"

    # Console fallback if tkinter is missing
    job_file = os.path.join(BASE_DIR, f"job_{os.getpid()}.json")
    with open(job_file, "w", encoding="utf-8") as f:
        json.dump(job, f, ensure_ascii=False, indent=2)
    hls_script = os.path.join(BASE_DIR, "hls_downloader.py")
    spawn_detached([sys.executable, "-B", hls_script, job_file], gui=False)
    return "console"


def _save_subtitles_sync(subtitles, filename, cfg, fallback_headers):
    if not subtitles:
        return []
    import re
    from subtitle_helper import download_subtitle_as_srt

    output_dir = _get_output_dir(cfg)
    safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", filename).strip() or "video"
    saved = []
    for idx, sub in enumerate(subtitles):
        sub_url = sub.get("url", "").strip()
        if not sub_url:
            continue
        suffix = "" if idx == 0 else f".{idx + 1}"
        out_srt = os.path.join(output_dir, f"{safe_name}{suffix}.srt")
        sub_headers = sub.get("headers") or fallback_headers or {}
        try:
            if download_subtitle_as_srt(sub_url, sub_headers, out_srt, sub.get("format", "vtt")):
                saved.append(out_srt)
        except Exception:
            pass
    return saved


def _get_output_dir(cfg):
    output_dir = os.path.expanduser(cfg.get("output_dir", "~/Downloads/StreamSniffer"))
    os.makedirs(output_dir, exist_ok=True)
    return os.path.abspath(output_dir)


def handle_download(msg, cfg):
    url = msg.get("url", "").strip()
    filename = msg.get("filename", "video").strip() or "video"
    stream_type = (msg.get("streamType") or "HTTP").upper()
    mode = (msg.get("mode") or "auto").lower()
    headers = msg.get("headers") or {}
    subtitles = msg.get("subtitles") or []

    if not url:
        return {"ok": False, "error": "URL trống"}

    is_hls = stream_type in ("HLS", "M3U8") or ".m3u8" in url.lower()

    if mode == "iload":
        iload_exe = find_iload_exe(cfg)
        if not iload_exe:
            return {
                "ok": False,
                "error": f"Không tìm thấy .exe trong {cfg.get('iload_dir')} — hãy dùng nút Download để tải bằng App nội bộ!",
            }
        if is_hls:
            # iLoad cannot parse M3U8 playlists -> route cleanly to built-in GUI downloader
            job = {
                "url": url,
                "audioUrl": msg.get("audioUrl", "").strip(),
                "pageUrl": msg.get("pageUrl", "").strip(),
                "filename": filename,
                "headers": headers,
                "streamType": stream_type,
                "subtitles": subtitles,
            }
            _launch_gui_or_console(job)
            return {
                "ok": True,
                "message": "iLoad không đọc được .m3u8 -> Đã mở trong StreamSniffer App!",
            }

        bridge_script = os.path.join(BASE_DIR, "iload_bridge.py")
        job_file = os.path.join(BASE_DIR, f"job_iload_{os.getpid()}.json")
        with open(job_file, "w", encoding="utf-8") as f:
            json.dump(
                {"url": url, "filename": filename, "headers": headers},
                f,
                ensure_ascii=False,
                indent=2,
            )
        spawn_detached([sys.executable, bridge_script, job_file], gui=False)
        _save_subtitles_sync(subtitles, filename, cfg, headers)
        return {
            "ok": True,
            "message": f"Đã gửi sang {os.path.basename(iload_exe)}!",
        }

    # Default "auto": always use our unified StreamSniffer Downloader GUI (HLS + HTTP multi-thread)
    job = {
        "url": url,
        "audioUrl": msg.get("audioUrl", "").strip(),
        "pageUrl": msg.get("pageUrl", "").strip(),
        "filename": filename,
        "headers": headers,
        "streamType": stream_type,
        "subtitles": subtitles,
    }
    target = _launch_gui_or_console(job)
    sub_note = " + phụ đề .srt" if subtitles else ""
    if target.startswith("gui"):
        return {
            "ok": True,
            "message": f"Đã thêm vào StreamSniffer App ({cfg.get('threads', 24)} luồng){sub_note}!",
        }
    return {
        "ok": True,
        "message": f"Đang tải ({cfg.get('threads', 24)} luồng){sub_note}...",
    }


def _pick_folder_windows(initial_dir):
    if sys.platform != "win32":
        return None
    ps_script = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        "$f = New-Object System.Windows.Forms.Form; $f.TopMost = $true; "
        "$d = New-Object System.Windows.Forms.FolderBrowserDialog; "
        "$d.Description = 'Chon thu muc luu phim StreamSniffer'; "
        "$d.SelectedPath = $env:SS_INIT_DIR; "
        "if ($d.ShowDialog($f) -eq 'OK') { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8; Write-Output $d.SelectedPath }"
    )
    env = dict(os.environ)
    env["SS_INIT_DIR"] = initial_dir
    res = subprocess.run(
        ["powershell", "-NoProfile", "-STA", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=120,
    )
    chosen = (res.stdout or "").strip()
    return chosen if chosen and os.path.isdir(chosen) else None


def main():
    while True:
        msg = read_message()
        if msg is None:
            break
        cfg = load_config()
        action = msg.get("action")
        if action == "ping":
            iload_exe = find_iload_exe(cfg)
            send_message(
                {
                    "ok": True,
                    "iload_found": bool(iload_exe),
                    "iload_path": iload_exe or "",
                    "output_dir": _get_output_dir(cfg),
                    "auto_open": bool(cfg.get("auto_open", True)),
                }
            )
        elif action == "open_gui":
            if not _has_tkinter():
                send_message({"ok": False, "error": "Python thiếu thư viện tkinter"})
            else:
                if not _send_to_running_gui({"action": "focus"}):
                    gui_script = os.path.join(BASE_DIR, "gui_app.py")
                    spawn_detached([_pythonw_exe(), "-B", gui_script], gui=True)
                send_message({"ok": True, "message": "Đã mở StreamSniffer Downloader!"})
        elif action == "download":
            res = handle_download(msg, cfg)
            send_message(res)
        elif action == "download_subtitle":
            sub_url = msg.get("url", "").strip()
            filename = msg.get("filename", "subtitle").strip() or "subtitle"
            headers = msg.get("headers") or {}
            saved = _save_subtitles_sync(
                [{"url": sub_url, "format": msg.get("format", "vtt"), "headers": headers}],
                filename,
                cfg,
                headers,
            )
            if saved:
                send_message({"ok": True, "message": f"Đã lưu {os.path.basename(saved[0])}!"})
            else:
                send_message({"ok": False, "error": "Không tải được phụ đề"})
        elif action == "choose_folder":
            try:
                chosen = _pick_folder_windows(_get_output_dir(cfg))
                if chosen:
                    cfg["output_dir"] = chosen
                    save_config(cfg)
                    send_message({"ok": True, "output_dir": chosen, "message": f"Đã đổi nơi lưu: {chosen}"})
                else:
                    send_message({"ok": False, "cancelled": True, "output_dir": _get_output_dir(cfg)})
            except Exception as e:
                send_message({"ok": False, "error": str(e)})
        elif action == "set_settings":
            if "auto_open" in msg and msg["auto_open"] is not None:
                cfg["auto_open"] = bool(msg["auto_open"])
            save_config(cfg)
            send_message({"ok": True, "auto_open": bool(cfg.get("auto_open", True))})
        elif action == "open_folder":
            out_dir = _get_output_dir(cfg)
            try:
                if sys.platform == "win32":
                    os.startfile(out_dir)
                else:
                    subprocess.Popen(["xdg-open", out_dir])
                send_message({"ok": True, "message": f"Đã mở: {out_dir}"})
            except Exception as e:
                send_message({"ok": False, "error": str(e)})
        elif action == "list_downloads":
            out_dir = _get_output_dir(cfg)
            files = []
            try:
                for name in os.listdir(out_dir):
                    full = os.path.join(out_dir, name)
                    if os.path.isfile(full):
                        st = os.stat(full)
                        files.append(
                            {
                                "name": name,
                                "size": st.st_size,
                                "mtime": st.st_mtime,
                                "partial": ".downloading." in name,
                            }
                        )
                files.sort(key=lambda x: x["mtime"], reverse=True)
                send_message({"ok": True, "output_dir": out_dir, "files": files[:50]})
            except Exception as e:
                send_message({"ok": False, "error": str(e)})
        elif action == "delete_file":
            out_dir = _get_output_dir(cfg)
            name = os.path.basename(msg.get("filename", ""))
            target = os.path.abspath(os.path.join(out_dir, name))
            if not name or not target.startswith(out_dir + os.sep) or not os.path.isfile(target):
                send_message({"ok": False, "error": "Không tìm thấy file để xóa"})
            else:
                try:
                    os.remove(target)
                    send_message({"ok": True, "message": f"Đã xóa {name}"})
                except Exception as e:
                    send_message({"ok": False, "error": str(e)})
        elif action == "clean_temp":
            from download_engine import cleanup_stale_temp_dirs
            out_dir = _get_output_dir(cfg)
            removed = cleanup_stale_temp_dirs(out_dir)
            send_message({"ok": True, "removed": removed, "message": f"Đã dọn {removed} mục tạm/tải dở!"})
        else:
            send_message({"ok": False, "error": f"Unknown action: {action}"})


if __name__ == "__main__":
    main()
