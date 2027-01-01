import json
import os
import subprocess
import sys

sys.dont_write_bytecode = True

from download_engine import load_config, run_download_job


def main():
    if len(sys.argv) < 2:
        print("Usage: hls_downloader.py <job.json>")
        sys.exit(1)

    job_path = sys.argv[1]
    with open(job_path, "r", encoding="utf-8") as f:
        job = json.load(f)

    cfg = load_config()
    auto_open = bool(cfg.get("auto_open", True))

    def on_progress(pct, downloaded_mb, speed_mb, detail, status, eta_sec=None):
        print(f"\r[{status}] {pct:5.1f}% | {speed_mb:5.2f} MB/s | {detail}   ", end="", flush=True)

    try:
        out_file, saved_subs = run_download_job(job, progress_cb=on_progress)
        print(f"\n[HOAN TAT] {out_file}")
        for s in saved_subs:
            print(f"[Phu de] {s}")
        if auto_open and os.path.isfile(out_file):
            if sys.platform == "win32":
                os.startfile(out_file)
            else:
                subprocess.Popen(["xdg-open", out_file])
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
