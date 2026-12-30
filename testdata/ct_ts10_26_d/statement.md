# TS10 Cần Thơ 2026 – Trạm dừng chân

## Đề bài

Trên một tuyến đường thẳng có **m xe khách** đang lưu thông và **n trạm dừng chân** được xây dựng dọc theo tuyến đường. Ta biểu diễn tuyến đường trên một trục số, trong đó mỗi đơn vị trên trục số tương ứng với 1 km.

Hiện tại:

- Xe khách thứ \(i\) đang ở vị trí \(a_i\) (\(1 \le i \le m\)).
- Trạm dừng chân thứ \(j\) nằm ở vị trí \(b_j\) (\(1 \le j \le n\)).

Khi cần nghỉ ngơi hoặc tiếp nhiên liệu, mỗi xe sẽ di chuyển đến **trạm dừng chân gần nhất**. Quãng đường xe phải di chuyển chính là khoảng cách giữa vị trí hiện tại của xe và vị trí trạm được chọn.

**Yêu cầu:** Với mỗi xe, hãy xác định quãng đường ngắn nhất mà xe đó cần di chuyển để đến một trạm dừng chân.

## Input

- Dòng đầu tiên chứa hai số nguyên dương \(m\) và \(n\): số lượng xe khách và số lượng trạm dừng chân.
- Dòng thứ hai chứa \(m\) số nguyên dương \(a_1,a_2,\ldots,a_m\), trong đó \(a_i\) là vị trí của xe thứ \(i\).
- Dòng thứ ba chứa \(n\) số nguyên dương \(b_1,b_2,\ldots,b_n\), trong đó \(b_j\) là vị trí của trạm dừng chân thứ \(j\).

## Output

In ra một dòng gồm \(m\) số nguyên. Số thứ \(i\) là quãng đường ngắn nhất mà xe thứ \(i\) phải di chuyển để đến một trạm dừng chân.

Các kết quả được in theo đúng thứ tự của các xe trong dữ liệu vào.

## Ràng buộc

- \(1 \le a_i,b_j \le 10^6\).

## Thang điểm

| Subtask | Ràng buộc | Điểm |
|:--:|:--|:--:|
| 1 | \(m,n \le 10^3\) | 70% |
| 2 | \(m,n \le 10^5\) | 30% |

## Ví dụ

**Input**
```text
5 4
12 25 40 50 70
10 30 50 80
```

**Output**
```text
2 5 10 0 10
```

## Giải thích ví dụ

- Xe ở vị trí 12 chọn trạm tại vị trí 10, quãng đường là \(|12-10|=2\) km.
- Xe ở vị trí 25 chọn trạm tại vị trí 30, quãng đường là \(|25-30|=5\) km.
- Xe ở vị trí 40 chọn trạm tại vị trí 50, quãng đường là \(|40-50|=10\) km.
- Xe ở vị trí 50 đã ở đúng vị trí một trạm, nên quãng đường là 0 km.
- Xe ở vị trí 70 chọn trạm tại vị trí 80, quãng đường là \(|70-80|=10\) km.

Vì vậy, kết quả cần in ra là `2 5 10 0 10`.
