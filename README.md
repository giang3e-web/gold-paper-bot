# Bot vàng XAU/USD mô phỏng

> **Giao dịch mô phỏng (paper trading), không phải tiền thật.** Bot không kết nối sàn và không đặt lệnh thật.
> Kết quả quá khứ không bảo đảm kết quả tương lai. Đây không phải lời khuyên đầu tư.

**Trang theo dõi:** https://giang3e-web.github.io/gold-paper-bot/

Bot chạy một chiến lược theo xu hướng trên giá vàng thật với số dư ảo 10.000 USD:

- Vào lệnh khi EMA 20 cắt EMA 50 trên khung 5 phút, cùng chiều xu hướng EMA 200 khung 1 giờ.
- Cắt lỗ 1,5 × ATR(14), chốt lời 3 × ATR(14), rủi ro 1% số dư ảo mỗi lệnh, tối đa 1 lệnh mở.
- GitHub Actions chạy bot theo lịch 5 phút một lần khi thị trường mở cửa (GitHub đôi khi chạy trễ vài phút). Trang theo dõi làm mới sau mỗi lần bot chạy.
- Lệnh vào ở giá lúc bot chạy. Lệnh ra khi giá chạm cắt lỗ hoặc chốt lời. Có phí chênh lệch giả định 0,30 USD, không có trượt giá thật. Ở khung 5 phút phí này chiếm một phần đáng kể biên độ mỗi nến, nên ảnh hưởng nhiều đến kết quả.
- Bot không sửa, xoá hay ghi bù lệnh cũ. Mỗi lần chạy là một commit trên nhánh `bot-data`, nên lịch sử commit cho thấy mỗi lệnh được ghi lúc nào.

## Nguồn giá

Mặc định: Yahoo Finance, mã GC=F (hợp đồng tương lai vàng COMEX, cao hơn vàng giao ngay vài USD). Giá này thường trễ khoảng 10 phút, nên lệnh vào ở giá mới nhất mà nguồn có lúc bot chạy.
Nếu repo có secret `TWELVEDATA_API_KEY`, bot dùng giá XAU/USD giao ngay của Twelve Data (khoảng 600 lượt mỗi ngày, trong mức miễn phí 800).
Thêm secret: **Settings → Secrets and variables → Actions → New repository secret**.

## Cấu trúc

- `bot/paper_bot.py`: bot mô phỏng. `bot/config.json`: thông số. `bot/loop.py`: dùng khi muốn chạy liên tục mỗi phút (khung 1 phút), hiện không dùng.
- `dashboard/index.html`: trang theo dõi (biểu đồ dùng Lightweight Charts™ của TradingView).
- `bot/make_video.py`: video tổng kết tuần. Tải ở **Actions → Weekly video → Artifacts**.
- `.github/workflows/`: lịch chạy tự động.
