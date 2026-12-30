# ct_ts10_26_d — Trạm dừng chân

Bộ kiểm thử cho đề [TS10 Cần Thơ 2026 - Trạm dừng chân](https://oj.clue.edu.vn/problem/ct_ts10_26_d).

- Test 01–35: Subtask 1, m,n ≤ 1000 (70%).
- Test 36–50: Subtask 2, m,n ≤ 100000 (30%).
- Bao gồm mẫu, biên, trùng vị trí, hòa khoảng cách, thứ tự tăng/giảm, phân bố tập trung, quy luật và dữ liệu ngẫu nhiên.

Chạy:
```bash
python generate_tests.py
```

Lệnh trên tạo các cặp `XX.in` / `XX.out` ngay trong thư mục này. Output được tính bằng cách sắp xếp các vị trí trạm và tìm kiếm nhị phân, độ phức tạp O(n log n + m log n).

Chỉ thêm testdata độc lập; không sửa danh sách bài A/B/C trong `data/problems.json`.
