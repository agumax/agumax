import json
import os
import struct
import subprocess
import sys

if sys.platform == "win32":
    import msvcrt
    msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
    msvcrt.setmode(sys.stdout.fileno(), os.O_BINARY)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")


def load_config():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
            cfg.setdefault("auto_open", True)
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
        # Prefer iLoad.exe or the first non-uninstaller .exe
        candidates = []
        for name in os.listdir(iload_dir):
            lower = name.lower()
            if lower.endswith(".exe") and "unins" not in lower and "update" not in lower:
                full = os.path.join(iload_dir, name)
                if lower == "iload.exe":
                    return full
                candidates.append(full)
        if candidates:
            return candidates[0]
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


def spawn_detached(cmd):
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NEW_CONSOLE
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(cmd, cwd=BASE_DIR, **kwargs)


def _save_subtitles_sync(subtitles, filename, cfg, fallback_headers):
    if not subtitles:
        return []
    import re
    from subtitle_helper import download_subtitle_as_srt

    output_dir = os.path.expanduser(cfg.get("output_dir", "~/Downloads/StreamSniffer"))
    os.makedirs(output_dir, exist_ok=True)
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


def handle_download(msg, cfg):
    url = msg.get("url", "").strip()
    filename = msg.get("filename", "video").strip() or "video"
    stream_type = (msg.get("streamType") or "HTTP").upper()
    mode = (msg.get("mode") or "auto").lower()
    headers = msg.get("headers") or {}
    subtitles = msg.get("subtitles") or []

    if not url:
        return {"ok": False, "error": "URL trống"}

    iload_exe = find_iload_exe(cfg)
    is_hls = stream_type in ("HLS", "M3U8") or ".m3u8" in url.lower()

    # Direct HTTP stream -> iLoad (with header-injecting local proxy in iload_bridge.py)
    if not is_hls and (mode == "iload" or (mode == "auto" and iload_exe)):
        if not iload_exe:
            return {
                "ok": False,
                "error": f"Không tìm thấy file .exe trong {cfg.get('iload_dir')}",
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
        spawn_detached([sys.executable, bridge_script, job_file])
        saved_subs = _save_subtitles_sync(subtitles, filename, cfg, headers)
        sub_note = f" + {os.path.basename(saved_subs[0])}" if saved_subs else ""
        return {
            "ok": True,
            "message": f"Đã gửi sang iLoad ({os.path.basename(iload_exe)}){sub_note}!",
        }

    # HLS / M3U8 -> High-speed multi-threaded downloader
    hls_script = os.path.join(BASE_DIR, "hls_downloader.py")
    job_file = os.path.join(BASE_DIR, f"job_{os.getpid()}.json")
    with open(job_file, "w", encoding="utf-8") as f:
        json.dump(
            {
                "url": url,
                "audioUrl": msg.get("audioUrl", "").strip(),
                "filename": filename,
                "headers": headers,
                "streamType": stream_type,
                "subtitles": subtitles,
            },
            f,
            ensure_ascii=False,
            indent=2,
        )

    spawn_detached([sys.executable, hls_script, job_file])
    sub_note = " + phụ đề .srt" if subtitles else ""
    if mode == "iload" and is_hls:
        return {
            "ok": True,
            "message": f"iLoad chỉ tải file đơn -> Tự chuyển HLS {cfg.get('threads', 24)} luồng{sub_note}!",
        }
    return {
        "ok": True,
        "message": f"Đang tải trọn bộ ({cfg.get('threads', 24)} luồng){sub_note}...",
    }


def _get_output_dir(cfg):
    output_dir = os.path.expanduser(cfg.get("output_dir", "~/Downloads/StreamSniffer"))
    os.makedirs(output_dir, exist_ok=True)
    return os.path.abspath(output_dir)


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
        else:
            send_message({"ok": False, "error": f"Unknown action: {action}"})


if __name__ == "__main__":
    main()
