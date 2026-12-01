# Map Turn Hub (FiveM)

Giao diện gộp 6 tool tự động cho FiveM về 1 ứng dụng duy nhất, quy toàn bộ phím bật/tắt về **`F3`**.

## Danh sách Turn tích hợp
1. **Audition V3**: Nhận diện mũi tên, tự đảo chiều nút đỏ, delay lượt đầu `0.22s`, canh viên bi bấm `SPACE`, hỗ trợ giới hạn 50% ở >=12 phím (`F4`) và tinh chỉnh bấm sớm `[ / ]`.
2. **Vắt Sữa Bò [E]**: Quét mẫu `[E]` và tự giải minigame vòng tròn `W/A/S/D`, hỗ trợ chụp mẫu và kéo chọn vùng quét đa màn hình.
3. **Câu Cá V3**: Tự bấm phím `4` -> click `Confirm` -> quét hồ nước và bám chuột theo cá mục tiêu.
4. **Đấm Bốc (Bao Đấm)**: Hỗ trợ cả giao diện Xanh Mint và Hồng tím, tự click **Bắt đầu**, bấm nhanh `Q / D` (1ms SendInput) và tự click **Tập tiếp**.
5. **Mở Rác (Auto E)**: Nhấn giữ phím `E` chuẩn DirectInput theo chu kỳ tùy chỉnh (mặc định `5s`).
6. **Chặt Cây PRO [E]**: Quét chữ `[E] CHẶT CÂY` (có lọc tuyết trắng), tự nhận diện đang chặt cây, tự mở túi (dual VK+ScanCode `SendInput`) và kéo gỗ (`Gỗ cứng` / `Gỗ quý`) xuống ô trống thích ứng ở **ĐỒ DƯỚI ĐẤT** khi túi đầy (hỗ trợ tự bám màn hình FiveM & **Test Vứt `F10`**).

## Cách cài đặt & chạy
```bash
pip install -r requirements.txt
```
Sau đó nhấp đúp file `run_hub.bat` (chạy không cửa sổ đen CMD/Python, tự nâng quyền Administrator).

## Phím nóng
- **`F3`**: Bật / Tắt turn đang chọn trên giao diện.
- **`END`**: Dừng khẩn cấp turn đang chạy.
- **`Ctrl + -` / `Ctrl + +` / `Ctrl + 0`**: Thu nhỏ / Phóng to / Về mặc định 80% (hoặc dùng thanh Zoom trên tiêu đề / kéo viền cửa sổ).
