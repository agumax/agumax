import gzip
import re
import sys
import urllib.parse
import urllib.request
import zlib

sys.dont_write_bytecode = True

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _fetch_text(url, headers, timeout=20):
    req_headers = dict(headers or {})
    req_headers.setdefault("Accept-Encoding", "gzip, deflate")
    req_headers.setdefault("User-Agent", DEFAULT_UA)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        enc = (resp.headers.get("Content-Encoding") or "").lower()
        if "gzip" in enc:
            raw = gzip.decompress(raw)
        elif "deflate" in enc:
            try:
                raw = zlib.decompress(raw)
            except zlib.error:
                raw = zlib.decompress(raw, -zlib.MAX_WBITS)
    return raw.decode("utf-8", errors="replace")


def _norm_ts(ts):
    ts = ts.strip().replace(".", ",")
    # MM:SS,mmm -> 00:MM:SS,mmm
    if re.match(r"^\d{2}:\d{2},\d{3}$", ts):
        return "00:" + ts
    return ts


def vtt_to_srt(vtt_text):
    text = vtt_text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n{2,}", text)
    srt_cues = []
    cue_num = 1

    ts_pattern = re.compile(
        r"^((?:\d{2}:)?\d{2}:\d{2}[.,]\d{3})\s*-->\s*((?:\d{2}:)?\d{2}:\d{2}[.,]\d{3})"
    )

    for block in blocks:
        lines = [l for l in block.split("\n") if l.strip() != ""]
        if not lines:
            continue
        first = lines[0].strip()
        if (
            first.startswith("WEBVTT")
            or first.startswith("NOTE")
            or first.startswith("STYLE")
            or first.startswith("REGION")
        ):
            continue

        # Optional cue identifier line before timestamp
        ts_idx = 0
        m = ts_pattern.match(lines[0].strip())
        if not m and len(lines) >= 2:
            m = ts_pattern.match(lines[1].strip())
            ts_idx = 1

        if not m:
            continue

        start_ts = _norm_ts(m.group(1))
        end_ts = _norm_ts(m.group(2))
        body_lines = lines[ts_idx + 1 :]
        if not body_lines:
            continue

        # Clean WebVTT inline tags like <c.xyz>, </c>, <00:00:01.000>
        cleaned = []
        for bl in body_lines:
            bl = re.sub(r"</?(?:c(?:\.[^>]*)?|v(?:\s+[^>]*)?|lang(?:\s+[^>]*)?|\d{2}:\d{2}[^>]*)>", "", bl)
            cleaned.append(bl)

        srt_cues.append(f"{cue_num}\n{start_ts} --> {end_ts}\n" + "\n".join(cleaned))
        cue_num += 1

    return "\n\n".join(srt_cues) + ("\n" if srt_cues else "")


def download_subtitle_as_srt(sub_url, headers, out_srt_path, sub_format="vtt"):
    if not sub_url:
        return False

    clean = sub_url.split("?")[0].lower()
    if sub_format == "hls-sub" or clean.endswith(".m3u8") or ".m3u8?" in sub_url.lower():
        m3u8_text = _fetch_text(sub_url, headers)
        seg_urls = [
            urllib.parse.urljoin(sub_url, l.strip())
            for l in m3u8_text.splitlines()
            if l.strip() and not l.strip().startswith("#")
        ]
        all_vtt = []
        for u in seg_urls:
            try:
                all_vtt.append(_fetch_text(u, headers))
            except Exception:
                pass
        raw_text = "\n\n".join(all_vtt)
        srt_text = vtt_to_srt(raw_text)
    else:
        raw_text = _fetch_text(sub_url, headers)
        if raw_text.lstrip("\ufeff").lstrip().startswith("WEBVTT") or clean.endswith(".vtt") or sub_format == "vtt":
            srt_text = vtt_to_srt(raw_text)
        else:
            srt_text = raw_text

    with open(out_srt_path, "w", encoding="utf-8-sig") as f:
        f.write(srt_text)
    return True
