# StreamSniffer Pro (VDH Clone + Built-in FDownload-Style Downloader)

Tất cả gói gọn trong **1 thư mục duy nhất**: `StreamSniffer/`.

## Cài đặt 1-Click cho Chrome & Cốc Cốc
1. Mở thư mục `StreamSniffer/`, nhấp đúp **`1_Click_Setup.bat`** (đăng ký cầu nối cho Chrome, Cốc Cốc, Edge & copy sẵn đường dẫn).
2. Bật **Developer mode** -> **Load unpacked** -> **`Ctrl + V`** -> **Enter**.

> Yêu cầu trên Windows: **Python 3** (tích *Add Python to PATH*) và **FFmpeg** (`winget install Gyan.FFmpeg`).

## Tính năng chính
- **App Download Giao Diện Desktop (`gui_app.py` / `Open_Downloader.bat`)** giống FDownload / IDM:
  - Dán trực tiếp link `.m3u8` / `.mp4` để tải, hoặc nhận link tự động từ Chrome / Cốc Cốc vào cùng 1 cửa sổ.
  - Bảng theo dõi trực quan: Tên phim, Trạng thái, `%` tiến độ, Tốc độ `MB/s`, Dung lượng.
  - Tải đa luồng (**24 luồng** cho HLS/M3U8, **16 luồng Range** cho HTTP/MP4) — không còn phụ thuộc vào `iLoad`!
  - Nút **▶ Mở phim**, **📂 Mở thư mục**, **⏹ Hủy tải**, **🗑️ Xóa file**, **📁 Đổi thư mục**, và tùy chọn **☑ Tự mở khi xong**.
- **Tải trọn bộ phim + phụ đề `.srt` chỉ với 1 nút `⬇ Download` trên Extension**:
  - Tự chọn luồng độ phân giải cao & thời lượng dài nhất, tải cả audio tách riêng (nếu có), bóc header giả và ghép bằng FFmpeg (`local.m3u8` -> `.mp4` chuẩn `+faststart`), hậu kiểm `ffprobe` & fallback FFmpeg trực tiếp.
  - Tự bắt phụ đề (`.vtt`, `.srt`, `<track>`) và lưu thành `<Tên_Phim>.srt`.
