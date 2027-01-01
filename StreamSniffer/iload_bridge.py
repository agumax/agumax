import http.server
import json
import os
import re
import socketserver
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

sys.dont_write_bytecode = True

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")


def load_config():
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def find_iload_exe(cfg):
    explicit = cfg.get("iload_exe", "").strip()
    if explicit and os.path.isfile(explicit):
        return explicit

    iload_dir = cfg.get("iload_dir", r"C:\Program Files\iLoad")
    if os.path.isdir(iload_dir):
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


class ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


def start_header_proxy(target_url, headers):
    state = {"last_active": time.time(), "active": 0}
    lock = threading.Lock()

    class ProxyHandler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):
            pass

        def _handle(self, method):
            with lock:
                state["last_active"] = time.time()
                state["active"] += 1
            try:
                req_headers = dict(headers or {})
                range_hdr = self.headers.get("Range")
                if range_hdr:
                    req_headers["Range"] = range_hdr

                req = urllib.request.Request(
                    target_url, headers=req_headers, method=method
                )
                with urllib.request.urlopen(req, timeout=30) as resp:
                    self.send_response(resp.status)
                    for h in (
                        "Content-Type",
                        "Content-Length",
                        "Content-Range",
                        "Accept-Ranges",
                        "Content-Disposition",
                    ):
                        val = resp.headers.get(h)
                        if val:
                            self.send_header(h, val)
                    self.send_header("Connection", "close")
                    self.end_headers()

                    if method != "HEAD":
                        while True:
                            chunk = resp.read(65536)
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                            with lock:
                                state["last_active"] = time.time()
            except Exception as e:
                try:
                    self.send_error(502, str(e))
                except Exception:
                    pass
            finally:
                with lock:
                    state["active"] = max(0, state["active"] - 1)
                    state["last_active"] = time.time()

        def do_HEAD(self):
            self._handle("HEAD")

        def do_GET(self):
            self._handle("GET")

    server = ThreadingHTTPServer(("127.0.0.1", 0), ProxyHandler)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server, port, state, lock


def main():
    if len(sys.argv) < 2:
        print("Usage: iload_bridge.py <job.json>")
        sys.exit(1)

    arg = sys.argv[1]
    job_file = None
    if os.path.isfile(arg):
        job_file = arg
        with open(arg, "r", encoding="utf-8") as f:
            payload = json.load(f)
    else:
        payload = json.loads(arg)

    cfg = load_config()
    exe = find_iload_exe(cfg)

    if not exe:
        print(f"[LOI] Khong tim thay file .exe trong: {cfg.get('iload_dir')}")
        input("Nhan Enter de dong...")
        sys.exit(1)

    target_url = payload.get("url", "")
    filename = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", payload.get("filename", "video")).strip() or "video"
    headers = payload.get("headers") or {}
    lower_headers = {k.lower(): v for k, v in headers.items()}

    template = cfg.get("iload_args_template") or ["{url}"]
    uses_header_placeholders = any(
        ph in item for item in template for ph in ("{referer}", "{cookie}", "{origin}", "{user_agent}")
    )

    server = None
    state = None
    lock = None
    pass_url = target_url

    # If iLoad CLI template doesn't pass headers, use a local 127.0.0.1 proxy that injects headers
    if headers and not uses_header_placeholders:
        server, port, state, lock = start_header_proxy(target_url, headers)
        ext = os.path.splitext(filename)[1] or os.path.splitext(urllib.parse.urlparse(target_url).path)[1] or ".mp4"
        slug_name = filename if filename.lower().endswith(ext.lower()) else f"{filename}{ext}"
        safe_slug = urllib.parse.quote(slug_name)
        pass_url = f"http://127.0.0.1:{port}/{safe_slug}"
        print(f"[iLoad Proxy] http://127.0.0.1:{port}/{safe_slug} -> {target_url[:70]}...")

    replacements = {
        "{url}": pass_url,
        "{filename}": filename,
        "{referer}": lower_headers.get("referer", ""),
        "{origin}": lower_headers.get("origin", ""),
        "{user_agent}": lower_headers.get("user-agent", ""),
        "{cookie}": lower_headers.get("cookie", ""),
    }

    args = [exe]
    for item in template:
        val = item
        for k, v in replacements.items():
            val = val.replace(k, v)
        if val:
            args.append(val)

    print(f"[iLoad] Dang mo: {exe}")
    subprocess.Popen(args)

    try:
        if server is not None:
            print("[iLoad Proxy] Dang giu ket noi cho iLoad tai (tu dong tat sau khi ranh 90s)...")
            while True:
                time.sleep(2)
                with lock:
                    idle = time.time() - state["last_active"]
                    active = state["active"]
                if active == 0 and idle > 90:
                    break
            server.shutdown()
    finally:
        if job_file:
            try:
                os.remove(job_file)
            except Exception:
                pass


if __name__ == "__main__":
    main()
