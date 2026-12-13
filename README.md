# TranTu OJ — Nền tảng luyện lập trình

Giao diện luyện lập trình bằng tiếng Việt, Flask + SQLite, chấm qua Judge0, có lịch sử nộp bài, bảng xếp hạng, hồ sơ học sinh và module admin riêng.

## Chức năng có trong mã nguồn
- Danh sách bài tập được nạp từ `data/problems.json` hoặc ngân hàng đề GitHub đã cấu hình; tìm kiếm theo mã/tên/chủ đề; trang bài có Input/Output, ví dụ, giải thích, giới hạn và subtasks.
- Đăng ký tự do với username duy nhất; tài khoản mới được kích hoạt ngay và có thể đăng nhập. Mật khẩu được băm; tài khoản thường không có quyền admin.
- Đăng nhập/đăng xuất, hồ sơ với giới thiệu và màu avatar.
- Nộp C++ qua Judge0, chấm từng test theo subtask, lưu mã nguồn/lịch sử/chi tiết verdict; cập nhật điểm tốt nhất vào bảng xếp hạng.
- Khu vực admin tại `/admin`; API quản trị thêm/sửa/xóa bài được tách trong `oj/admin.py` và các route admin của `app.py`. Quyền quản trị chỉ được gán qua cấu hình bootstrap admin.
- `/health` báo tình trạng tải ngân hàng đề.

## Cài đặt và chạy local
Yêu cầu Python 3.10+ và kết nối mạng để cài thư viện:

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
python -m pip install -r requirements.txt
```

Thiết lập biến môi trường trước khi chạy. Sao chép `.env.example` thành `.env` rồi nạp các giá trị bằng công cụ môi trường của bạn; Flask không tự đọc `.env` nếu chưa cài/cấu hình dotenv. Ít nhất cần:

- `SECRET_KEY`: chuỗi bí mật ngẫu nhiên, không dùng giá trị mẫu khi triển khai.
- `ADMIN_USERNAME` và `ADMIN_PASSWORD`: thông tin bootstrap admin.
- `JUDGE0_URL`: URL của instance Judge0 hoạt động; thêm `JUDGE0_API_KEY` nếu instance yêu cầu.
- `DATABASE_PATH`: đường dẫn DB SQLite có quyền ghi.

Khởi động:

```bash
python -m flask --app app run
```

Mở `http://127.0.0.1:5000`. Không chạy `--debug` trên máy chủ công khai. Khi admin đăng nhập, mở `/admin` để duyệt học sinh. Không chia sẻ mật khẩu admin hoặc `SECRET_KEY`.

## Judge0
Mặc định `JUDGE0_URL=https://ce.judge0.com` và language ID `54` (C++ GCC 9.2.0). Dịch vụ công khai có thể giới hạn tần suất, thay đổi chính sách hoặc không truy cập được từ một số mạng. Nộp bài thật chỉ hoạt động khi endpoint cấu hình đúng và có thể truy cập; test mô phỏng không thay thế kiểm thử end-to-end.

## Kiểm thử
```bash
python -m pytest -q
```

`tests/test_problem_bank.py` kiểm tra cấu trúc ngân hàng đề, điểm subtask và giới hạn thời gian; `tests/test_problem_bank_reference.py` kiểm tra dữ liệu test ẩn có định dạng hợp lệ. Các kiểm thử này không thay thế việc nộp thử trên Judge0 thật.

## Lưu ý quan trọng về ngân hàng đề
Dữ liệu `data/problems.json` trên nhánh `main` hiện có 16 bài. Số bài thực tế trên máy chủ còn phụ thuộc cấu hình `GITHUB_OWNER`, `GITHUB_REPO`, `GITHUB_BRANCH` và `PROBLEMS_PATH`. Không nên coi số lượng bài hiển thị trên giao diện là số đề thi chính thức đã được thẩm định nguồn.

## Database on Render (PostgreSQL)

The application supports SQLite for local development/tests and PostgreSQL for a persistent hosted database. On Render, set the environment variable `DATABASE_URL` to the PostgreSQL connection URL from your managed database provider. The application logs `Database backend: PostgreSQL` at startup when it recognizes a PostgreSQL URL; the connection URL itself is not logged.

The schema initializer creates missing tables and adds known missing columns in place. It does not drop tables or delete account/contest rows. The existing application data in a SQLite file is **not automatically copied** into PostgreSQL just by setting `DATABASE_URL`; back up and migrate any records that exist only in the old SQLite database before switching storage. Never commit the database URL, password, or API tokens to this repository.


## Chấm điểm theo kiểu VNOI / Codeforces

Mỗi bài hỗ trợ `time_limit` (giây) và `memory_limit` (KB); các giới hạn này được gửi tới Judge0 cho từng test. Judge0 chịu trách nhiệm cô lập tiến trình và áp dụng giới hạn tài nguyên, vì vậy cần cấu hình một instance Judge0 có sandbox hoạt động đúng.

Mặc định, TranTu OJ giữ cách tính điểm tương thích cũ: điểm được chia theo từng test trong subtask. TranTu OJ mặc định chấm kiểu VNOI (chỉ nhận điểm subtask khi **tất cả** test trong subtask đều AC). Có thể đặt rõ trường sau trong object bài ở `data/problems.json` hoặc dữ liệu bài do admin quản lý:

```json
{
  "scoring_mode": "subtask"
}
```

Giá trị `"test"` sẽ bật cách chấm điểm riêng từng test. Bỏ trường này tương đương `"subtask"`. Test ẩn vẫn được giữ ở phía server; API bài tập công khai chỉ trả metadata subtask, không trả nội dung input/output của test.
