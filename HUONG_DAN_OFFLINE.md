# TranTu Offline Chrome v1

Mở website bằng Chrome khi có mạng, đợi nút Offline hiện, mở trang Offline một lần rồi thử tắt mạng và tải lại. Trang offline là workspace riêng, chưa giữ toàn bộ giao diện chính.
Dữ liệu nằm trong IndexedDB trên từng máy, không đồng bộ Supabase. Không xóa dữ liệu website nếu chưa sao lưu. Xuất JSON chỉ chứa đề. Không có compiler C++, contest, đăng nhập hay AI offline. Không cache testcase bí mật. Service Worker chỉ cache trang offline và dùng fallback khi điều hướng thất bại. Cần kiểm thử Chrome và Render trước khi merge/deploy.
