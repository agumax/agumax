import json
import os
import subprocess
import sys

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


def main():
    if len(sys.argv) < 2:
        print("Usage: iload_bridge.py <json_payload>")
        sys.exit(1)

    payload = json.loads(sys.argv[1])
    cfg = load_config()
    exe = find_iload_exe(cfg)

    if not exe:
        print(f"[LOI] Khong tim thay file .exe trong: {cfg.get('iload_dir')}")
        input("Nhan Enter de dong...")
        sys.exit(1)

    headers = payload.get("headers") or {}
    lower_headers = {k.lower(): v for k, v in headers.items()}

    replacements = {
        "{url}": payload.get("url", ""),
        "{filename}": payload.get("filename", "video"),
        "{referer}": lower_headers.get("referer", ""),
        "{origin}": lower_headers.get("origin", ""),
        "{user_agent}": lower_headers.get("user-agent", ""),
        "{cookie}": lower_headers.get("cookie", ""),
    }

    template = cfg.get("iload_args_template") or ["{url}"]
    args = [exe]
    for item in template:
        val = item
        for k, v in replacements.items():
            val = val.replace(k, v)
        if val:
            args.append(val)

    print(f"[iLoad] Dang mo: {' '.join(args)}")
    subprocess.Popen(args)


if __name__ == "__main__":
    main()
