import concurrent.futures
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

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")


def load_config():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def fetch_bytes(url, headers, timeout=20):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_text(url, headers, timeout=20):
    return fetch_bytes(url, headers, timeout).decode("utf-8", errors="replace")


def pick_best_variant(m3u8_text, base_url):
    lines = [l.strip() for l in m3u8_text.splitlines()]
    variants = []
    for i, line in enumerate(lines):
        if line.startswith("#EXT-X-STREAM-INF:"):
            bw_match = re.search(r"BANDWIDTH=(\d+)", line, re.I)
            res_match = re.search(r"RESOLUTION=(\d+)x(\d+)", line, re.I)
            height = int(res_match.group(2)) if res_match else 0
            bw = int(bw_match.group(1)) if bw_match else 0
            for j in range(i + 1, len(lines)):
                if lines[j] and not lines[j].startswith("#"):
                    variants.append((height, bw, urllib.parse.urljoin(base_url, lines[j])))
                    break
    if not variants:
        return base_url
    variants.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return variants[0][2]


def parse_media_playlist(m3u8_text, base_url):
    lines = [l.strip() for l in m3u8_text.splitlines()]
    init_url = None
    segments = []
    has_aes = False
    pending_range = None
    last_offset = 0

    for line in lines:
        if not line:
            continue
        if line.startswith("#EXT-X-MAP:"):
            m = re.search(r'URI="([^"]+)"', line)
            if m:
                init_url = urllib.parse.urljoin(base_url, m.group(1))
        elif line.startswith("#EXT-X-KEY:") and "METHOD=NONE" not in line:
            has_aes = True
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
        elif not line.startswith("#"):
            segments.append((urllib.parse.urljoin(base_url, line), pending_range))
            pending_range = None

    return init_url, segments, has_aes


def _strip_fake_ts_header(data):
    # Some movie sites prepend PNG/GIF/BMP bytes before MPEG-TS sync byte 0x47
    if len(data) > 400 and data[0] != 0x47:
        for i in range(1, min(512, len(data) - 189)):
            if data[i] == 0x47 and data[i + 188] == 0x47:
                return data[i:]
    return data


def download_segment(idx, seg_item, out_path, headers, is_fmp4=False, retries=3):
    url, byte_range = seg_item
    req_headers = dict(headers or {})
    if byte_range:
        req_headers["Range"] = byte_range

    for attempt in range(retries):
        try:
            data = fetch_bytes(url, req_headers, timeout=25)
            if not is_fmp4:
                data = _strip_fake_ts_header(data)
            with open(out_path, "wb") as f:
                f.write(data)
            return idx, len(data), None
        except Exception as e:
            if attempt == retries - 1:
                return idx, 0, str(e)
            time.sleep(0.5 * (attempt + 1))


def run_ffmpeg_direct(url, headers, out_file, ffmpeg_bin):
    header_str = "".join(f"{k}: {v}\r\n" for k, v in (headers or {}).items())
    cmd = [ffmpeg_bin, "-y"]
    if header_str:
        cmd += ["-headers", header_str]
    cmd += ["-i", url, "-c", "copy", out_file]
    print("[FFmpeg] Dang tai truc tiep (AES-128 / fallback)...")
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
    output_dir = os.path.expanduser(cfg.get("output_dir", "~/Downloads/StreamSniffer"))
    os.makedirs(output_dir, exist_ok=True)

    url = job["url"]
    filename = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", job.get("filename", "video")).strip()
    if not filename:
        filename = "video"
    out_file = os.path.join(output_dir, f"{filename}.mp4")
    headers = job.get("headers") or {}

    print("==================================================")
    print(f"File: {out_file}")
    print(f"URL : {url[:90]}...")
    print("==================================================")

    subtitles = job.get("subtitles") or []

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

        # Optional: use N_m3u8DL-RE if installed on PATH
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
            print("\n[HOAN TAT] Da tai xong!")
            return

        # Built-in Python Multi-threaded HLS Downloader
        text = fetch_text(url, headers)
        if "#EXT-X-STREAM-INF" in text:
            url = pick_best_variant(text, url)
            print(f"[Master] Chon chat luong cao nhat: {url[:80]}...")
            text = fetch_text(url, headers)

        init_url, segments, has_aes = parse_media_playlist(text, url)

        if has_aes or not segments:
            if not shutil.which(ffmpeg_bin):
                raise RuntimeError("Can cai FFmpeg (tren PATH) de giai ma AES-128.")
            run_ffmpeg_direct(url, headers, out_file, ffmpeg_bin)
            print(f"\n[HOAN TAT] Luu tai: {out_file}")
            return

        total = len(segments)
        print(f"[HLS] Tim thay {total} segments. Bat dau tai voi {threads} luong...")
        tmp_dir = tempfile.mkdtemp(prefix="ss_hls_")

        try:
            seg_files = []
            if init_url:
                init_path = os.path.join(tmp_dir, "init.mp4")
                with open(init_path, "wb") as f:
                    f.write(fetch_bytes(init_url, headers))
                seg_files.append(init_path)

            start_t = time.time()
            downloaded_bytes = 0
            done_count = 0
            errors = 0

            ordered_paths = [os.path.join(tmp_dir, f"seg_{i:06d}.ts") for i in range(total)]

            with concurrent.futures.ThreadPoolExecutor(max_workers=threads) as pool:
                futures = [
                    pool.submit(download_segment, i, seg_item, ordered_paths[i], headers, bool(init_url))
                    for i, seg_item in enumerate(segments)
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
                    print(
                        f"\r[{done_count}/{total}] {pct:5.1f}% | {speed_mb:5.2f} MB/s | Loi: {errors}",
                        end="",
                        flush=True,
                    )

            print("\n[Mux] Dang ghep thanh file .mp4...")
            if init_url:
                # fMP4: binary concat init + segments
                raw_mp4 = os.path.join(tmp_dir, "merged.mp4")
                with open(raw_mp4, "wb") as out_f:
                    for p in seg_files + ordered_paths:
                        if os.path.exists(p):
                            with open(p, "rb") as in_f:
                                shutil.copyfileobj(in_f, out_f)
                if shutil.which(ffmpeg_bin):
                    subprocess.run(
                        [ffmpeg_bin, "-y", "-i", raw_mp4, "-c", "copy", out_file],
                        check=True,
                    )
                else:
                    shutil.move(raw_mp4, out_file)
            else:
                if shutil.which(ffmpeg_bin):
                    concat_txt = os.path.join(tmp_dir, "concat.txt")
                    with open(concat_txt, "w", encoding="utf-8") as f:
                        for p in ordered_paths:
                            if os.path.exists(p):
                                safe_p = p.replace("\\", "/").replace("'", "'\\''")
                                f.write(f"file '{safe_p}'\n")
                    subprocess.run(
                        [
                            ffmpeg_bin,
                            "-y",
                            "-f",
                            "concat",
                            "-safe",
                            "0",
                            "-i",
                            concat_txt,
                            "-c",
                            "copy",
                            out_file,
                        ],
                        check=True,
                    )
                else:
                    # Fallback binary TS concat if ffmpeg is missing
                    ts_out = out_file.replace(".mp4", ".ts")
                    with open(ts_out, "wb") as out_f:
                        for p in ordered_paths:
                            if os.path.exists(p):
                                with open(p, "rb") as in_f:
                                    shutil.copyfileobj(in_f, out_f)
                    out_file = ts_out

            print(f"[HOAN TAT] Da luu tai: {out_file}")
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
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
