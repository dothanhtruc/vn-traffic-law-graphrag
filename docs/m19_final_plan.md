# M19 — Kế hoạch lần đo cuối (ghi 02/12/2026, trước khi có phần khoá và trước mọi kết quả)

> **Cập nhật 02/12/2026**: người dùng bỏ phần khoá (lượt 2 không chạy) nhưng yêu cầu chạy lượt 1 trên GPU
> **cho cả 8 cấu hình** để số đồng bộ ở hệ thống cuối — xem mục "Lượt 1 (bản chạy)". Đoạn dưới đây là
> trạng thái trước yêu cầu đó.
>
> Trước đó: **không thực hiện** (người dùng quyết định 02/12/2026: bỏ phần khoá, chấp nhận kết quả hiện có). Hệ
> quả: số liệu test chính thức vẫn là `m14-test` (hậu kiểm cũ). Hậu kiểm v2 đang bật mặc định nhưng
> **chưa đo trên test**; tác dụng chỉ có số trên dev (M18) và val/dev phát lại. Phần dưới giữ lại để biết
> lần đo cuối định làm gì; `configs/eval_m19_{test,khoa}.yaml` chưa chạy.

Cấu hình chốt: **G + hậu kiểm v2** (`configs/answer.yaml`, `verify_v2: true`). Prompt, truy hồi, mô
hình, τ không đổi so với M14. Mỗi lượt chạy **một lần**; không chỉnh gì theo kết quả.

## Lượt 1 — test 500 câu (`configs/eval_m19_test.yaml`, run `m19-test`)

- Sinh lại G trên 500 câu, truy hồi chép từ `m14-test` (không đổi). Judge trên `judge_200` như M13/M14.
- So với G của `m14-test` trên cùng câu (khác đúng ở hậu kiểm v2): chỉ số chính là **câu còn vi phạm
  số sau sửa, kết luận có số thiếu nguồn, câu `answered` mà không còn ý** (an toàn); phụ: judge đúng
  hoàn toàn, đủ con số, trích dẫn tới gold, từ chối nhầm. Báo hiệu kèm CI ghép cặp; không gọi là cải
  thiện độ chính xác nếu judge không khác biệt có ý nghĩa (McNemar, α 0,05).
- Dùng **cache LLM của M14** (`data/cache/llm.sqlite` của run `m14-test`): lượt gọi chính trùng request
  với M14 ⇒ lấy đúng phản hồi M14; chỉ lượt sửa số có danh sách vi phạm khác mới gọi LLM thật. Như vậy
  khác biệt giữa hai run chỉ đến từ hậu kiểm v2 (không lẫn nhiễu sinh lại). Báo số lượt gọi mới.

## Lượt 2 — phần khoá do người viết (`configs/eval_m19_khoa.yaml`, run `m19-khoa`)

- Chỉ chạy sau `scripts.human_questions import --unlock` theo yêu cầu người dùng; Claude không đọc nội
  dung câu trước đó. Câu lỗi validator bị bỏ (báo số), không sửa câu nào.
- Cấu hình: G, A3 (model gốc), B3 (không đồ thị, model gốc), B0. Truy hồi trên máy thuê.
- Chỉ số chính: **judge đúng hoàn toàn của G so với B3 và A3** (McNemar, Holm trong chỉ số); phụ: đủ
  con số, trích dẫn tới gold, Recall@5, từ chối nhầm. Báo theo loại câu; mẫu nhỏ ⇒ báo cả CI, không kết
  luận khi không có ý nghĩa.
- Hạn chế ghi sẵn: một người viết, là người làm đồ án; câu chế tài/đa bước/so sánh nằm trên điều khoản
  gold của test; gợi ý đa bước lấy từ cạnh đồ thị (thiên vị G); judge κ ≈ 0,4 với người.

Nếu kết quả lượt 2 trái với lượt 1, báo cả hai, không chọn lượt thuận lợi.

## Lượt 1 (bản chạy) — cả ma trận M14, ghi 02/12/2026 trước khi chạy

`configs/eval_m19_test.yaml` (run `m19-test`) = ma trận của `m14-test` (G, B3, B0 × 500; B1, A2, A3 ×
`ablation_200|judge_200`; B2, A1 × `ablation_200`; judge B0, B1, B3, G, A2, A3 × `judge_200`). Truy hồi
chép từ `m14-test`. Cache LLM của M14. Diễn tập bằng `--cache-only` (đã xoá): mọi lượt gọi chính trúng
cache; 89 câu cần lượt sửa số mới (G 16, B3 22, A3 13, B1 12, A2 10, A1 9, B2 7, B0 0); câu trả lời khác
M14: G 89, B3 83, B1 54, A3 52, A2 50, A1 27, B2 22, B0 0; judge mới tối đa 178 lượt.

Báo cáo: `summary` của `m19-test` là số chính; so trước/sau với `m14-test` theo từng cấu hình. Chấm tay
100 câu và kiểm định judge M13 **không** cập nhật (chấm trên câu trả lời `m14-test`). Chạy một lần.

## Kết quả lượt 1 (02/12/2026, máy thuê còn bật từ phiên 14, vLLM 0.33.0) — số test chính thức mới

Hợp lệ: mọi cấu hình `n_done = n_total`, 0 `error`/`format_error`, 0 lượt sửa số lỗi; 76 lượt sửa số gọi
LLM thật; câu trả lời giữ nguyên thì điểm judge giữ nguyên (kiểm G, B3, A3, B0). Summary đầy đủ:
`docs/m19_test_summary.md`.

Trước/sau hậu kiểm v2, cùng câu, McNemar chính xác (b = v2 đúng/cũ sai, c = ngược lại):

| G | m14-test | m19-test | b / c | p |
| --- | --- | --- | --- | --- |
| Judge đúng hoàn toàn (201) | 46,8 | 46,3 | 4 / 5 | 1,0 |
| Đủ con số (189) | 58,7 | 58,2 | 3 / 4 | 1,0 |
| Có trích dẫn tới gold (446) | 74,9 | 77,8 | 13 / 0 | < 0,001 |
| Từ chối đúng (481) | 95,8 | 92,3 | 0 / 17 | < 0,001 |
| Câu có gold bị từ chối | 18 | 35 | | |
| `answered` mà không còn ý | 26 | 0 | | |
| Kết luận hiện số của nguồn không được trích | 9 | 0 | | |
| Ký hiệu `⟦⟧` lọt ra | 5 | 0 | | |

B3, A3 cùng chiều (judge 2/4 và 2/4; trích gold 8/0; từ chối đúng 0/10 và 0/9).

- **Độ đúng (judge, con số) không đổi**; trích dẫn tới gold tăng có ý nghĩa; lỗi an toàn về con số về 0.
- **Từ chối đúng giảm có ý nghĩa** — phần lớn là đổi nhãn: 26 câu trước đây `answered` nhưng rỗng (judge
  đã chấm 0) nay ghi `insufficient` kèm lý do. Chỉ số cũ tính câu rỗng là "không từ chối" nên lạc quan.
  Câu trả lời của những câu này không mất nội dung nào; người dùng thấy thông báo thay vì trang trống.
- Kết luận so sánh giữa cấu hình (G vs B3, A3, B0…) giữ nguyên như M14 (xem summary).
- Chấm tay 100 câu và kiểm định judge M13 vẫn đo trên câu trả lời `m14-test`.
