import concurrent.futures
import gzip
import http.cookiejar
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import zlib

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")

_COOKIE_JAR = http.cookiejar.CookieJar()
_OPENER = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(_COOKIE_JAR))


def load_config():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def format_duration(seconds):
    if not seconds or seconds <= 0:
        return "00:00"
    total = int(round(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"


def fetch_bytes(url, headers, timeout=25):
    req_headers = dict(headers or {})
    req_headers.setdefault("Accept-Encoding", "gzip, deflate")
    req_headers.setdefault(
        "User-Agent",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    )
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


def fetch_text(url, headers, timeout=25):
    return fetch_bytes(url, headers, timeout).decode("utf-8", errors="replace")


def pick_best_variant_and_audio(m3u8_text, base_url):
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
    return variants[0][2], variants[0][3]


def _strip_fake_ts_header(data):
    # Some movie sites prepend PNG/GIF/BMP/WebP/HTML bytes before MPEG-TS sync byte 0x47
    if len(data) > 400 and data[0] != 0x47:
        limit = min(16384, len(data) - 377)
        for i in range(1, limit):
            if data[i] == 0x47 and data[i + 188] == 0x47 and data[i + 376] == 0x47:
                return data[i:]
    return data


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


def download_segment(idx, seg_url, byte_range, out_path, headers, strip_ts=True, encrypted=False, retries=4):
    req_headers = dict(headers or {})
    if byte_range:
        req_headers["Range"] = byte_range

    for attempt in range(retries):
        try:
            data = fetch_bytes(seg_url, req_headers, timeout=25)
            if not encrypted and _looks_like_html_error(data):
                raise RuntimeError("Server returned HTML/JSON error instead of video segment")
            if strip_ts and not encrypted:
                data = _strip_fake_ts_header(data)
            with open(out_path, "wb") as f:
                f.write(data)
            return idx, len(data), None
        except Exception as e:
            if attempt == retries - 1:
                return idx, 0, str(e)
            time.sleep(0.5 * (attempt + 1))


def download_track_to_local_m3u8(label, m3u8_text, base_url, headers, work_dir, prefix, threads):
    parsed = parse_media_playlist(m3u8_text, base_url)
    total = parsed["seg_count"]
    if total == 0:
        raise RuntimeError(f"[{label}] Khong tim thay segment nao trong playlist.")
    if parsed["has_sample_aes"]:
        raise RuntimeError(f"[{label}] Stream su dung SAMPLE-AES, chuyen sang FFmpeg truc tiep.")

    # Download init maps and AES keys
    local_maps = {}
    for i, m_url in enumerate(parsed["maps"]):
        m_name = f"{prefix}_init_{i}.mp4"
        with open(os.path.join(work_dir, m_name), "wb") as f:
            f.write(fetch_bytes(m_url, headers, timeout=25))
        local_maps[i] = m_name

    local_keys = {}
    for i, k_url in enumerate(parsed["keys"]):
        k_name = f"{prefix}_key_{i}.bin"
        with open(os.path.join(work_dir, k_name), "wb") as f:
            f.write(fetch_bytes(k_url, headers, timeout=25))
        local_keys[i] = k_name

    encrypted = len(local_keys) > 0
    strip_ts = not parsed["is_fmp4"]
    ext = "m4s" if parsed["is_fmp4"] else "ts"

    # Prepare segment jobs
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

    print(
        f"[{label}] {total} segments | Thoi luong: {format_duration(parsed['total_duration'])} | Dang tai ({threads} luong)..."
    )

    start_t = time.time()
    downloaded_bytes = 0
    done_count = 0
    errors = 0

    with concurrent.futures.ThreadPoolExecutor(max_workers=threads) as pool:
        futures = [
            pool.submit(
                download_segment,
                idx,
                s_url,
                b_range,
                out_p,
                headers,
                strip_ts,
                encrypted,
            )
            for idx, s_url, b_range, out_p in seg_jobs
        ]
        for fut in concurrent.futures.as_completed(futures):
            idx, size, err = fut.result()
            done_count += 1
            downloaded_bytes += size
            if err:
                errors += 1
            elapsed = max(time.time() - start_t, 0.1)
            speed_mb = (downloaded_bytes / (1024 * 1024)) / elapsed
            pct = (done_count / total) * 100
            total_mb = downloaded_bytes / (1024 * 1024)
            print(
                f"\r[{label}] {done_count}/{total} ({pct:5.1f}%) | {total_mb:6.1f} MB | {speed_mb:5.2f} MB/s | Loi: {errors}",
                end="",
                flush=True,
            )
    print()

    if errors > max(3, int(total * 0.05)):
        raise RuntimeError(f"[{label}] Co {errors}/{total} segments bi loi tai.")

    # Write clean local.m3u8 pointing to local relative filenames
    local_m3u8_name = f"{prefix}_local.m3u8"
    local_m3u8_path = os.path.join(work_dir, local_m3u8_name)
    cur_seg = 0
    with open(local_m3u8_path, "w", encoding="utf-8") as f:
        f.write("#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-PLAYLIST-TYPE:VOD\n#EXT-X-TARGETDURATION:60\n")
        for it in parsed["items"]:
            kind = it[0]
            if kind == "map":
                m_idx, _ = it[1], it[2]
                f.write(f'#EXT-X-MAP:URI="{local_maps[m_idx]}"\n')
            elif kind == "key":
                k_idx, orig_line = it[1], it[2]
                new_line = re.sub(r'URI="[^"]+"', f'URI="{local_keys[k_idx]}"', orig_line)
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

    return local_m3u8_name, parsed["total_duration"], downloaded_bytes


def verify_mp4_with_ffprobe(out_file, ffmpeg_bin, expected_duration):
    if not os.path.isfile(out_file) or os.path.getsize(out_file) < 64 * 1024:
        return False, "File qua nho hoac khong ton tai"

    ffprobe_bin = re.sub(r"ffmpeg(\.exe)?$", r"ffprobe\1", ffmpeg_bin, flags=re.I)
    if not shutil.which(ffprobe_bin):
        ffprobe_bin = "ffprobe"
    if not shutil.which(ffprobe_bin):
        return True, "OK (khong co ffprobe)"

    try:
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
            timeout=20,
        )
        if res.returncode != 0:
            return False, f"ffprobe loi: {res.stderr.strip()}"
        info = json.loads(res.stdout or "{}")
        streams = info.get("streams") or []
        has_video = any(s.get("codec_type") == "video" for s in streams)
        if not has_video:
            return False, "Khong co luong video trong file"
        actual_dur = float((info.get("format") or {}).get("duration") or 0)
        if expected_duration > 60 and actual_dur > 0 and actual_dur < expected_duration * 0.75:
            return False, f"Thoi luong bi thieu ({format_duration(actual_dur)} vs {format_duration(expected_duration)})"
        return True, f"Video hop le ({format_duration(actual_dur)})"
    except Exception as e:
        return True, f"Bo qua ffprobe ({e})"


def run_ffmpeg_direct(url, audio_url, headers, out_file, ffmpeg_bin):
    header_str = "".join(f"{k}: {v}\r\n" for k, v in (headers or {}).items())
    cmd = [
        ffmpeg_bin,
        "-y",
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
    cmd += ["-c", "copy", "-fflags", "+genpts", "-movflags", "+faststart", out_file]
    print("[FFmpeg Direct] Dang tai va mux truc tiep...")
    subprocess.run(cmd, check=True)


def main():
    if len(sys.argv) < 2:
        print("Usage: hls_downloader.py <job.json>")
        sys.exit(1)

    job_path = sys.argv[1]
    with open(job_path, "r", encoding="utf-8") as f:
        job = json.load(f)

    cfg = load_config()
    threads = int(cfg.get("threads", 24))
    ffmpeg_bin = cfg.get("ffmpeg_path", "ffmpeg")
    n_m3u8dl = cfg.get("n_m3u8dl_re_path", "N_m3u8DL-RE")
    auto_open = bool(cfg.get("auto_open", True))
    output_dir = os.path.abspath(
        os.path.expanduser(cfg.get("output_dir", "~/Downloads/StreamSniffer"))
    )
    os.makedirs(output_dir, exist_ok=True)

    url = job["url"]
    audio_url = job.get("audioUrl", "")
    filename = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", job.get("filename", "video")).strip()
    if not filename:
        filename = "video"
    out_file = os.path.join(output_dir, f"{filename}.mp4")
    headers = job.get("headers") or {}
    subtitles = job.get("subtitles") or []

    print("==================================================")
    print(f"File: {out_file}")
    print(f"URL : {url[:90]}...")
    print("==================================================")

    def download_job_subtitles():
        if not subtitles:
            return
        from subtitle_helper import download_subtitle_as_srt
        for idx, sub in enumerate(subtitles):
            sub_url = (sub.get("url") or "").strip()
            if not sub_url:
                continue
            suffix = "" if idx == 0 else f".{idx + 1}"
            out_srt = os.path.join(output_dir, f"{filename}{suffix}.srt")
            sub_headers = sub.get("headers") or headers
            try:
                if download_subtitle_as_srt(sub_url, sub_headers, out_srt, sub.get("format", "vtt")):
                    print(f"[Phu de] Da luu: {out_srt}")
            except Exception as se:
                print(f"[Phu de] Loi tai {sub_url}: {se}")

    try:
        download_job_subtitles()

        # Engine 1: N_m3u8DL-RE if installed on PATH
        if shutil.which(n_m3u8dl):
            cmd = [
                n_m3u8dl,
                url,
                "--save-dir",
                output_dir,
                "--save-name",
                filename,
                "--thread-count",
                str(threads),
                "--auto-select",
            ]
            for k, v in headers.items():
                cmd += ["-H", f"{k}: {v}"]
            print(f"[N_m3u8DL-RE] Khoi chay {threads} luong...")
            subprocess.run(cmd, check=True)
            print(f"\n[HOAN TAT] Da luu tai: {out_file}")
            if auto_open and os.path.isfile(out_file) and sys.platform == "win32":
                os.startfile(out_file)
            return

        if not shutil.which(ffmpeg_bin):
            raise RuntimeError("Khong tim thay ffmpeg tren PATH! Hay cai FFmpeg va khoi dong lai trinh duyet.")

        # Resolve master playlist if needed
        target_url = url
        text = fetch_text(target_url, headers)
        if "#EXT-X-STREAM-INF" in text:
            target_url, picked_audio = pick_best_variant_and_audio(text, target_url)
            if picked_audio and not audio_url:
                audio_url = picked_audio
            print(f"[Master] Chon chat luong cao nhat: {target_url[:80]}...")
            text = fetch_text(target_url, headers)

        if not text.lstrip().startswith("#EXTM3U"):
            raise RuntimeError("Playlist khong phai #EXTM3U (co the bi chan cookie/TLS), chuyen sang FFmpeg truc tiep...")

        tmp_dir = tempfile.mkdtemp(prefix="ss_hls_")
        expected_dur = 0.0
        mux_ok = False
        try:
            v_local, v_dur, v_bytes = download_track_to_local_m3u8(
                "Video", text, target_url, headers, tmp_dir, "v", threads
            )
            expected_dur = v_dur

            a_local = None
            if audio_url:
                try:
                    a_text = fetch_text(audio_url, headers)
                    if a_text.lstrip().startswith("#EXTM3U"):
                        a_local, _, _ = download_track_to_local_m3u8(
                            "Audio", a_text, audio_url, headers, tmp_dir, "a", threads
                        )
                except Exception as ae:
                    print(f"[Audio] Khong tai duoc audio rieng ({ae}), tiep tuc mux video...")

            print("[Mux] Dang ghep bang FFmpeg (local.m3u8 -> .mp4 chuan)...")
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
                    "0:v:0",
                    "-map",
                    "1:a:0?",
                ]
            cmd += ["-c", "copy", "-fflags", "+genpts", "-movflags", "+faststart", out_file]

            res = subprocess.run(cmd, cwd=tmp_dir)
            if res.returncode == 0:
                valid, reason = verify_mp4_with_ffprobe(out_file, ffmpeg_bin, expected_dur)
                if valid:
                    mux_ok = True
                    size_mb = os.path.getsize(out_file) / (1024 * 1024)
                    print(f"\n[HOAN TAT] {reason} | Dung luong: {size_mb:.1f} MB")
                    print(f"File: {out_file}")
                else:
                    print(f"\n[Canh bao] Hau kiem that bai ({reason}), thu tai lai bang FFmpeg truc tiep...")
            else:
                print("\n[Canh bao] FFmpeg local mux loi, thu tai lai bang FFmpeg truc tiep...")
        except Exception as e:
            print(f"\n[Canh bao] Multi-thread gap su co ({e}), thu FFmpeg truc tiep...")
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

        if not mux_ok:
            run_ffmpeg_direct(target_url, audio_url, headers, out_file, ffmpeg_bin)
            valid, reason = verify_mp4_with_ffprobe(out_file, ffmpeg_bin, expected_dur)
            size_mb = os.path.getsize(out_file) / (1024 * 1024) if os.path.exists(out_file) else 0
            print(f"\n[HOAN TAT] {reason} | Dung luong: {size_mb:.1f} MB")
            print(f"File: {out_file}")

        if auto_open and os.path.isfile(out_file):
            try:
                if sys.platform == "win32":
                    os.startfile(out_file)
                else:
                    subprocess.Popen(["xdg-open", out_file])
            except Exception:
                pass
    except Exception as e:
        print(f"\n[LOI] {e}")
    finally:
        try:
            os.remove(job_path)
        except Exception:
            pass
        if sys.platform == "win32":
            input("\nNhan Enter de dong cua so...")


if __name__ == "__main__":
    main()
