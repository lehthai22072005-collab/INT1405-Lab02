# Lab 2 — Mini-DHT Registry & Messaging Client

## Thông tin bài nộp

- Sinh viên: **Lê Hồng Thái**
- Mã sinh viên: **N23DCCN054**
- Email trường: **n23dccn054@student.ptithcm.edu.vn**
- Đơn vị: Khoa Công nghệ Thông tin 2, Học viện Công nghệ Bưu chính Viễn thông – Phân viện TP. Hồ Chí Minh
- Môn học: **INT1405 – Hệ thống Phân tán**

Python 3.10+ · TCP socket · Chord 4-bit · dashboard Flask · dữ liệu trong RAM, không cần database.

## Phạm vi Lecture 02

Bài chọn nhánh **RPC client/server** trong đề Communication & Naming (RPC / DNS). `client.py` và `chord.py` tạo lời gọi TCP. Handler trong `node.py` nhận JSON, dispatch thủ tục và trả kết quả. Chord là bài toán dùng RPC để tra tên/địa chỉ và chuyển tin.

Lệnh `python3 client.py lookup 10` gọi thủ tục tra cứu và nhận owner 12. Lệnh `python3 client.py send --to 12 --message "Hello"` kiểm chứng server từ xa xử lý và trả ACK. Hai luồng này xuất hiện trong trace đính kèm.

## Chạy giao diện web (khuyên dùng)

Từ thư mục chứa file chạy, dùng Python 3.10 trở lên. Trên Windows dùng `py -m venv .venv` và thay `.venv/bin/python` bằng `.venv\Scripts\python.exe`.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python web.py
```

Mở **http://127.0.0.1:5050**. Giao diện tối gói gọn trong chiều cao màn hình: vòng Chord bên trái, gửi tin và nhật ký ở giữa, thông tin node bên phải. Finger table, registry và hộp thư có tab riêng; danh sách dài cuộn trong khung. Trên màn hình hẹp, dùng thanh chuyển khu vực bên dưới thay vì cuộn cả trang. Những lần sau chỉ cần `.venv/bin/python web.py`. Không chạy thêm các node CLI trên cùng port khi dùng dashboard.

1. **Tình huống 1:** bấm **Khởi động 4 node**; chờ nhãn **Vòng đã ổn định**. Chọn A làm nguồn, tra cứu khóa 10, rồi gửi tin đến D. Đường lookup lấy từ các RPC thật được vẽ màu vàng.
2. **Tình huống 2:** giữ D được chọn trong phần chuyển nhà, đổi sang port 6004 và bấm **Chuyển**. D vẫn giữ ID 12; hộp thư cũ mất vì tiến trình đã khởi động lại. Định tuyến và địa chỉ được cập nhật qua các node còn sống. Gửi thêm tin và quan sát địa chỉ đích mới.
3. **Tình huống 3:** chọn C trong phần ngắt kết nối, bấm **Ngắt node**. Backend kill tiến trình C để các node còn lại tự phát hiện lỗi. Thử gửi A → D (thành công) và A → C (báo lỗi). Bấm thẻ C, rồi **Bật lại** để xem C tham gia lại với hộp thư trống, rồi gửi một tin mới đến C.

Bấm một node trên vòng hoặc thẻ trạng thái để xem predecessor, successor list; dùng các tab Finger table, Registry và Hộp thư ở khung thông tin node. Khung nhật ký có tab Diễn biến và Log TCP; bấm Đọc log để xem log của node đang chọn. Nút **Dừng tất cả node** dừng các tiến trình do dashboard mở và giải phóng dữ liệu trong RAM. Ctrl+C trong terminal chạy web cũng dọn các tiến trình đó. Port mới của một node chỉ áp dụng trong phiên dashboard hiện tại; lần mở dashboard tiếp theo dùng lại bộ port 5001–5004.

Kiến trúc: **trình duyệt ↔ HTTP/Flask ↔ 4 tiến trình Chord qua TCP**. Dashboard không giả lập node trong JavaScript và không thay thế việc định tuyến bằng một registry trung tâm. Flask là phụ thuộc duy nhất cho web; bản node/CLI vẫn chỉ cần thư viện chuẩn Python.

## RAM và khởi động lại

Không dùng hệ quản trị cơ sở dữ liệu, file JSON hoặc bộ nhớ lưu bền vững cho registry/inbox. Mỗi tiến trình giữ dữ liệu riêng trong RAM:

- Node vẫn chạy nhưng chỉ mất mạng: RAM vẫn còn.
- Node bị dừng hoặc crash: inbox, registry và bảng định tuyến của node đó mất.
- Node khởi động lại: liên hệ bootstrap, tham gia lại vòng, đăng ký địa chỉ của mình và nhận lại các bản ghi registry từ các node còn sống. **Tin nhắn cũ không được khôi phục.**
- Chuyển port trên dashboard hiện thực bằng dừng rồi chạy lại cùng ID ở port mới, nên inbox của node chuyển nhà cũng bắt đầu lại.
- ACK chỉ xác nhận tin đã nhận trong RAM, không xác nhận lưu bền vững. Giao diện giữ 10 tin gần nhất; bộ đếm tính số tin duy nhất nhận trong lần chạy hiện tại.
- Nếu tất cả node đều tắt, dữ liệu RAM của cả vòng mất. File log chỉ phục vụ quan sát và không được đọc để khôi phục trạng thái.

Thư mục `data/` từ bản SQLite cũ, nếu có, không còn được ứng dụng đọc hoặc ghi; các file cũ được giữ nguyên để tránh xóa lịch sử của bạn.

## Chạy bằng dòng lệnh (tùy chọn)

Mỗi `node.py` là một tiến trình độc lập, có socket lắng nghe riêng, predecessor, successor list, finger table, registry và hộp thư. `client.py` là giao diện dòng lệnh để điều khiển node; **không phải node thứ năm**. Khi gửi tin, node được chọn bằng `--entry` tự tra cứu và mở socket gửi đến đích.

## Chạy lần đầu: 4 terminal cho 4 node

Trong **mỗi terminal**, chuyển đến thư mục:

```bash
cd lab2
```

**Terminal A — tạo vòng:**

```bash
python3 node.py --id 1 --port 5001
```

**Terminal B — chờ A báo READY rồi chạy:**

```bash
python3 node.py --id 4 --port 5002 --bootstrap 127.0.0.1:5001
```

**Terminal C:**

```bash
python3 node.py --id 8 --port 5003 --bootstrap 127.0.0.1:5001
```

**Terminal D:**

```bash
python3 node.py --id 12 --port 5004 --bootstrap 127.0.0.1:5001
```

Chạy từng node, chờ READY trước khi mở node kế tiếp. Đợi khoảng 5–10 giây để các bảng định tuyến cập nhật; thời gian có thể tăng nếu máy chậm hoặc có timeout.

```text
A(1) → B(4) → C(8) → D(12) → A(1)
```

Bootstrap chỉ là điểm liên hệ ban đầu, không phải server trung tâm. Có thể dùng bất kỳ node đang sống nào để tham gia vòng.

## Tình huống 1 — Khởi động, tìm, gửi

Mở thêm một terminal để chạy các lệnh điều khiển. Terminal này không tạo thêm node Chord.

```bash
cd lab2
python3 client.py status
```

Mặc định `--entry` là `127.0.0.1:5001`, tức node A. Khi vòng ổn định, bảng của A là:

| Khoảng nhảy | Start | Finger node |
|---|---:|---:|
| +1 | 2 | 4 |
| +2 | 3 | 4 |
| +4 | 5 | 8 |
| +8 | 9 | 12 |

Tra cứu **khóa dữ liệu 10** (không tạo node 10):

```bash
python3 client.py lookup 10
```

Kỳ vọng: N1 chọn finger N8; N8 xác định khóa 10 thuộc successor N12. Trace sẽ ghi N1 → N8 và N8 → N12. Bước cuối có thể là trả địa chỉ successor, không nhất thiết thêm một HTTP/RPC đến successor để kết luận.

Tìm bản ghi địa chỉ của node D, sau đó yêu cầu A gửi tin đến D:

```bash
python3 client.py find 12
python3 client.py send --to 12 --message "Xin chào D, tôi là A"
python3 client.py --entry 127.0.0.1:5004 inbox
```

Node A in `SENT`, node D in `RECEIVED`, client in `ĐÃ NHẬN ACK`. D trả lời A:

```bash
python3 client.py --entry 127.0.0.1:5004 send --to 1 --message "Chào A, D đã nhận tin"
```

## Tình huống 2 — D chuyển nhà, giữ ID 12

1. Nhấn **Ctrl+C ở terminal D** để dừng D tại port 5004.
2. Đợi các node sống phát hiện địa chỉ cũ không phản hồi (khoảng vài giây).
3. Trong terminal D chạy lại:

```bash
python3 node.py --id 12 --port 6004 --bootstrap 127.0.0.1:5001
```

4. Chờ READY và vòng ổn định, rồi chạy:

```bash
python3 client.py find 12
python3 client.py send --to 12 --message "Tìm thấy nhà mới của D rồi"
python3 client.py --entry 127.0.0.1:6004 inbox
```

Kỳ vọng: bản ghi trả `127.0.0.1:6004`; vẫn có 4 node với các ID 1,4,8,12. Đổi port trên cùng máy **mô phỏng đổi địa chỉ kết nối**, không phải thử đổi IP thật.

Khi khởi động lại, node có `epoch` mới (đồng hồ monotonic nanosecond trên cùng máy). Thông báo `MOVE` cập nhật địa chỉ trong các tham chiếu định tuyến; bản ghi registry mới thay thế bản cũ theo epoch. Đây là phần mở rộng phục vụ yêu cầu chuyển địa chỉ; bản thân Chord chuẩn không tự cung cấp cơ chế giữ nguyên danh tính qua mọi thay đổi IP. Demo chạy cùng máy nên dùng đồng hồ monotonic để phiên khởi động sau có epoch lớn hơn mà không cần lưu DB.

Nếu bị báo ID đang được dùng, kiểm tra node D cũ đã dừng hẳn. Không chạy đồng thời hai node có ID 12.

## Tình huống 3 — C ngắt kết nối

Nhấn **Ctrl+C ở terminal C**. Muốn mô phỏng crash đột ngột, có thể dùng `kill -9 PID` của đúng tiến trình C; kiểm thử tự động dùng cách này. Không cần C gửi thông báo rời vòng.

Sau khi các node phát hiện lỗi, vòng còn:

```text
A(1) → B(4) → D(12) → A(1)
```

Kiểm tra:

```bash
python3 client.py status
python3 client.py --entry 127.0.0.1:5002 status
python3 client.py send --to 12 --message "C đã tắt nhưng A vẫn gửi được đến D"
python3 client.py send --to 8 --message "C còn online không?"
```

Lệnh gửi đến D thành công; lệnh gửi đến C báo không liên lạc được/chưa được xác nhận. Nếu chọn entry là chính node C đã tắt thì phải đổi sang entry đang sống; client không thể hỏi một node đã ngừng hoạt động.

Các node duy trì tối đa 3 successor, thử các đường định tuyến còn sống khi gặp lỗi, định kỳ sửa predecessor/finger. Registry được sao chép sang tối đa 2 successor của node giữ bản chính, để còn địa chỉ cuối cùng khi một node tắt. Đây là sao chép best-effort, không phải cam kết không mất dữ liệu khi nhiều node crash cùng lúc.

## Hiểu cách dữ liệu được lưu

- **Node ID:** gán thủ công từ 0–15 để dễ học; ổn định khi đổi port.
- **Registry key:** trong bài này bằng Node ID, ví dụ `12`.
- **Registry value:** `{id, host, port, epoch}` của node đó.
- **Owner:** `successor(key)` theo Chord, không phải một registry trung tâm.
- **Bản sao:** các successor của owner; bản cache cũ có thể được giữ khi topology đổi.
- **Khóa chưa có bản ghi:** vẫn lookup được owner, nhưng `find` không thể trả một địa chỉ được đăng ký nếu bản ghi chưa tồn tại.

Ví dụ node 8 tắt: lookup khóa 8 chuyển sang owner 12 sau khi phục hồi. Điều đó **không có nghĩa node 12 trở thành người nhận tin thay C**. Bản ghi 8 vẫn chứa địa chỉ cuối của C, và gửi đến C phải báo không hoạt động.

## Thuật toán trong mã nguồn

| Thành phần | Vị trí |
|---|---|
| Vòng modulo 16, khoảng bao vòng | `chord.py`: `between()` |
| TCP request/response JSON kết thúc bằng newline | `chord.py`: `rpc()` |
| Lookup lặp: kiểm tra successor, chuyển closest preceding finger | `chord.py`: `lookup()`; `node.py`: `route()` |
| Tham gia vòng qua bootstrap | `node.py`: `join()` |
| Stabilize, notify, fix fingers, kiểm tra predecessor | `node.py`: `maintenance()`, `notify()` |
| Đổi địa chỉ, cập nhật epoch | `node.py`: `move()` |
| Registry và sao chép | `node.py`: `publish()`, `STORE`, `GET` |
| Gửi tin TCP trực tiếp, chờ ACK | `client.py`: `send_message()`; node: `SEND`, `MESSAGE` |

Finger thứ i trỏ đến `successor((node_id + 2^(i−1)) mod 16)`. Lookup không dùng một bảng tất cả node toàn cục để chọn owner. Duy trì vòng dùng ổn định hóa định kỳ; địa chỉ thay đổi và sao chép registry là phần bổ sung cho lab.

## Kiểm thử tự động

Không cần tự mở 4 node trước:

```bash
cd lab2
.venv/bin/python -m unittest -v test_lab2.py test_web.py
```

Kiểm thử tự chọn port trống, chạy 4 tiến trình thật, xác nhận các finger, tra cứu mọi khóa từ mọi entry, gửi tin có ACK, đổi port D, crash C, kiểm tra vòng còn hoạt động và tin nhắn trùng ID không hiển thị hai lần. Các tiến trình, file log tạm được dọn sau kiểm thử. `test_web.py` kiểm tra API web với 4 tiến trình thật, bao gồm xác nhận hộp thư trống sau khi đổi port hoặc crash/restart, sau đó nhận được tin mới.

## Phạm vi và giới hạn

- Node/CLI chạy bằng Python standard library; dashboard web cần Flask trong `requirements.txt`. Inbox, registry, epoch và bảng định tuyến nằm ở RAM; không tạo hoặc sử dụng DB. Log nằm trong `logs/node-ID.log`; các file cùng ID được ghi nối khi chạy lại.
- Hộp thư hiển thị 10 tin gần nhất, mỗi tin tối đa 1.000 ký tự. Tin cũ mất khi node dừng; ACK được trả sau khi node thêm tin vào RAM.
- Nếu kết nối mất sau khi gửi nhưng trước khi nhận ACK, người gửi chưa biết chắc tin đã được nhận hay chưa; ứng dụng báo **chưa được xác nhận**, không tự tuyên bố tin bị mất.
- Timeout chỉ phát hiện nghi ngờ lỗi. Không bảo đảm xử lý network partition, node Byzantine hoặc mọi node crash cùng lúc. Khi vòng đang thay đổi có thể cần chờ rồi thử lại.
- Node ID ổn định gán tay, không băm IP/port; client `lookup` nhận khóa số. Không có tài khoản người dùng riêng `user:an` trong thiết kế đã chốt.
- Mỗi node dùng nhiều thread để nhận TCP và duy trì vòng; mỗi tiến trình vẫn có trạng thái riêng, không dùng shared memory để chia sẻ trạng thái giữa các node.

## Dừng và chạy lại

Nhấn Ctrl+C ở từng terminal node. Lần sau khởi động A trước, rồi B,C,D qua bootstrap. Nếu D dùng port 6004 thì nhớ dùng địa chỉ đó khi xem inbox hoặc điều khiển D.

## Minh chứng

- [Ảnh chụp thực nghiệm](evidence/demo.png)
- [Trace các thủ tục TCP RPC](evidence/rpc-trace.json)
