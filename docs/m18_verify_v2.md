# M18 — Hậu kiểm v2 và nguồn đồ thị theo hạng seed (dev + val, chưa chạy GPU)

Hai cờ, **tắt mặc định** (kết quả và `prompt_hash` M12–M14 không đổi): `verify_v2`,
`context.extra_by_seed_rank`. Số dưới đây tính từ phản hồi LLM đã ghi (`scripts.verify_replay`);
phát lại với cấu hình cũ trùng 1.208/1.208 câu.

## Nguyên nhân tìm thấy

- Nhãn trích dẫn sai dạng (`S2/K23/a`, 23 là số Điều) làm bỏ cả ý dù nguồn có thật.
- Kết luận nêu con số của nguồn không ý nào còn trích vẫn hiển thị (chỉ gắn cờ).
- "Nhóm 1" bị coi là con số; lượt sửa thay bằng mã, biến "Nhóm 2" thành "Nhóm 1" mà vẫn qua kiểm tra.
- Ký hiệu `⟦…⟧` lọt ra câu trả lời; năm trong tên luật bị coi là vi phạm.
- Nguồn đồ thị bổ sung loại mọi chunk mà BM25/vector cũng tìm ra.

## Hậu kiểm v2 (phát lại; gold = câu có gold)

| Tập, cấu hình | Trích tới gold | `answered` mà 0 ý | Ý được giữ / gốc | Câu còn vi phạm số sau sửa |
| --- | --- | --- | --- | --- |
| dev G (67) | 58 → 59 | 1 → 0 | 258 → 268 / 271 | 2 → 1 |
| dev A3 (67) | 52 → 55 | 7 → 0 | 242 → 256 / 267 | 3 → 3 |
| val G (489) | 393 → 410 | 20 → 0 | 1.493 → 1.586 / 1.617 | 27 → 18 |
| val B3 (489) | 397 → 413 | 19 → 0 | 1.523 → 1.613 / 1.646 | 30 → 21 |

Một phần câu 0 ý trở thành từ chối (dev A3 2 → 6; val G 18 → 24).

## Nguồn bổ sung theo hạng seed (gold nằm trong ngữ cảnh, dev 67 câu có gold, chưa đo câu trả lời)

| Chính sách | Đa bước đủ mọi gold (32) | Mọi loại đủ gold (67) | Token nguồn/câu (ước) |
| --- | --- | --- | --- |
| M14 | 18 | 50 | 2.729 |
| M13c `ctx_all` | 20 | 52 | 3.035 |
| hạng seed, tối đa 2 | 26 | 58 | 3.041 |
| hạng seed, tối đa 3 (chọn) | 27 | 59 | 3.143 |
| hạng seed, tối đa 5 | 27 | 59 | 3.260 |

Val: 454/489 ở mọi chính sách (không mất gold).

## Hạn chế

- Chưa có điểm judge hay người chấm; phát lại dùng lượt sửa đã ghi nên chỉ gần đúng khi danh sách vi phạm khác.
- Quy tắc rút ra khi đọc dev và val ⇒ lạc quan trên hai tập này. Ngưỡng hỗ trợ từ vựng 0,7 chọn trên val.
- Câu đa bước của dev được lập từ chính cạnh DAN_CHIEU/BI_XU_PHAT ⇒ thiên vị chính sách theo cạnh đồ thị.
- `ok_cap_nguon` nới điều kiện giữ ý: đo trên val, 9% cặp (ý, nguồn khác cùng câu) cũng vượt ngưỡng.
