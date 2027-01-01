# StreamSniffer Pro (VDH Clone + Multi-thread HLS + iLoad)

Tất cả gói gọn trong **1 thư mục duy nhất**: `StreamSniffer/`.

## Cài đặt 1-Click cho Chrome & Cốc Cốc
1. Mở thư mục `StreamSniffer/`, nhấp đúp **`1_Click_Setup.bat`**:
   - Tự động đăng ký Native Messaging Host cho **Chrome**, **Cốc Cốc** và **Edge** (ID cố định, không cần nhập tay).
   - Tự động **copy đường dẫn `StreamSniffer/` vào Clipboard**.
   - Tự động mở **Chrome** (`chrome://extensions`) và **Cốc Cốc** (`coccoc://extensions`).
2. Bật **Developer mode** -> **Load unpacked** -> **`Ctrl + V`** -> **Enter**.

> Yêu cầu trên Windows: **Python 3** (tích *Add Python to PATH*) và **FFmpeg** (`winget install Gyan.FFmpeg`).

## Tính năng chính (Tất cả trong 1 nút `⬇ Download`)
- **Bắt trọn link & phụ đề**: Tự bắt link `HLS/M3U8` (ưu tiên luồng độ phân giải cao & thời lượng dài nhất lên đầu), audio tách riêng, và phụ đề rời/nhúng (`.vtt`, `.srt`, `<track>`).
- **Chọn nơi lưu tùy ý**: Bấm **Đổi...** ngay trên thanh **Lưu tại:** để chọn bất kỳ thư mục nào trên ổ `C:\`, `D:\`, ...
- **1 nút `⬇ Download` duy nhất**:
  1. Tải toàn bộ video (+ audio tách riêng nếu có) ở tốc độ **24 luồng song song**.
  2. Tự bóc header giả (`.png`/`.gif`), giữ nguyên `#EXT-X-DISCONTINUITY` và ghép bằng **FFmpeg (`local.m3u8` -> `.mp4` chuẩn `+faststart`)**.
  3. Hậu kiểm file `.mp4` bằng **`ffprobe`** (nếu lỗi hoặc thiếu thời lượng sẽ tự fallback tải trực tiếp qua FFmpeg như VDH).
  4. Tự động tải phụ đề về chuẩn **`.srt`** đặt trùng tên phim.
  5. **Tự mở video** lên xem ngay sau khi hoàn tất (có thể bật/tắt bằng ô `☑ Tự mở`).
- **Quản lý file**: Bấm **📂** để mở thư mục lưu, hoặc **📁 Đã tải** để xem dung lượng và xóa file.
