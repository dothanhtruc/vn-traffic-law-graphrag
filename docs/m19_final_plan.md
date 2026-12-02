# M19 — Kế hoạch lần đo cuối (ghi 02/12/2026, trước khi có phần khoá và trước mọi kết quả)

> **Không thực hiện** (người dùng quyết định 02/12/2026: bỏ phần khoá, chấp nhận kết quả hiện có). Hệ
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
