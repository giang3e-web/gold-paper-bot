# Dữ liệu bot mô phỏng

**Giao dịch mô phỏng (paper trading), không phải tiền thật.**

Nhánh này chỉ do bot ghi. Mỗi lần bot chạy là một commit, nên lịch sử commit cho thấy mỗi lệnh được ghi lúc nào.

- `index.html` (và bản sao `dashboard.html`): trang theo dõi, GitHub Pages phục vụ tại https://giang3e-web.github.io/gold-paper-bot/
- `state.json`: số dư ảo, lệnh đang mở, lần chạy gần nhất.
- `trades.json`: các lệnh đã đóng.
- `equity.json`: số dư và vốn ảo theo thời gian.
- `candles.json`: nến 15 phút gần nhất dùng cho biểu đồ.
