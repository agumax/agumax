# StreamSniffer Pro (VDH Clone + iLoad & HLS Multi-thread)

Tất cả gói gọn trong **1 thư mục duy nhất**: `StreamSniffer/`.

## Cài đặt 1-Click cho Chrome & Cốc Cốc
1. Mở thư mục `StreamSniffer/`, nhấp đúp **`1_Click_Setup.bat`**:
   - Tự động đăng ký Native Messaging Host cho **Chrome**, **Cốc Cốc** và **Edge** (ID cố định, không cần nhập tay).
   - Tự động **copy đường dẫn `StreamSniffer/` vào Clipboard**.
   - Tự động mở **Chrome** (`chrome://extensions`) và **Cốc Cốc** (`coccoc://extensions`) kèm cờ `--load-extension`.
2. Nếu trình duyệt đang mở sẵn trước đó khiến `--load-extension` chưa tự nạp vĩnh viễn:
   - Bật **Developer mode** ở góc trên bên phải.
   - Bấm **Load unpacked** -> nhấn **`Ctrl + V`** -> **Enter** (đường dẫn đã được copy sẵn!).

> **Lưu ý kỹ thuật**: Chrome và Cốc Cốc bảo vệ file `Preferences` / `Secure Preferences` bằng chữ ký HMAC nên không cho phép script bên ngoài tự bật Developer mode hay cài extension vĩnh viễn ngầm (tránh phần mềm độc hại). Dùng `--load-extension` kết hợp copy sẵn đường dẫn là cách nhanh và an toàn nhất.

> Yêu cầu trên Windows: **Python 3** (tích *Add Python to PATH*) và khuyến nghị **FFmpeg** trên `PATH` để ghép `.mp4` siêu tốc.

## Cách dùng
- Mở trang web xem phim (ví dụ `film4k.pl`) và bấm **Play**.
- Mở popup **StreamSniffer Pro**, chọn độ phân giải (`1080p`, `720p`, ...) và phụ đề đi kèm (nếu có):
  - **⬇ Download** (hoặc **⬇ Download + Sub**): Link `M3U8/HLS` tải 24 luồng song song + ghép `.mp4`; link `HTTP/MP4` đẩy thẳng sang `C:\Program Files\iLoad`. Phụ đề bắt được (`.vtt`, `.srt`, HLS subtitle) sẽ tự động tải về, chuyển sang chuẩn **`.srt`** và đặt **cùng tên với file phim**.
  - **iLoad**: Gửi thẳng URL sang `C:\Program Files\iLoad` (và tự lưu kèm phụ đề `.srt`).
  - **📋**: Copy lệnh `ffmpeg` kèm đầy đủ Headers.
- Tuỳ chỉnh đường dẫn `iLoad`, số luồng (`threads`), hoặc thư mục lưu (`output_dir`) trong `StreamSniffer/config.json`.
