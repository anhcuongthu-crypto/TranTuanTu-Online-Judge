# Bộ đề và kiểm thử: CT_TS10_26_D – Trạm dừng chân

Đề gốc: https://oj.clue.edu.vn/problem/ct_ts10_26_d

## Tài liệu
- `statement.md`: đề bài tiếng Việt đã trình bày lại rõ ràng, có Input, Output, ràng buộc, thang điểm, ví dụ và giải thích.
- `generate_tests.py`: chương trình sinh bộ 50 test và output chuẩn.
  
## Phân bố test
- Test 01–35: Subtask 1, (m,n \le 1000), chiếm 70%.
- Test 36–50: Subtask 2, (m,n \le 100000), chiếm 30%.

## Các trường hợp được kiểm tra
- Ví dụ mẫu, kích thước nhỏ nhất, một xe hoặc một trạm.
- Xe trùng vị trí trạm, nhiều vị trí bị lặp.
- Xe nằm ngoài khoảng vị trí các trạm.
- Khoảng cách hòa, khoảng cách bằng 0.
- Dữ liệu tăng dần, giảm dần, xen kẽ, tập trung ở một đoạn hẹp và ngẫu nhiên.
- Các test lớn gần giới hạn tối đa.

## Sinh file .in/.out
Chạy lệnh sau ngay trong thư mục này:

```bash
python generate_tests.py
```

Chương trình tạo 50 cặp file `01.in` / `01.out` đến `50.in` / `50.out`.

Output được tính độc lập bằng cách sắp xếp vị trí các trạm và tìm kiếm nhị phân hai vị trí lân cận của mỗi xe.

**Lưu ý:** Thư mục này là bộ dữ liệu kiểm thử riêng; không thay đổi danh sách bài A/B/C trong `data/problems.json`.
