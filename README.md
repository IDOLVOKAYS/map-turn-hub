# Map Turn Hub v2.2 (FiveM - 8 Turn)

Giao diện gộp **8 tool tự động cho FiveM** về 1 ứng dụng Cyberpunk Neon duy nhất, tích hợp **Auto-Scale mọi độ phân giải (`720p` / `1080p` / `2K`) & đa màn hình**, **Zero-Copy chụp màn hình siêu nhẹ**, **Mini HUD xuyên chuột góc màn hình** và **đổi phím nóng tùy ý** (mặc định **`F3`**).

## Danh sách 8 Turn tích hợp
1. **Audition V3**:
   - **Tự vào phòng (Auto-Room delay 1–2s)**: Hỗ trợ cả 2 chế độ — **Vào phòng sẵn** (tự nhấn `[E]` → chỉ vào đúng phòng bài **`♪ Anesthesia`** → tự bấm **`SẴN SÀNG`**, phân biệt `HỦY SẴN SÀNG` không tự hủy, tự `RỜI PHÒNG` nếu chủ phòng đổi bài khác, có nút **Chụp mẫu phòng**) và **Tạo phòng mới** (tự chọn bài `Anesthesia — NCS` & đợi đủ `1..5` người sẵn sàng → `BẮT ĐẦU`).
   - **Tự ăn/uống** khi đứng ngoài máy Queen Dance và chỉ số HUD xuống **dưới 40**. Đặt đồ ăn vào ô `1` và nước vào ô `2`. Dùng **Quét HUD** để xem hai số đang đọc. Nếu HUD đã đổi chỗ, dùng **Chọn vùng HUD** và kéo sát hai ô đồ ăn và nước. Hub đọc HUD khi dùng xong vật phẩm và mỗi **10 giây** trong lúc chờ. Khi thiếu tín hiệu từ thanh sử dụng, Hub dùng lịch chờ dự phòng khoảng 40 giây mỗi đợt. Hub mở phòng khi các chỉ số đang bù đạt **ít nhất 85**.
   - **Tự nhảy chuẩn**: Nhận diện mũi tên, tự đảo chiều nút đỏ, canh viên bi bấm `SPACE`, hỗ trợ giới hạn 50% ở `>= 12` phím (`F4`) và tinh chỉnh bấm sớm `[ / ]`.
2. **Speed Rhythm V2 (PRO V3 - 3 làn Laser ngang)**: Hồi quy tuyến tính đường đi tia laser trên toàn lượt ở khe trống giữa các làn, luồng bắn phím độc lập ưu tiên `TIME_CRITICAL` (`↑ ↓ ← →` + `SPACE` + đảo chiều vòng đỏ), tích hợp **Auto-Tune Perfect** tự đọc chữ `PERFECT` / `RẤT TỐT` dưới `COMBO` để tinh chỉnh bù trễ `ms`, phím `[ / ]` chỉnh `±1.0 ms`, `F4` giới hạn 50% từ `>= 11` nốt.
3. **Vắt Sữa Bò [E]**: Quét mẫu `[E]` (kể cả trên nền tuyết sáng) và tự giải minigame vòng tròn `W/A/S/D` **đa màu theo mọi Theme game** (xanh lá, vàng, hồng, tím, cyan...), nạp 8 mẫu glyph thật và chống bấm đúp hủy thao tác.
4. **Câu Cá V3**: Tự bấm phím `4` -> click `Confirm` -> quét hồ nước và bám chuột theo cá mục tiêu (tự co giãn tọa độ theo cửa sổ FiveM).
5. **Đấm Bốc (Bao Đấm)**: Hỗ trợ cả giao diện Xanh Mint và Hồng tím, tự click **Bắt đầu**, bấm nhanh `Q / D` (`1ms SendInput`) và tự click **Tập tiếp**.
6. **Mở Rác (Auto E)**: Nhấn giữ phím `E` chuẩn DirectInput theo chu kỳ tùy chỉnh (mặc định `5s`).
7. **Chặt Cây PRO [E]**: Tách lõi chữ `[E] CHẶT CÂY` chống nhiễu nền cỏ/tuyết, tự nhường phím khi Alt+Tab ra ngoài FiveM, tự mở túi và kéo gỗ (`Gỗ cứng` / `Gỗ quý`) xuống ô trống ở **ĐỒ DƯỚI ĐẤT** khi túi đầy (hỗ trợ **Test Vứt `F10`**).
8. **Rã Xe Max**: Auto lăn chuột xuống siêu tốc theo nhịp (`SendInput` pre-allocated chia xung mượt), hỗ trợ thanh trượt và phím chỉnh nhanh ngay trong game (`[ / ]` ±3 nấc, `- / =` ±0.05s).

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
