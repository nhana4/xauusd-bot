# XAUUSD bot (VN ELLIOTT)

Bot chạy trên GitHub Actions, không cần máy tính bật. Mỗi lần chạy, bot:

1. Lấy nến 5m và 15m XAU/USD từ Twelve Data (2 lượt gọi API).
2. Tính MACD(12,26,9).
3. Đối chiếu với `plan.json` và kiểm tra:
   - vùng chờ, kèm 3 bước tín hiệu;
   - vùng cuối sóng, kèm phân kỳ MACD;
   - mức vô hiệu;
   - lệnh đã báo trước đó chạm SL hoặc TP.
4. **Chỉ gửi Telegram khi có tín hiệu.**

Bot không đặt lệnh và không truy cập tài khoản giao dịch nào.

## File

| File | Vai trò |
|---|---|
| `bot.py` | Chương trình kiểm tra |
| `plan.json` | Kế hoạch ngày (vùng chờ, cuối sóng, vô hiệu). **Claude cập nhật file này sau mỗi lần phân tích** |
| `state.json` | Trạng thái chống báo lặp. Bot tự ghi, không cần sửa |
| `.github/workflows/check.yml` | Lịch chạy |

## Cài đặt (một lần)

1. **Tạo kho:** trên github.com, bấm **New repository**, đặt tên `xauusd-bot`, chọn **Private** (riêng tư) hoặc **Public** (công khai).
2. **Đưa file lên:** đưa toàn bộ thư mục này lên kho, gồm cả thư mục `.github`.
3. **Thêm Secrets:** vào **Settings → Secrets and variables → Actions → New repository secret**. Tạo 3 mục:
   - `TWELVEDATA_API_KEY`
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`
4. **Chạy thử:** vào tab **Actions → xauusd-check → Run workflow**. Nếu bước "Kiểm tra giá" in ra "Không có tín hiệu" hoặc "Ngoài giờ kiểm tra", và Telegram không báo lỗi, là đã chạy được.

## Tần suất kiểm tra

- Kho **công khai**, kiểm tra mỗi 5 phút (Actions miễn phí cho kho công khai). Ai cũng xem được code, `plan.json` và `state.json`, nhưng Secrets vẫn được giấu kín.
- Nếu chuyển sang kho riêng tư: đổi `*/5` thành `*/15` và `45,50,55` thành `45` trong `check.yml` để không vượt 2.000 phút miễn phí mỗi tháng.
- Bot chỉ kiểm tra từ thứ Hai đến thứ Sáu, 06:45–23:00 giờ Việt Nam.

## Quy tắc báo (theo kênh VN ELLIOTT)

- 🟡 **Giá vào vùng chờ, CHƯA vào lệnh.** Tin báo nói rõ đã có bước nào và còn chờ mốc giá nào.
- 🟢 **Đủ 3 bước:**
  1. sóng điều chỉnh đủ a-b-c, đáy c (Buy) hoặc đỉnh c (Sell) nằm trong vùng;
  2. sóng tiên phong phá đỉnh b (Buy) hoặc đáy b (Sell), MACD 5m cắt theo chiều lệnh;
  3. hồi tạo đáy cao hơn (Buy) hoặc đỉnh thấp hơn (Sell), rồi có nến xác nhận đóng qua đỉnh hoặc đáy tiên phong.

  Tin báo kèm giá vào, SL (cách đáy hoặc đỉnh c 3 giá) và TP lấy từ kế hoạch.
- ⚠️ **Cuối sóng / đảo chiều:** nhắc chốt bớt hoặc dời SL, không đuổi theo chiều cũ.
- ❌ **Kịch bản sai:** khi nến 15m đóng cửa qua mức vô hiệu. Nhắn Claude "Phân tích" để đếm sóng lại.
- ✅ / ❌ Lệnh đã báo chạm TP1 hoặc SL.
- **Chống báo lặp:** cùng loại báo, cùng vùng, cùng trạng thái trong 2 giờ thì không báo lại.
- **Kế hoạch cũ:** nếu `plan.json` cũ hơn 26 giờ, bot dừng kiểm tra vùng và nhắc một lần.

### Vùng sóng C

Vùng chờ đặt ở **cuối sóng B** để đánh sóng C cùng chiều khung lớn. Thêm vào vùng trong `check.zones`:

```json
{"name": "Sell sóng C sau đỉnh B", "side": "SELL", "lo": 3836, "hi": 3873,
 "tp": [3776, 3700], "wave": "C", "a_start": 4149, "a_end": 3427}
```

- `a_start` / `a_end`: điểm đầu và điểm cuối sóng A. A phải cùng chiều lệnh (Sell C: A giảm, Buy C: A tăng). Thiếu hoặc sai chiều thì vùng được coi như vùng thường.
- 3 bước giữ nguyên: a-b-c mà bot thấy trong vùng chính là sóng B, điểm c là cuối sóng B.
- TP thêm đích **0.618 × A** và **C = A** (1.0 × A) tính từ cuối B. EA vẫn giới hạn bằng trần ATR và vùng cuối sóng.
- Từ lúc có plan, nến 15m đóng qua gốc sóng A (`a_start`) thì bỏ vùng đó: sóng B chưa xong hoặc đếm sai.

Giới hạn: máy chỉ kiểm tra được cấu trúc a-b-c và nhịp phá b bằng đỉnh/đáy swing. Nó không đếm chính xác 5 sóng nhỏ bên trong sóng tiên phong. Hãy nhìn lại biểu đồ trước khi vào lệnh.

## Chạy thử trên máy

```
DRY_RUN=1 FIXTURE_DIR=<thư mục có 5min.json, 15min.json> NOW_VN="2026-12-07 10:00" python bot.py
```

*Phân tích tham khảo, không phải khuyến nghị đầu tư.*
