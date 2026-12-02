# M18 — Hậu kiểm v2 và nguồn đồ thị theo hạng seed (dev + val)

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

- Chưa có người chấm; phần phát lại dùng lượt sửa đã ghi nên chỉ gần đúng khi danh sách vi phạm khác.
- Quy tắc rút ra khi đọc dev và val ⇒ lạc quan trên hai tập này. Ngưỡng hỗ trợ từ vựng 0,7 chọn trên val.
- Câu đa bước của dev được lập từ chính cạnh DAN_CHIEU/BI_XU_PHAT ⇒ thiên vị chính sách theo cạnh đồ thị.
- `ok_cap_nguon` nới điều kiện giữ ý: đo trên val, 9% cặp (ý, nguồn khác cùng câu) cũng vượt ngưỡng.

## Kế hoạch đo trên dev (ghi ngày 30/11/2026, trước khi có kết quả GPU)

Ba lượt chạy cùng máy, cùng phiên, cache LLM rỗng, dùng chung `retrieve_G.jsonl` của `m14-dev`
(75 câu dev + 40 câu ngoài phạm vi), judge `mistral-small-3.2`: `m18-dev-ctrl` (đúng G của M14),
`m18-dev-verify2`, `m18-dev-m18` (verify2 + nguồn theo hạng seed). Chỉ một lần mỗi lượt, không chỉnh
rồi chạy lại. So từng câu với ctrl.

- **Điều kiện hợp lệ**: không bản ghi `error`, không `repair_status = error`, cùng số câu; báo số câu
  ctrl khác `m14-dev` (nhiễu máy).
- **Giữ verify2** nếu, so với ctrl: câu còn vi phạm số không tăng, không còn kết luận có số thiếu
  nguồn, và số câu điểm judge giảm không quá số câu tăng + 2.
- **Giữ thêm nguồn theo hạng seed** nếu, so với verify2: trên 32 câu đa bước, số câu điểm judge tăng
  trừ số câu giảm ≥ 3; trên 43 câu còn lại, số giảm trừ số tăng ≤ 2; từ chối đúng câu ngoài phạm vi
  giảm không quá 1.
- Không đạt thì ghi nhận là không đạt. Không chạy test ở phiên này.

Judge chỉ khớp người ở mức vừa phải và dev nhỏ ⇒ đây là tiêu chí chọn cấu hình, không phải kết luận
có ý nghĩa thống kê. Câu bị bỏ hết ý trở thành từ chối nên có thể được tính là đúng ở câu ngoài phạm
vi hoặc gold rỗng; số này báo riêng.

Soát cuối trước khi chạy đã sửa thêm: "khoản 2 triệu đồng", "mẫu 5 kg", "1/3 năm" lọt qua bộ dò số
của M12, "nhóm 3 triệu" lọt qua v2; hai đầu của một khoảng bị thay số riêng lẻ; A2 mất cờ hết hiệu lực
khi nhãn được sửa; ý quá ngắn được trích cả nguồn.

## Kết quả đo trên dev (01/12/2026, phiên GPU 13, aidev cổng 20071, vLLM 0.33.0)

345/345 câu `ok`, 0 lượt sửa số lỗi, 345/345 bản chấm `ok`. Đối chứng sinh lại trên máy mới khác
`m14-dev` ở 4/115 câu trả lời, 3 điểm judge (1 tăng, 2 giảm). 75 câu dev:

| | ctrl (G của M14) | verify2 | verify2 + hạng seed |
| --- | --- | --- | --- |
| Judge 2 / 1 / 0 | 37 / 30 / 8 | 37 / 30 / 8 | 34 / 33 / 8 |
| Đa bước (32): judge 2 | 10 | 10 | 9 |
| Đa bước đủ gold trong ngữ cảnh | 18 | 18 | 27 |
| Trích tới gold (67) | 59 | 60 | 59 |
| Trích đủ gold, tổng trên 67 câu | 48,2 | 49,8 | 51,2 |
| Đủ con số (29) | 23 | 23 | 23 |
| Câu còn vi phạm số sau sửa | 2 | 1 | 1 |
| Câu có kết luận nêu số thiếu nguồn | 3 | 0 | 0 |
| `answered` mà 0 ý / lộ `⟦⟧` | 1 / 1 | 0 / 0 | 0 / 0 |
| Từ chối câu ngoài phạm vi (40) | 40 | 40 | 40 |

- **verify2: ĐẠT** cả ba tiêu chí (so với ctrl: 0 câu tăng, 0 câu giảm điểm judge). Lợi ích là độ an
  toàn và trích dẫn; **không** tăng độ đúng theo judge. Chưa bật mặc định (chờ người dùng).
- **Nguồn theo hạng seed: KHÔNG ĐẠT.** Đa bước 3 tăng, 4 giảm (cần tăng − giảm ≥ 3); câu khác 0 tăng,
  2 giảm. Gold trong ngữ cảnh tăng 9 câu nhưng judge không tăng, như M13c. Giữ cờ tắt, không chỉnh
  rồi chạy lại.
- Đọc 9 câu đổi điểm (mô tả, không dùng để đổi kết luận): một số câu giảm vì thêm ý ngoài câu hỏi;
  ít nhất một câu (`tD-da_buoc-026`) judge báo thiếu nội dung vốn có trong câu trả lời.
- Còn thấy mã nguồn thô ("S1/1", "theo S1/a") nằm trong văn bản câu trả lời; chưa sửa.
- Không chạy test. Nguyên nhân câu rỗng trên test chưa xác nhận vì dev không có câu rỗng ở G.
