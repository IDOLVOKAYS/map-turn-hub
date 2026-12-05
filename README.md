# Map Turn Hub (FiveM)

Giao diện gộp **7 tool tự động cho FiveM** về 1 ứng dụng duy nhất, tích hợp **Auto-Scale mọi độ phân giải (`720p` / `1080p` / `2K`) & đa màn hình**, **Mini HUD xuyên chuột góc màn hình** và **đổi phím nóng tùy ý** (mặc định **`F3`**).

## Danh sách 7 Turn tích hợp
1. **Audition V3**: Nhận diện mũi tên, tự đảo chiều nút đỏ, tự bắt bài mới liên hoàn không cần tắt/bật lại, canh viên bi bấm `SPACE`, hỗ trợ giới hạn 50% ở >=12 phím (`F4`) và tinh chỉnh bấm sớm `[ / ]`.
2. **Vắt Sữa Bò [E]**: Quét mẫu `[E]` (kể cả trên nền tuyết sáng) và tự giải minigame vòng tròn `W/A/S/D` **đa màu theo mọi Theme game** (xanh lá, vàng, hồng, tím, cyan...), nạp 8 mẫu glyph thật và chống bấm đúp hủy thao tác.
3. **Câu Cá V3**: Tự bấm phím `4` -> click `Confirm` -> quét hồ nước và bám chuột theo cá mục tiêu (tự co giãn tọa độ theo cửa sổ FiveM).
4. **Đấm Bốc (Bao Đấm)**: Hỗ trợ cả giao diện Xanh Mint và Hồng tím, tự click **Bắt đầu**, bấm nhanh `Q / D` (`1ms SendInput`) và tự click **Tập tiếp**.
5. **Mở Rác (Auto E)**: Nhấn giữ phím `E` chuẩn DirectInput theo chu kỳ tùy chỉnh (mặc định `5s`).
6. **Chặt Cây PRO [E]**: Tách lõi chữ `[E] CHẶT CÂY` chống nhiễu nền cỏ/tuyết, tự nhường phím khi Alt+Tab ra ngoài FiveM, tự mở túi và kéo gỗ (`Gỗ cứng` / `Gỗ quý`) xuống ô trống ở **ĐỒ DƯỚI ĐẤT** khi túi đầy (hỗ trợ **Test Vứt `F10`**).
7. **Rã Xe Max**: Auto lăn chuột xuống siêu tốc theo nhịp (`SendInput` chia xung mượt), hỗ trợ thanh trượt và phím chỉnh nhanh ngay trong game (`[ / ]` ±3 nấc, `- / =` ±0.05s).

## Cách cài đặt & chạy
```bash
pip install -r requirements.txt
```
Sau đó nhấp đúp file **`run_hub.bat`** (chạy trực tiếp bằng `pythonw`, không hiện cửa sổ đen CMD, tự nâng quyền Administrator).

## Phím nóng & Tiện ích
- **`F3`** *(hoặc phím bất kỳ đổi trong nút **⚙ Phím & HUD** — hỗ trợ cả `Mouse4`, `Mouse5`, `~`, `F2`...)*: Bật / Tắt turn đang chọn.
- **`END`**: Dừng khẩn cấp turn đang chạy.
- **Mini HUD góc màn hình**: Hiển thị trạng thái đang chạy xuyên chuột, không che game và tự ẩn khỏi ảnh chụp màn hình của bot.
- **`Ctrl + -` / `Ctrl + +` / `Ctrl + 0`**: Thu nhỏ / Phóng to / Về mặc định giao diện Hub.
