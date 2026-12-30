## 🚍 Trạm dừng chân

Trên một tuyến đường thẳng có **m xe khách** và **n trạm dừng chân**. Ta biểu diễn tuyến đường trên một trục số, mỗi đơn vị tương ứng với **1 km**.

- Xe khách thứ *i* đang ở vị trí **aᵢ**.
- Trạm dừng chân thứ *j* nằm ở vị trí **bⱼ**.

Mỗi xe sẽ di chuyển đến trạm dừng chân gần nhất.

**Yêu cầu:** Với mỗi xe, hãy xác định quãng đường ngắn nhất mà xe cần di chuyển để đến một trạm dừng chân.

### 📌 Ràng buộc

- 1 ≤ m, n ≤ 10⁵.
- 1 ≤ aᵢ, bⱼ ≤ 10⁶.

### 🏆 Thang điểm

| Subtask | Ràng buộc | Điểm |
|:--:|:--|:--:|
| 1 | m, n ≤ 10³ | 1,4 điểm (70%) |
| 2 | m, n ≤ 10⁵ | 0,6 điểm (30%) |

### Ví dụ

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

### Giải thích

- Xe ở vị trí 12 chọn trạm tại vị trí 10: khoảng cách là **2 km**.
- Xe ở vị trí 25 chọn trạm tại vị trí 30: khoảng cách là **5 km**.
- Xe ở vị trí 40 cách trạm tại vị trí 30 và 50 đều **10 km**.
- Xe ở vị trí 50 đã ở đúng vị trí trạm: khoảng cách là **0 km**.
- Xe ở vị trí 70 chọn trạm tại vị trí 80: khoảng cách là **10 km**.

**Kết quả:** `2 5 10 0 10`.
