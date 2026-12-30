## Trạm dừng chân

Trên một tuyến đường thẳng có **m xe khách** và **n trạm dừng chân**. Ta biểu diễn tuyến đường trên một trục số, trong đó mỗi đơn vị tương ứng với **1 km**.

- Xe khách thứ *i* đang ở vị trí **aᵢ**.
- Trạm dừng chân thứ *j* nằm ở vị trí **bⱼ**.

Mỗi xe sẽ di chuyển đến trạm dừng chân gần nhất.

**Yêu cầu:** Với mỗi xe, hãy xác định quãng đường ngắn nhất mà xe cần di chuyển để đến một trạm dừng chân.

---

### 📥 Dữ liệu vào

- Dòng 1: Hai số nguyên dương **m, n** — số lượng xe khách và số lượng trạm dừng chân.
- Dòng 2: **m** số nguyên dương a₁, a₂, …, aₘ — vị trí của các xe.
- Dòng 3: **n** số nguyên dương b₁, b₂, …, bₙ — vị trí của các trạm.

### 📤 Dữ liệu ra

In ra một dòng gồm **m số nguyên**. Số thứ *i* là khoảng cách ngắn nhất từ xe thứ *i* đến một trạm dừng chân.

Các kết quả phải được in theo đúng thứ tự xuất hiện của các xe trong dữ liệu vào.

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

- Xe ở vị trí 12 chọn trạm tại vị trí 10: khoảng cách là |12 − 10| = **2 km**.
- Xe ở vị trí 25 chọn trạm tại vị trí 30: khoảng cách là |25 − 30| = **5 km**.
- Xe ở vị trí 40 cách trạm tại vị trí 30 và 50 đều **10 km**.
- Xe ở vị trí 50 đã ở đúng vị trí trạm: khoảng cách là **0 km**.
- Xe ở vị trí 70 chọn trạm tại vị trí 80: khoảng cách là **10 km**.

**Kết quả:** `2 5 10 0 10`.