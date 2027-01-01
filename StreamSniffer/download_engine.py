from collections import deque
import concurrent.futures
import glob
import gzip
import http.cookiejar
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import zlib

sys.dont_write_bytecode = True

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")

_COOKIE_JAR = http.cookiejar.CookieJar()
_OPENER = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(_COOKIE_JAR))

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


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


def get_output_dir(cfg=None):
    if cfg is None:
        cfg = load_config()
    out = os.path.abspath(os.path.expanduser(cfg.get("output_dir", "~/Downloads/StreamSniffer")))
    os.makedirs(out, exist_ok=True)
    return out


def resolve_ffmpeg(cfg=None):
    if cfg is None:
        cfg = load_config()
    configured = (cfg.get("ffmpeg_path") or "ffmpeg").strip()
    if configured and os.path.isfile(configured):
        return configured
    found = shutil.which(configured) or shutil.which("ffmpeg")
    if found:
        return found

    if sys.platform == "win32":
        # 1. Read live Registry PATH (in case Chrome inherited an older PATH before winget install)
        reg_dirs = []
        try:
            import winreg
            for hive, subkey in (
                (winreg.HKEY_CURRENT_USER, r"Environment"),
                (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
            ):
                try:
                    with winreg.OpenKey(hive, subkey) as k:
                        val, _ = winreg.QueryValueEx(k, "Path")
                        for p in val.split(";"):
                            p = os.path.expandvars(p.strip())
                            if p:
                                reg_dirs.append(p)
                except Exception:
                    pass
        except Exception:
            pass

        for d in reg_dirs:
            cand = os.path.join(d, "ffmpeg.exe")
            if os.path.isfile(cand):
                os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
                return cand

        # 2. Common Windows FFmpeg paths (WinGet, Chocolately, Scoop, VDH CoApp, manual)
        local_app = os.environ.get("LocalAppData", "")
        prog_files = os.environ.get("ProgramFiles", r"C:\Program Files")
        prog_x86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        prog_data = os.environ.get("ProgramData", r"C:\ProgramData")
        user_prof = os.environ.get("UserProfile", "")

        candidates = [
            os.path.join(BASE_DIR, "ffmpeg.exe"),
            os.path.join(BASE_DIR, "bin", "ffmpeg.exe"),
            os.path.join(local_app, "Microsoft", "WinGet", "Links", "ffmpeg.exe"),
            r"C:\ffmpeg\bin\ffmpeg.exe",
            os.path.join(prog_files, "ffmpeg", "bin", "ffmpeg.exe"),
            os.path.join(prog_x86, "ffmpeg", "bin", "ffmpeg.exe"),
            os.path.join(prog_data, "chocolatey", "bin", "ffmpeg.exe"),
            os.path.join(user_prof, "scoop", "shims", "ffmpeg.exe"),
            os.path.join(prog_files, "net.downloadhelper.coapp", "converter", "build", "win", "64", "ffmpeg.exe"),
            os.path.join(local_app, "Programs", "net.downloadhelper.coapp", "converter", "build", "win", "64", "ffmpeg.exe"),
        ]
        for pat in (
            os.path.join(local_app, "Microsoft", "WinGet", "Packages", "*FFmpeg*", "**", "ffmpeg.exe"),
            os.path.join(prog_files, "*FFmpeg*", "**", "ffmpeg.exe"),
            os.path.join(prog_files, "*DownloadHelper*", "**", "ffmpeg.exe"),
        ):
            candidates.extend(glob.glob(pat, recursive=True))

        for cand in candidates:
            if cand and os.path.isfile(cand):
                d = os.path.dirname(cand)
                os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
                return cand

    return None


def sanitize_filename(name):
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", name or "video")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:120] or "video"


def format_duration(seconds):
    if not seconds or seconds <= 0:
        return "00:00"
    total = int(round(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"


def fetch_bytes(url, headers=None, timeout=25):
    req_headers = dict(headers or {})
    req_headers.setdefault("Accept-Encoding", "gzip, deflate")
    req_headers.setdefault("User-Agent", DEFAULT_UA)
    req = urllib.request.Request(url, headers=req_headers)
    with _OPENER.open(req, timeout=timeout) as resp:
        data = resp.read()
        enc = (resp.headers.get("Content-Encoding") or "").lower()
        if "gzip" in enc:
            data = gzip.decompress(data)
        elif "deflate" in enc:
            try:
                data = zlib.decompress(data)
            except zlib.error:
                data = zlib.decompress(data, -zlib.MAX_WBITS)
        return data


def fetch_text(url, headers=None, timeout=25):
    return fetch_bytes(url, headers, timeout).decode("utf-8", errors="replace")


def pick_best_variant_and_audio(m3u8_text, base_url, max_height=0):
    lines = [l.strip() for l in m3u8_text.splitlines()]
    audio_by_group = {}
    for line in lines:
        if line.startswith("#EXT-X-MEDIA:") and "TYPE=AUDIO" in line:
            uri_m = re.search(r'URI="([^"]+)"', line, re.I)
            grp_m = re.search(r'GROUP-ID="([^"]+)"', line, re.I)
            if uri_m and grp_m:
                gid = grp_m.group(1)
                abs_u = urllib.parse.urljoin(base_url, uri_m.group(1))
                if gid not in audio_by_group or "DEFAULT=YES" in line.upper():
                    audio_by_group[gid] = abs_u

    variants = []
    for i, line in enumerate(lines):
        if line.startswith("#EXT-X-STREAM-INF:"):
            bw_m = re.search(r"BANDWIDTH=(\d+)", line, re.I)
            res_m = re.search(r"RESOLUTION=(\d+)x(\d+)", line, re.I)
            aud_m = re.search(r'AUDIO="([^"]+)"', line, re.I)
            height = int(res_m.group(2)) if res_m else 0
            bw = int(bw_m.group(1)) if bw_m else 0
            aud_url = audio_by_group.get(aud_m.group(1), "") if aud_m else ""
            for j in range(i + 1, len(lines)):
                if lines[j] and not lines[j].startswith("#"):
                    variants.append(
                        (height, bw, urllib.parse.urljoin(base_url, lines[j]), aud_url)
                    )
                    break

    if not variants:
        return base_url, ""
    variants.sort(key=lambda x: (x[0], x[1]), reverse=True)
    if max_height and max_height > 0:
        capped = [v for v in variants if 0 < v[0] <= max_height]
        if capped:
            return capped[0][2], capped[0][3]
        # If all known heights exceed cap, pick the smallest available
        known = [v for v in variants if v[0] > 0]
        if known:
            return known[-1][2], known[-1][3]
    return variants[0][2], variants[0][3]


def _strip_fake_image_wrapper(data):
    """Strip complete PNG (up to IEND+CRC) when CDN wraps encrypted/media payload after a valid PNG header."""
    if len(data) > 64 and data[:8] == b"\x89PNG\r\n\x1a\n":
        iend = data.find(b"IEND\xaeB`\x82", 8, min(len(data), 2 * 1024 * 1024))
        if iend != -1:
            after = iend + 8
            if len(data) - after >= 64:
                return data[after:]
    return data


def _strip_fake_ts_header(data):
    data = _strip_fake_image_wrapper(data)
    if len(data) > 400 and data[0] != 0x47:
        limit = min(2 * 1024 * 1024, len(data) - 377)
        pos = 1
        while pos < limit:
            idx = data.find(b"\x47", pos, limit)
            if idx == -1:
                break
            if data[idx + 188] == 0x47 and data[idx + 376] == 0x47:
                return data[idx:]
            pos = idx + 1
    return data


def _strip_fake_fmp4_header(data):
    data = _strip_fake_image_wrapper(data)
    if len(data) > 32:
        box = data[4:8]
        if box not in (b"ftyp", b"styp", b"sidx", b"moof", b"moov", b"free", b"mdat", b"emsg"):
            limit = min(2 * 1024 * 1024, len(data) - 8)
            best = -1
            for marker in (b"ftyp", b"styp", b"sidx", b"moof", b"moov"):
                pos = 4
                while pos < limit:
                    idx = data.find(marker, pos, limit)
                    if idx == -1:
                        break
                    box_start = idx - 4
                    box_size = int.from_bytes(data[box_start:idx], "big")
                    rem = len(data) - box_start
                    if 8 <= box_size <= rem:
                        nxt_ok = (box_size == rem) or (
                            box_start + box_size + 8 <= len(data)
                            and all(32 <= b <= 126 for b in data[box_start + box_size + 4 : box_start + box_size + 8])
                        )
                        if nxt_ok:
                            if best == -1 or box_start < best:
                                best = box_start
                            break
                    pos = idx + 4
                if best > 0 and marker in (b"ftyp", b"styp"):
                    break
            if best > 0:
                return data[best:]
    return data


def _fetch_bytes_retry(url, headers=None, timeout=25, retries=4):
    last_err = None
    for attempt in range(retries):
        try:
            return fetch_bytes(url, headers, timeout=timeout)
        except Exception as e:
            last_err = e
            time.sleep(0.5 * (attempt + 1))
    raise last_err


def _looks_like_html_error(data):
    head = data[:256].lstrip().lower()
    return (
        head.startswith(b"<!doctype")
        or head.startswith(b"<html")
        or head.startswith(b"<?xml")
        or (head.startswith(b"{") and b'"error"' in head)
    )


def parse_media_playlist(m3u8_text, base_url):
    lines = [l.strip() for l in m3u8_text.splitlines()]
    items = []
    total_duration = 0.0
    pending_range = None
    last_offset = 0
    pending_extinf = None
    keys = []
    maps = []
    has_sample_aes = False
    is_fmp4 = False

    for line in lines:
        if not line:
            continue
        if line.startswith("#EXT-X-MAP:"):
            is_fmp4 = True
            m = re.search(r'URI="([^"]+)"', line)
            if m:
                map_url = urllib.parse.urljoin(base_url, m.group(1))
                map_idx = len(maps)
                maps.append(map_url)
                items.append(("map", map_idx, line))
        elif line.startswith("#EXT-X-KEY:"):
            if "SAMPLE-AES" in line.upper():
                has_sample_aes = True
            m = re.search(r'URI="([^"]+)"', line)
            if m and "METHOD=NONE" not in line.upper():
                key_url = urllib.parse.urljoin(base_url, m.group(1))
                key_idx = len(keys)
                keys.append(key_url)
                items.append(("key", key_idx, line))
            else:
                items.append(("tag", None, line))
        elif line.startswith("#EXT-X-BYTERANGE:"):
            br = line.split(":", 1)[1].strip()
            if "@" in br:
                length_s, offset_s = br.split("@", 1)
                length, offset = int(length_s), int(offset_s)
            else:
                length = int(br)
                offset = last_offset
            pending_range = f"bytes={offset}-{offset + length - 1}"
            last_offset = offset + length
        elif line.startswith("#EXTINF:"):
            try:
                dur = float(line.split(":", 1)[1].split(",")[0])
                total_duration += dur
            except ValueError:
                pass
            pending_extinf = line
        elif line.startswith("#EXT-X-DISCONTINUITY"):
            items.append(("tag", None, line))
        elif not line.startswith("#"):
            seg_url = urllib.parse.urljoin(base_url, line)
            items.append(("seg", (seg_url, pending_range, pending_extinf)))
            pending_range = None
            pending_extinf = None

    seg_count = sum(1 for it in items if it[0] == "seg")
    return {
        "items": items,
        "maps": maps,
        "keys": keys,
        "seg_count": seg_count,
        "total_duration": total_duration,
        "is_fmp4": is_fmp4,
        "has_sample_aes": has_sample_aes,
    }


class SpeedTracker:
    def __init__(self, window_sec=2.0):
        self.window_sec = window_sec
        self.samples = deque()
        self.total_bytes = 0
        self.lock = threading.Lock()

    def add(self, nbytes):
        now = time.monotonic()
        with self.lock:
            self.total_bytes += nbytes
            self.samples.append((now, nbytes))
            cutoff = now - self.window_sec
            while self.samples and self.samples[0][0] < cutoff:
                self.samples.popleft()

    def snapshot(self):
        now = time.monotonic()
        with self.lock:
            cutoff = now - self.window_sec
            while self.samples and self.samples[0][0] < cutoff:
                self.samples.popleft()
            win_bytes = sum(b for _, b in self.samples)
            if self.samples:
                span = max(now - self.samples[0][0], 0.25)
            else:
                span = self.window_sec
            speed_mb = (win_bytes / (1024 * 1024)) / span
            return self.total_bytes, speed_mb


class _PausedInterrupt(Exception):
    pass


def wait_if_paused(pause_event, cancel_event):
    while pause_event and pause_event.is_set():
        if cancel_event and cancel_event.is_set():
            raise RuntimeError("Đã hủy tải")
        time.sleep(0.15)
    if cancel_event and cancel_event.is_set():
        raise RuntimeError("Đã hủy tải")


def _fetch_bytes_streamed(url, headers, on_chunk=None, cancel_event=None, pause_event=None, timeout=25):
    req_headers = dict(headers or {})
    req_headers.setdefault("Accept-Encoding", "gzip, deflate")
    req_headers.setdefault("User-Agent", DEFAULT_UA)
    req = urllib.request.Request(url, headers=req_headers)
    with _OPENER.open(req, timeout=timeout) as resp:
        chunks = []
        while True:
            if cancel_event and cancel_event.is_set():
                raise RuntimeError("Cancelled")
            if pause_event and pause_event.is_set():
                raise _PausedInterrupt()
            buf = resp.read(65536)
            if not buf:
                break
            chunks.append(buf)
            if on_chunk:
                on_chunk(len(buf))
        data = b"".join(chunks)
        enc = (resp.headers.get("Content-Encoding") or "").lower()
        if "gzip" in enc:
            data = gzip.decompress(data)
        elif "deflate" in enc:
            try:
                data = zlib.decompress(data)
            except zlib.error:
                data = zlib.decompress(data, -zlib.MAX_WBITS)
        return data


def _download_segment(idx, seg_url, byte_range, out_path, headers, strip_ts, encrypted, tracker, cancel_event, pause_event=None, retries=4):
    if os.path.isfile(out_path) and os.path.getsize(out_path) > 0:
        return idx, os.path.getsize(out_path), None

    req_headers = dict(headers or {})
    if byte_range:
        req_headers["Range"] = byte_range

    attempt = 0
    while attempt < retries:
        try:
            wait_if_paused(pause_event, cancel_event)
        except RuntimeError:
            return idx, 0, "Cancelled"

        try:
            data = _fetch_bytes_streamed(
                seg_url,
                req_headers,
                on_chunk=tracker.add if tracker else None,
                cancel_event=cancel_event,
                pause_event=pause_event,
                timeout=25,
            )
            if not encrypted and _looks_like_html_error(data):
                raise RuntimeError("Server returned HTML/JSON error")
            if strip_ts and not encrypted:
                data = _strip_fake_ts_header(data)
            elif not strip_ts and not encrypted:
                data = _strip_fake_fmp4_header(data)
            elif encrypted:
                unwrapped = _strip_fake_image_wrapper(data)
                if len(unwrapped) != len(data) and len(unwrapped) % 16 == 0:
                    data = unwrapped
            with open(out_path, "wb") as f:
                f.write(data)
            return idx, len(data), None
        except _PausedInterrupt:
            continue
        except Exception as e:
            attempt += 1
            if attempt >= retries:
                return idx, 0, str(e)
            time.sleep(0.5 * attempt)


def verify_mp4_with_ffprobe(out_file, ffmpeg_bin, expected_duration):
    if not os.path.isfile(out_file) or os.path.getsize(out_file) < 64 * 1024:
        return False, "File quá nhỏ hoặc không tồn tại"

    ffprobe_bin = re.sub(r"ffmpeg(\.exe)?$", r"ffprobe\1", ffmpeg_bin, flags=re.I)
    if not os.path.isfile(ffprobe_bin) and not shutil.which(ffprobe_bin):
        ffprobe_bin = "ffprobe"
    if not os.path.isfile(ffprobe_bin) and not shutil.which(ffprobe_bin):
        return True, "OK"

    try:
        kw = {}
        if sys.platform == "win32":
            kw["creationflags"] = subprocess.CREATE_NO_WINDOW
        res = subprocess.run(
            [
                ffprobe_bin,
                "-v",
                "error",
                "-show_entries",
                "format=duration:stream=codec_type",
                "-of",
                "json",
                out_file,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            **kw,
        )
        if res.returncode != 0:
            return False, f"ffprobe lỗi: {res.stderr.strip()}"
        info = json.loads(res.stdout or "{}")
        streams = info.get("streams") or []
        if not any(s.get("codec_type") == "video" for s in streams):
            return False, "Không tìm thấy luồng video"
        actual_dur = float((info.get("format") or {}).get("duration") or 0)
        if expected_duration > 60 and actual_dur > 0 and actual_dur < expected_duration * 0.75:
            return False, f"Thiếu thời lượng ({format_duration(actual_dur)} / {format_duration(expected_duration)})"
        return True, f"OK ({format_duration(actual_dur)})"
    except Exception:
        return True, "OK"


def _run_ffmpeg_direct(url, audio_url, headers, out_file, ffmpeg_bin, expected_dur=0.0, progress_cb=None, cancel_event=None):
    header_str = "".join(f"{k}: {v}\r\n" for k, v in (headers or {}).items())
    cmd = [
        ffmpeg_bin,
        "-y",
        "-nostats",
        "-progress",
        "pipe:1",
        "-reconnect",
        "1",
        "-reconnect_streamed",
        "1",
        "-reconnect_delay_max",
        "5",
    ]
    if header_str:
        cmd += ["-headers", header_str]
    cmd += ["-i", url]
    if audio_url:
        if header_str:
            cmd += ["-headers", header_str]
        cmd += ["-i", audio_url, "-map", "0:v:0", "-map", "1:a:0?"]
    cmd += ["-c", "copy", "-fflags", "+genpts", "-movflags", "+faststart", "-f", "mp4", out_file]

    kw = {}
    if sys.platform == "win32":
        kw["creationflags"] = subprocess.CREATE_NO_WINDOW

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        **kw,
    )

    stderr_tail = deque(maxlen=25)

    def drain_stderr():
        try:
            for line in proc.stderr:
                s = line.strip()
                if s:
                    stderr_tail.append(s)
        except Exception:
            pass

    err_thread = threading.Thread(target=drain_stderr, daemon=True)
    err_thread.start()

    tracker = SpeedTracker(window_sec=2.5)
    last_total_bytes = 0
    out_sec = 0.0
    start_t = time.monotonic()

    try:
        for raw_line in proc.stdout:
            if cancel_event and cancel_event.is_set():
                proc.terminate()
                raise RuntimeError("Đã hủy tải")
            line = raw_line.strip()
            if line.startswith("total_size="):
                try:
                    cur = int(line.split("=", 1)[1])
                    if cur > last_total_bytes:
                        tracker.add(cur - last_total_bytes)
                        last_total_bytes = cur
                except ValueError:
                    pass
            elif line.startswith("out_time_us="):
                try:
                    out_sec = max(0.0, int(line.split("=", 1)[1]) / 1_000_000.0)
                except ValueError:
                    pass
            elif line.startswith("progress="):
                dl_bytes, speed_mb = tracker.snapshot()
                dl_mb = dl_bytes / (1024 * 1024)
                pct = min(99.0, (out_sec / expected_dur) * 100.0) if expected_dur > 0 else 0.0
                elapsed = max(time.monotonic() - start_t, 0.1)
                eta = (elapsed * (100.0 - pct) / pct) if pct > 1.0 else None
                if progress_cb:
                    progress_cb(
                        pct=pct,
                        downloaded_mb=dl_mb,
                        speed_mb=speed_mb,
                        detail=f"{dl_mb:.1f} MB ({format_duration(out_sec)})",
                        status="FFmpeg Direct",
                        eta_sec=eta,
                    )
        rc = proc.wait()
        err_thread.join(timeout=1.0)
        if rc != 0:
            err_msg = " | ".join(list(stderr_tail)[-4:])
            raise RuntimeError(f"FFmpeg lỗi ({rc}): {err_msg or 'Invalid stream data'}")
    except Exception:
        if proc.poll() is None:
            proc.terminate()
        raise


def _download_track(label, m3u8_text, base_url, headers, work_dir, prefix, threads, progress_cb, cancel_event, pause_event=None):
    parsed = parse_media_playlist(m3u8_text, base_url)
    total = parsed["seg_count"]
    if total == 0:
        raise RuntimeError(f"[{label}] Playlist không có segment nào")
    if parsed["has_sample_aes"]:
        raise RuntimeError(f"[{label}] SAMPLE-AES -> FFmpeg trực tiếp")

    local_maps = {}
    for i, m_url in enumerate(parsed["maps"]):
        m_name = f"{prefix}_init_{i}.mp4"
        m_data = _strip_fake_fmp4_header(_fetch_bytes_retry(m_url, headers, timeout=25))
        with open(os.path.join(work_dir, m_name), "wb") as f:
            f.write(m_data)
        local_maps[i] = m_name

    local_keys = {}
    for i, k_url in enumerate(parsed["keys"]):
        k_name = f"{prefix}_key_{i}.bin"
        k_data = _fetch_bytes_retry(k_url, headers, timeout=25)
        with open(os.path.join(work_dir, k_name), "wb") as f:
            f.write(k_data)
        local_keys[i] = k_name

    encrypted = len(local_keys) > 0
    strip_ts = not parsed["is_fmp4"]
    ext = "m4s" if parsed["is_fmp4"] else "ts"

    seg_jobs = []
    seg_names = {}
    seg_idx = 0
    for it in parsed["items"]:
        if it[0] == "seg":
            seg_url, byte_range, _ = it[1]
            fname = f"{prefix}_seg_{seg_idx:06d}.{ext}"
            seg_names[seg_idx] = fname
            seg_jobs.append((seg_idx, seg_url, byte_range, os.path.join(work_dir, fname)))
            seg_idx += 1

    tracker = SpeedTracker(window_sec=2.0)
    state = {"done": 0, "errors": 0, "finished": False}
    state_lock = threading.Lock()
    start_t = time.monotonic()

    def report_loop():
        while True:
            with state_lock:
                done_c = state["done"]
                finished = state["finished"]
            if finished:
                break
            paused = bool(pause_event and pause_event.is_set())
            dl_bytes, speed_mb = tracker.snapshot()
            total_mb = dl_bytes / (1024 * 1024)
            pct = (done_c / total) * 100.0
            elapsed = max(time.monotonic() - start_t, 0.1)
            eta = (elapsed * (total - done_c) / done_c) if (not paused and done_c >= 3) else None
            if progress_cb:
                progress_cb(
                    pct=pct,
                    downloaded_mb=total_mb,
                    speed_mb=0.0 if paused else speed_mb,
                    detail=f"{done_c}/{total} đoạn ({total_mb:.1f} MB)",
                    status="Tạm dừng" if paused else f"Đang tải {label}",
                    eta_sec=eta,
                )
            time.sleep(0.2)

    rep_thread = threading.Thread(target=report_loop, daemon=True)
    rep_thread.start()

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=threads) as pool:
            futures = [
                pool.submit(
                    _download_segment,
                    idx,
                    s_url,
                    b_range,
                    out_p,
                    headers,
                    strip_ts,
                    encrypted,
                    tracker,
                    cancel_event,
                    pause_event,
                )
                for idx, s_url, b_range, out_p in seg_jobs
            ]
            for fut in concurrent.futures.as_completed(futures):
                if cancel_event and cancel_event.is_set():
                    raise RuntimeError("Đã hủy tải")
                idx, size, err = fut.result()
                with state_lock:
                    state["done"] += 1
                    if err:
                        state["errors"] += 1
    finally:
        with state_lock:
            state["finished"] = True
        rep_thread.join(timeout=1.0)

    if state["errors"] > max(3, int(total * 0.05)):
        raise RuntimeError(f"Lỗi {state['errors']}/{total} đoạn")

    dl_bytes, speed_mb = tracker.snapshot()
    total_mb = dl_bytes / (1024 * 1024)
    if progress_cb:
        progress_cb(
            pct=100.0,
            downloaded_mb=total_mb,
            speed_mb=speed_mb,
            detail=f"{total}/{total} đoạn ({total_mb:.1f} MB)",
            status=f"Xong {label}",
            eta_sec=0,
        )

    # Drop pure decoy segments (e.g. standalone PNG/garbage with zero TS sync bytes or fMP4 boxes)
    # when at least one valid media segment is present
    def _is_valid_media_seg(fpath):
        try:
            with open(fpath, "rb") as sf:
                head = sf.read(64)
            if not head:
                return False
            if parsed["is_fmp4"]:
                return len(head) >= 8 and head[4:8] in (b"ftyp", b"styp", b"sidx", b"moof", b"moov", b"free", b"mdat", b"emsg")
            return head[0] == 0x47
        except Exception:
            return False

    if not encrypted:
        seg_paths = [os.path.join(work_dir, seg_names[i]) for i in range(len(seg_names))]
        valid_flags = [_is_valid_media_seg(p) for p in seg_paths]
        if any(valid_flags) and not all(valid_flags):
            for p, ok in zip(seg_paths, valid_flags):
                if not ok:
                    try:
                        os.remove(p)
                    except Exception:
                        pass

    local_m3u8_name = f"{prefix}_local.m3u8"
    local_m3u8_path = os.path.join(work_dir, local_m3u8_name)
    cur_seg = 0
    with open(local_m3u8_path, "w", encoding="utf-8") as f:
        f.write("#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-PLAYLIST-TYPE:VOD\n#EXT-X-TARGETDURATION:60\n")
        for it in parsed["items"]:
            kind = it[0]
            if kind == "map":
                f.write(f'#EXT-X-MAP:URI="{local_maps[it[1]]}"\n')
            elif kind == "key":
                new_line = re.sub(r'URI="[^"]+"', f'URI="{local_keys[it[1]]}"', it[2])
                f.write(new_line + "\n")
            elif kind == "tag":
                f.write(it[2] + "\n")
            elif kind == "seg":
                _, _, extinf = it[1]
                fname = seg_names[cur_seg]
                fpath = os.path.join(work_dir, fname)
                cur_seg += 1
                if os.path.exists(fpath) and os.path.getsize(fpath) > 0:
                    f.write((extinf or "#EXTINF:10.0,") + "\n")
                    f.write(fname + "\n")
        f.write("#EXT-X-ENDLIST\n")

    return local_m3u8_name, parsed["total_duration"], dl_bytes


def _download_http_multithread(url, headers, out_file, threads, progress_cb, cancel_event, pause_event=None):
    req_headers = dict(headers or {})
    req_headers.setdefault("User-Agent", DEFAULT_UA)

    total_size = 0
    supports_range = False
    try:
        head_req = urllib.request.Request(url, headers=req_headers, method="HEAD")
        with _OPENER.open(head_req, timeout=20) as resp:
            total_size = int(resp.headers.get("Content-Length") or 0)
            supports_range = "bytes" in (resp.headers.get("Accept-Ranges") or "").lower()
    except Exception:
        pass

    if not supports_range or total_size < 2 * 1024 * 1024:
        tracker = SpeedTracker(window_sec=2.0)
        last_emit = 0.0
        downloaded = 0
        while True:
            wait_if_paused(pause_event, cancel_event)
            h = dict(req_headers)
            mode = "wb"
            if supports_range and downloaded > 0:
                h["Range"] = f"bytes={downloaded}-"
                mode = "ab"
            else:
                downloaded = 0

            req = urllib.request.Request(url, headers=h)
            paused_mid = False
            with _OPENER.open(req, timeout=30) as resp, open(out_file, mode) as f:
                if mode == "wb":
                    total_size = total_size or int(resp.headers.get("Content-Length") or 0)
                while True:
                    if cancel_event and cancel_event.is_set():
                        raise RuntimeError("Đã hủy tải")
                    if pause_event and pause_event.is_set():
                        paused_mid = True
                        if progress_cb:
                            dl_mb = downloaded / (1024 * 1024)
                            pct = (downloaded / total_size * 100.0) if total_size > 0 else 0.0
                            progress_cb(pct=pct, downloaded_mb=dl_mb, speed_mb=0.0, detail=f"{dl_mb:.1f} MB", status="Tạm dừng", eta_sec=None)
                        break
                    chunk = resp.read(131072)
                    if not chunk:
                        break
                    f.write(chunk)
                    downloaded += len(chunk)
                    tracker.add(len(chunk))
                    now = time.monotonic()
                    if progress_cb and (now - last_emit) >= 0.2:
                        last_emit = now
                        _, speed_mb = tracker.snapshot()
                        dl_mb = downloaded / (1024 * 1024)
                        pct = (downloaded / total_size * 100.0) if total_size > 0 else 0.0
                        eta = ((total_size - downloaded) / (speed_mb * 1024 * 1024)) if (total_size > downloaded and speed_mb > 0.01) else None
                        progress_cb(
                            pct=pct,
                            downloaded_mb=dl_mb,
                            speed_mb=speed_mb,
                            detail=f"{dl_mb:.1f} MB",
                            status="Đang tải HTTP",
                            eta_sec=eta,
                        )
            if not paused_mid:
                break
        return out_file

    # Multi-part HTTP Range download with byte-level Pause/Resume
    num_parts = min(max(threads, 4), 16)
    part_size = total_size // num_parts
    ranges = []
    for i in range(num_parts):
        s = i * part_size
        e = (total_size - 1) if i == num_parts - 1 else (s + part_size - 1)
        ranges.append((i, s, e))

    tmp_dir = tempfile.mkdtemp(prefix="ss_http_")
    tracker = SpeedTracker(window_sec=2.0)
    state = {"finished": False}
    state_lock = threading.Lock()

    def report_loop():
        while True:
            with state_lock:
                if state["finished"]:
                    break
            paused = bool(pause_event and pause_event.is_set())
            dl, speed_mb = tracker.snapshot()
            dl_mb = dl / (1024 * 1024)
            tot_mb = total_size / (1024 * 1024)
            pct = min(99.5, (dl / total_size) * 100.0)
            eta = ((total_size - dl) / (speed_mb * 1024 * 1024)) if (not paused and total_size > dl and speed_mb > 0.01) else None
            if progress_cb:
                progress_cb(
                    pct=pct,
                    downloaded_mb=dl_mb,
                    speed_mb=0.0 if paused else speed_mb,
                    detail=f"{dl_mb:.1f} / {tot_mb:.1f} MB ({num_parts} luồng)",
                    status="Tạm dừng" if paused else "Đang tải HTTP",
                    eta_sec=eta,
                )
            time.sleep(0.2)

    def fetch_part(idx, start_b, end_b):
        part_path = os.path.join(tmp_dir, f"part_{idx:03d}.bin")
        attempt = 0
        while attempt < 4:
            wait_if_paused(pause_event, cancel_event)
            existing = os.path.getsize(part_path) if os.path.isfile(part_path) else 0
            cur_start = start_b + existing
            if cur_start > end_b:
                return part_path
            h = dict(req_headers)
            h["Range"] = f"bytes={cur_start}-{end_b}"
            try:
                req = urllib.request.Request(url, headers=h)
                mode = "ab" if existing > 0 else "wb"
                paused_mid = False
                with _OPENER.open(req, timeout=30) as resp, open(part_path, mode) as pf:
                    while True:
                        if cancel_event and cancel_event.is_set():
                            raise RuntimeError("Đã hủy tải")
                        if pause_event and pause_event.is_set():
                            paused_mid = True
                            break
                        chunk = resp.read(131072)
                        if not chunk:
                            break
                        pf.write(chunk)
                        tracker.add(len(chunk))
                if not paused_mid:
                    return part_path
            except Exception:
                attempt += 1
                if attempt >= 4:
                    raise
                time.sleep(0.5 * attempt)

    rep_thread = threading.Thread(target=report_loop, daemon=True)
    rep_thread.start()
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=num_parts) as pool:
            part_paths = list(pool.map(lambda r: fetch_part(*r), ranges))
    finally:
        with state_lock:
            state["finished"] = True
        rep_thread.join(timeout=1.0)

    try:
        if progress_cb:
            progress_cb(pct=99.0, downloaded_mb=total_size / (1024 * 1024), speed_mb=0, detail="Đang ghép file...", status="Đang ghép", eta_sec=0)
        with open(out_file, "wb") as out_f:
            for p in part_paths:
                with open(p, "rb") as pf:
                    shutil.copyfileobj(pf, out_f)
        return out_file
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def cleanup_stale_temp_dirs(output_dir=None):
    removed = 0
    tmp_root = tempfile.gettempdir()
    try:
        for name in os.listdir(tmp_root):
            if name.startswith("ss_hls_") or name.startswith("ss_http_"):
                full = os.path.join(tmp_root, name)
                if os.path.isdir(full):
                    shutil.rmtree(full, ignore_errors=True)
                    removed += 1
    except Exception:
        pass
    try:
        for name in os.listdir(BASE_DIR):
            if (name.startswith("job_") or name.startswith("job_iload_")) and name.endswith(".json"):
                try:
                    os.remove(os.path.join(BASE_DIR, name))
                    removed += 1
                except Exception:
                    pass
    except Exception:
        pass
    if output_dir and os.path.isdir(output_dir):
        try:
            for name in os.listdir(output_dir):
                full = os.path.join(output_dir, name)
                if ".downloading." in name and os.path.isfile(full):
                    try:
                        os.remove(full)
                        removed += 1
                    except Exception:
                        pass
                elif (name.startswith("ss_hls_") or name.startswith("ss_http_")) and os.path.isdir(full):
                    shutil.rmtree(full, ignore_errors=True)
                    removed += 1
        except Exception:
            pass
    return removed


def _safe_remove(path):
    try:
        if path and os.path.isfile(path):
            os.remove(path)
    except Exception:
        pass


def resolve_output_names(filename, url, is_hls):
    safe = sanitize_filename(filename)
    if is_hls:
        stem = re.sub(r"\.(mp4|mkv|ts|m3u8)$", "", safe, flags=re.I) or "video"
        return stem, f"{stem}.mp4", f"{stem}.downloading.mp4"

    # Check if filename or URL has a known extension
    m_fn = re.search(r"\.([A-Za-z0-9]{2,5})$", safe)
    if m_fn:
        ext = "." + m_fn.group(1).lower()
        stem = safe[: -len(ext)] or "file"
    else:
        url_path = urllib.parse.urlparse(url).path
        m_url = re.search(r"\.([A-Za-z0-9]{2,5})$", os.path.basename(url_path))
        ext = ("." + m_url.group(1).lower()) if m_url else ".mp4"
        stem = safe
    return stem, f"{stem}{ext}", f"{stem}.downloading{ext}"


def _concat_track_segments(tmp_dir, prefix):
    files = sorted(os.listdir(tmp_dir))
    inits = [os.path.join(tmp_dir, n) for n in files if n.startswith(f"{prefix}_init_")]
    segs = [os.path.join(tmp_dir, n) for n in files if n.startswith(f"{prefix}_seg_")]
    if not segs:
        return None, False
    is_fmp4 = bool(inits) or segs[0].endswith(".m4s")
    out_ext = ".mp4" if is_fmp4 else ".ts"
    concat_path = os.path.join(tmp_dir, f"{prefix}_concat{out_ext}")
    with open(concat_path, "wb") as out_f:
        for p in inits + segs:
            if os.path.isfile(p) and os.path.getsize(p) > 0:
                with open(p, "rb") as pf:
                    shutil.copyfileobj(pf, out_f)
    return concat_path, is_fmp4


def run_download_job(job, progress_cb=None, cancel_event=None, pause_event=None):
    cfg = load_config()
    threads = int(job.get("threads") or cfg.get("threads", 24))
    ffmpeg_bin = cfg.get("ffmpeg_path", "ffmpeg")
    n_m3u8dl = cfg.get("n_m3u8dl_re_path", "N_m3u8DL-RE")
    if job.get("output_dir"):
        output_dir = os.path.abspath(os.path.expanduser(job["output_dir"]))
        os.makedirs(output_dir, exist_ok=True)
    else:
        output_dir = get_output_dir(cfg)

    url = job["url"]
    audio_url = job.get("audioUrl", "")
    stream_type = (job.get("streamType") or "HLS").upper()
    headers = job.get("headers") or {}
    subtitles = job.get("subtitles") or []

    is_hls = stream_type in ("HLS", "M3U8") or ".m3u8" in url.lower()
    stem, final_name, staging_name = resolve_output_names(
        job.get("filename", "video"), url, is_hls
    )
    out_file = os.path.join(output_dir, final_name)
    staging_file = os.path.join(output_dir, staging_name)

    saved_subs = []
    if subtitles:
        from subtitle_helper import download_subtitle_as_srt
        for idx, sub in enumerate(subtitles):
            sub_url = (sub.get("url") or "").strip()
            if not sub_url:
                continue
            suffix = "" if idx == 0 else f".{idx + 1}"
            out_srt = os.path.join(output_dir, f"{stem}{suffix}.srt")
            sub_headers = sub.get("headers") or headers
            try:
                if download_subtitle_as_srt(sub_url, sub_headers, out_srt, sub.get("format", "vtt")):
                    saved_subs.append(out_srt)
            except Exception:
                pass

    try:
        if not is_hls:
            if progress_cb:
                progress_cb(pct=0, downloaded_mb=0, speed_mb=0, detail="Đang kết nối...", status="Đang tải HTTP", eta_sec=None)
            _download_http_multithread(url, headers, staging_file, threads, progress_cb, cancel_event, pause_event)
            if cancel_event and cancel_event.is_set():
                raise RuntimeError("Đã hủy tải")
            os.replace(staging_file, out_file)
            size_mb = os.path.getsize(out_file) / (1024 * 1024)
            if progress_cb:
                progress_cb(pct=100, downloaded_mb=size_mb, speed_mb=0, detail=f"{size_mb:.1f} MB", status="Hoàn tất", eta_sec=0)
            return out_file, saved_subs

        if shutil.which(n_m3u8dl):
            if progress_cb:
                progress_cb(pct=10, downloaded_mb=0, speed_mb=0, detail="Đang chạy N_m3u8DL-RE...", status="Đang tải HLS", eta_sec=None)
            cmd = [
                n_m3u8dl,
                url,
                "--save-dir",
                output_dir,
                "--save-name",
                stem,
                "--thread-count",
                str(threads),
                "--auto-select",
            ]
            for k, v in headers.items():
                cmd += ["-H", f"{k}: {v}"]
            subprocess.run(cmd, check=True)
            size_mb = os.path.getsize(out_file) / (1024 * 1024) if os.path.exists(out_file) else 0
            if progress_cb:
                progress_cb(pct=100, downloaded_mb=size_mb, speed_mb=0, detail=f"{size_mb:.1f} MB", status="Hoàn tất", eta_sec=0)
            return out_file, saved_subs

        ffmpeg_bin = resolve_ffmpeg(cfg)
        if not ffmpeg_bin:
            raise RuntimeError(
                "Chưa tìm thấy ffmpeg.exe! Mở PowerShell thường và chạy: winget install Gyan.FFmpeg"
            )

        if progress_cb:
            progress_cb(pct=0, downloaded_mb=0, speed_mb=0, detail="Đang đọc playlist .m3u8...", status="Đang phân tích", eta_sec=None)

        max_height = int(job.get("max_height") if job.get("max_height") is not None else cfg.get("max_height", 0))
        target_url = url
        text = fetch_text(target_url, headers)
        if "#EXT-X-STREAM-INF" in text:
            target_url, picked_audio = pick_best_variant_and_audio(text, target_url, max_height=max_height)
            if picked_audio and not audio_url:
                audio_url = picked_audio
            text = fetch_text(target_url, headers)

        mux_ok = False
        tracks_downloaded = False
        mux_err = ""
        expected_dur = 0.0

        if text.lstrip().startswith("#EXTM3U"):
            tmp_dir = tempfile.mkdtemp(prefix="ss_hls_", dir=output_dir)
            seg0_magic = ""
            try:
                v_local, expected_dur, v_bytes = _download_track(
                    "Video", text, target_url, headers, tmp_dir, "v", threads, progress_cb, cancel_event, pause_event
                )
                tracks_downloaded = True
                try:
                    v_segs = sorted(n for n in os.listdir(tmp_dir) if n.startswith("v_seg_"))
                    if v_segs:
                        with open(os.path.join(tmp_dir, v_segs[0]), "rb") as sf:
                            seg0_magic = sf.read(16).hex()
                except Exception:
                    pass

                a_local = None
                if audio_url:
                    try:
                        a_text = fetch_text(audio_url, headers)
                        if a_text.lstrip().startswith("#EXTM3U"):
                            a_local, _, _ = _download_track(
                                "Audio", a_text, audio_url, headers, tmp_dir, "a", threads, progress_cb, cancel_event, pause_event
                            )
                    except Exception:
                        pass

                wait_if_paused(pause_event, cancel_event)
                faststart_flags = ["-movflags", "+faststart"] if v_bytes < (1024 * 1024 * 1024) else []
                if progress_cb:
                    progress_cb(
                        pct=99.0,
                        downloaded_mb=v_bytes / (1024 * 1024),
                        speed_mb=0,
                        detail="Đang ghép FFmpeg...",
                        status="Đang ghép MP4",
                        eta_sec=0,
                    )

                kw = {}
                if sys.platform == "win32":
                    kw["creationflags"] = subprocess.CREATE_NO_WINDOW

                def _try_mux(mux_cmd, target_out=None):
                    nonlocal mux_err
                    tgt = target_out or staging_file
                    res = subprocess.run(
                        mux_cmd,
                        cwd=tmp_dir,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        **kw,
                    )
                    if res.returncode == 0:
                        valid, reason = verify_mp4_with_ffprobe(tgt, ffmpeg_bin, expected_dur)
                        if valid:
                            return True
                        fsize = os.path.getsize(tgt) if os.path.isfile(tgt) else 0
                        tail = [l.strip() for l in (res.stderr or "").splitlines() if l.strip()][-3:]
                        mux_err = f"{reason} (size={fsize}B | {' | '.join(tail)})"
                    else:
                        tail = [l.strip() for l in (res.stderr or "").splitlines() if l.strip()][-3:]
                        mux_err = " | ".join(tail) or f"exit {res.returncode}"
                    return False

                cmd = [
                    ffmpeg_bin,
                    "-y",
                    "-allowed_extensions",
                    "ALL",
                    "-protocol_whitelist",
                    "file,crypto,data",
                    "-i",
                    v_local,
                ]
                if a_local:
                    cmd += [
                        "-allowed_extensions",
                        "ALL",
                        "-protocol_whitelist",
                        "file,crypto,data",
                        "-i",
                        a_local,
                        "-map",
                        "0:V:0",
                        "-map",
                        "1:a:0?",
                    ]
                else:
                    cmd += ["-map", "0:V?", "-map", "0:a?"]
                cmd += ["-sn", "-dn", "-c", "copy", "-fflags", "+genpts"] + faststart_flags + ["-f", "mp4", staging_file]
                mux_ok = _try_mux(cmd)

                def _probe_and_mux_real_video(src_v, src_a, hls_flags=False, force_ts=False):
                    ffprobe_bin = re.sub(r"ffmpeg(\.exe)?$", r"ffprobe\1", ffmpeg_bin, flags=re.I)
                    if not (os.path.isfile(ffprobe_bin) or shutil.which(ffprobe_bin)):
                        return False
                    try:
                        p_cmd = [ffprobe_bin, "-v", "error", "-probesize", "50M", "-analyzeduration", "20M"]
                        if hls_flags:
                            p_cmd += ["-allowed_extensions", "ALL", "-protocol_whitelist", "file,crypto,data"]
                        elif force_ts:
                            p_cmd += ["-f", "mpegts"]
                        p_cmd += ["-show_entries", "stream=index,codec_type,codec_name", "-of", "json", src_v]
                        pr = subprocess.run(
                            p_cmd,
                            cwd=tmp_dir,
                            capture_output=True,
                            text=True,
                            encoding="utf-8",
                            errors="replace",
                            timeout=30,
                            **kw,
                        )
                        strms = json.loads(pr.stdout or "{}").get("streams") or []
                        img_codecs = {"apng", "png", "mjpeg", "webp", "bmp", "gif", "tiff"}
                        v_idxs = [
                            s["index"]
                            for s in strms
                            if s.get("codec_type") == "video" and (s.get("codec_name") or "").lower() not in img_codecs
                        ]
                        if not v_idxs:
                            return False
                        base_c = [ffmpeg_bin, "-y", "-probesize", "50M", "-analyzeduration", "20M"]
                        if hls_flags:
                            base_c += ["-allowed_extensions", "ALL", "-protocol_whitelist", "file,crypto,data"]
                        elif force_ts:
                            base_c += ["-fflags", "+genpts+discardcorrupt", "-f", "mpegts"]
                        else:
                            base_c += ["-fflags", "+genpts+discardcorrupt"]
                        base_c += ["-i", src_v]
                        if src_a:
                            if hls_flags:
                                base_c += ["-allowed_extensions", "ALL", "-protocol_whitelist", "file,crypto,data"]
                            elif force_ts:
                                base_c += ["-f", "mpegts"]
                            base_c += ["-i", src_a, "-map", f"0:{v_idxs[0]}", "-map", "1:a:0?"]
                        else:
                            base_c += ["-map", f"0:{v_idxs[0]}", "-map", "0:a?"]
                        for codec_flags in (
                            ["-sn", "-dn", "-c", "copy"],
                            ["-sn", "-dn", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k"],
                        ):
                            if _try_mux(base_c + codec_flags + faststart_flags + ["-f", "mp4", staging_file]):
                                return True
                    except Exception:
                        pass
                    return False

                if not mux_ok:
                    mux_ok = _probe_and_mux_real_video(v_local, a_local, hls_flags=True, force_ts=False)

                # Stage 2 fallback: direct binary concat when HLS playlist mux fails & track is unencrypted
                has_keys = any(n.startswith(("v_key_", "a_key_")) for n in os.listdir(tmp_dir))
                if not mux_ok and not has_keys:
                    v_cat, v_fmp4 = _concat_track_segments(tmp_dir, "v")
                    a_cat, a_fmp4 = (_concat_track_segments(tmp_dir, "a") if a_local else (None, False))
                    if v_cat:
                        cmd2 = [
                            ffmpeg_bin, "-y",
                            "-probesize", "50M", "-analyzeduration", "20M",
                            "-fflags", "+genpts+discardcorrupt", "-err_detect", "ignore_err",
                        ]
                        if not v_fmp4:
                            cmd2 += ["-f", "mpegts"]
                        cmd2 += ["-i", v_cat]
                        if a_cat:
                            if not a_fmp4:
                                cmd2 += ["-f", "mpegts"]
                            cmd2 += ["-i", a_cat, "-map", "0:V:0", "-map", "1:a:0?"]
                        else:
                            cmd2 += ["-map", "0:V?", "-map", "0:a?"]

                        cmd2_copy = cmd2 + ["-sn", "-dn", "-c", "copy"] + faststart_flags + ["-f", "mp4", staging_file]
                        mux_ok = _try_mux(cmd2_copy)
                        if not mux_ok:
                            cmd2_aac = cmd2 + ["-sn", "-dn", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k"] + faststart_flags + ["-f", "mp4", staging_file]
                            mux_ok = _try_mux(cmd2_aac)
                        if not mux_ok:
                            mux_ok = _probe_and_mux_real_video(v_cat, a_cat, hls_flags=False, force_ts=(not v_fmp4))

                        # Stage 3 rescue net: try MKV container (supports codecs rejected by MP4)
                        if not mux_ok:
                            staging_mkv = os.path.join(output_dir, f"{stem}.downloading.mkv")
                            cmd_mkv = [
                                ffmpeg_bin, "-y",
                                "-probesize", "50M", "-analyzeduration", "20M",
                                "-fflags", "+genpts+discardcorrupt", "-err_detect", "ignore_err",
                            ]
                            if not v_fmp4:
                                cmd_mkv += ["-f", "mpegts"]
                            cmd_mkv += ["-i", v_cat]
                            if a_cat:
                                if not a_fmp4:
                                    cmd_mkv += ["-f", "mpegts"]
                                cmd_mkv += ["-i", a_cat]
                            cmd_mkv += ["-sn", "-dn", "-c", "copy", "-f", "matroska", staging_mkv]
                            if _try_mux(cmd_mkv, target_out=staging_mkv):
                                out_file = os.path.join(output_dir, f"{stem}.mkv")
                                staging_file = staging_mkv
                                mux_ok = True
                            else:
                                _safe_remove(staging_mkv)

                        # Last resort if video is valid raw TS/fMP4 so 5GB download is not lost
                        if not mux_ok and not a_cat and os.path.isfile(v_cat) and os.path.getsize(v_cat) > 1024 * 1024:
                            ok_raw, _ = verify_mp4_with_ffprobe(v_cat, ffmpeg_bin, 0)
                            if ok_raw:
                                raw_ext = ".mp4" if v_fmp4 else ".ts"
                                out_file = os.path.join(output_dir, f"{stem}{raw_ext}")
                                os.replace(v_cat, staging_file)
                                mux_ok = True
            except Exception as exc:
                if cancel_event and cancel_event.is_set():
                    raise
                if not mux_err:
                    mux_err = str(exc)
            finally:
                shutil.rmtree(tmp_dir, ignore_errors=True)

        if not mux_ok:
            if tracks_downloaded:
                try:
                    free_gb = shutil.disk_usage(output_dir).free / (1024 ** 3)
                    disk_note = f" | Trống: {free_gb:.1f}GB"
                except Exception:
                    disk_note = ""
                magic_note = f" | seg0={seg0_magic}" if seg0_magic else ""
                raise RuntimeError(f"Tải đủ segment nhưng ghép MP4 lỗi: {mux_err or 'Không xác định'}{disk_note}{magic_note}")
            wait_if_paused(pause_event, cancel_event)
            if progress_cb:
                progress_cb(pct=5.0, downloaded_mb=0, speed_mb=0, detail="Đang kết nối FFmpeg trực tiếp...", status="FFmpeg Direct", eta_sec=None)
            _run_ffmpeg_direct(
                target_url,
                audio_url,
                headers,
                staging_file,
                ffmpeg_bin,
                expected_dur=expected_dur,
                progress_cb=progress_cb,
                cancel_event=cancel_event,
            )
            valid, reason = verify_mp4_with_ffprobe(staging_file, ffmpeg_bin, expected_dur)
            if not valid:
                raise RuntimeError(reason)

        if cancel_event and cancel_event.is_set():
            raise RuntimeError("Đã hủy tải")

        os.replace(staging_file, out_file)
        size_mb = os.path.getsize(out_file) / (1024 * 1024)
        if progress_cb:
            progress_cb(pct=100.0, downloaded_mb=size_mb, speed_mb=0, detail=f"{size_mb:.1f} MB", status="Hoàn tất", eta_sec=0)
        return out_file, saved_subs
    except Exception:
        _safe_remove(staging_file)
        if cancel_event and cancel_event.is_set():
            for s in saved_subs:
                _safe_remove(s)
        raise
