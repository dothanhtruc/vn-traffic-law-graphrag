# M15 — Demo Gradio

Phiên GPU 12 (30/11/2026, aidev gói Pro RTX 3090, cổng 20161) — **hậu kiểm cũ**; demo hiện chạy hậu kiểm v2, xem mục 7. Số đo từ `data/demo/runs.jsonl`, câu trả lời từ
`data/demo/answer_cache.jsonl` (không commit; bản ghi bench ở commit `5ddb44a`), thời gian dựng từ log `demo_up.sh`.

## 1. Kịch bản buổi bảo vệ

Trước buổi: bật máy **RTX 3090 · Pro** (public key SSH đã dán trên aidev trước khi tạo máy), ở Git Bash:

```bash
scripts/gpu/gpu.sh key config <host> <cổng> root && scripts/gpu/gpu.sh key check
scripts/gpu/demo_up.sh             # máy trắng → Gradio
scripts/gpu/tunnel.sh --demo       # cửa sổ riêng, để mở → http://127.0.0.1:7860
# xong:
scripts/gpu/gpu.sh pull data/demo && scripts/gpu/gpu.sh stop     # rồi TẮT MÁY trên aidev
```

| Bước của `demo_up.sh` (máy trắng) | Xong lúc |
|---|---|
| Môi trường dự án (103 wheel, aria2c, sha256) | 100 s |
| venv vLLM 0.33.0 | 189 s |
| Trọng số (LLM 9,31 GiB, embedder + reranker 2 × 2,13 GiB) | 375 s |
| Đẩy dữ liệu (~44 MB, đúng các file app đọc ngoài git) | 382 s |
| vLLM sẵn sàng | 664 s |
| Tiến trình demo nạp dữ liệu + model | + ~22 s |

Nên bật máy trước ít nhất 30 phút. Chạy lại `demo_up.sh` trên máy đã dựng: 198 s tới khi UI mở.

## 2. Khi có sự cố

| Sự cố | Cách xử lý |
|---|---|
| Không thuê được máy / mất mạng | `uv run --group demo python app/app.py --replay` ở local (không GPU, không LLM; cần `data/demo/answer_cache.jsonl`, `data/graph`, `data/index`). Chỉ có 10 câu mẫu, dán nhãn "Phát lại từ bản ghi ngày …"; câu khác bị từ chối |
| Tunnel rớt | `tunnel.sh` tự nối lại sau 5 s (chưa diễn tập rớt thật ở phiên này) |
| vLLM chết | UI báo "Mô hình ngôn ngữ không phản hồi" (đã thử, 1,8 s); `gpu.sh serve qwen3-14b-awq-shared`, không cần khởi động lại UI |
| UI chết | `gpu.sh run demo -- env HF_HUB_OFFLINE=1 uv run --no-sync python app/app.py` (~15 s) |

Bản phát lại chỉ dùng được khi dữ liệu, model, prompt, cấu hình truy hồi **trùng** lúc ghi; đổi một thứ ⇒ phải
`demo_up.sh --bench` lại.

## 3. Số đo

- VRAM (`nvidia-smi`, gồm vLLM): đỉnh khi bench **19.363 / 24.576 MiB**; đọc tại thời điểm cuối phiên dùng thử
  20.513 MiB (không lấy mẫu liên tục nên chưa chắc là đỉnh). Đều ≤ 22 GB.
- Độ trễ một câu G (10 câu mẫu, tuần tự):

| Lần | câu đầu | p50 | p95 | max |
|---|---|---|---|---|
| 1 (lạnh) | 18,47 s | 7,93 s | 18,47 s | 18,47 s |
| 2 (vLLM còn prefix cache) | 14,46 s | 6,55 s | 16,24 s | 16,24 s |
| từ cache demo | 0,01 s | 0,01 s | 0,02 s | 0,02 s |

- Hai lần chạy cho 10/10 câu trả lời giống hệt. Nạp model khi khởi động 14,6–21,8 s.
- Đối chiếu truy hồi của demo với M14: 60 câu val, 59 trùng top-5 đúng thứ tự, điểm rerank lệch 0, loại câu trùng
  60/60; một câu khác một chunk, chưa tìm nguyên nhân.

## 4. Kết quả 10 câu mẫu (người dùng duyệt câu trước khi chạy; không thay câu nào sau khi xem)

Claude đối chiếu với nguyên văn trong đồ thị; **người dùng chưa xác nhận từng câu**.

| Câu | Ngày | Đánh giá | Ghi chú |
|---|---|---|---|
| muc_phat | 30/11/2026 | **sai** | trả 600–800 nghìn, trừ 2 điểm (chở từ 3 người); đúng: 400–600 nghìn, NĐ 168 Đ7 K2 g |
| tru_diem | 30/11/2026 | **sai** | trả 2 điểm (lấy từ Đ13); đúng: 4 điểm, Đ6 K16 b |
| tre_em_truoc | 01/03/2026 | **thiếu** | không nêu mức 800 nghìn–1 triệu (Đ6 K3 m, đứng hạng 1); verify bỏ 6 câu |
| tre_em_sau | 01/09/2026 | **sai** | trả mức của lỗi ngồi cùng hàng ghế; đúng: cảnh cáo, Đ6 K1a (đứng hạng 1) |
| ngay_trong_cau | 10/02/2025 | **sai một phần** | đúng Sở GTVT; kết luận coi trung tâm sát hạch là cơ quan tổ chức |
| dinh_nghia | 30/11/2026 | **thiếu, sai một phần** | không lấy được Luật 36 Đ34 K3 (hạng 6) |
| da_buoc | 30/11/2026 | đúng phần chính | |
| so_sanh | 30/11/2026 | **từ chối nhầm** | dữ liệu có: Đ6 K9 b và Đ7 K7 c (hạng 16 và 24) |
| loi_thoi | 30/11/2026 | chung chung | không bật cảnh báo lỗi thời (các Khoản được trích không lỗi thời) |
| ngoai_pham_vi | 30/11/2026 | đúng (từ chối) | |

Mẫu nhỏ, chỉ để minh hoạ; con số đo chính thức là `results/m14-test` (judge đúng hoàn toàn của G 46,8%, n = 201,
hồ sơ 16k; hồ sơ shared của demo chưa đo riêng). Theo yêu cầu người dùng (30/11/2026) giao diện không hiện con số này.

**Phân rã trên dev** (`results/m14-dev`, 67 câu có gold): 30 câu đúng hoàn toàn; 50 câu đã đủ gold trong ngữ cảnh nhưng
chỉ 25 đúng hoàn toàn; 17 câu còn lại gold nằm trong pool mà chưa vào đủ ngữ cảnh (5 đúng), không câu nào gold ngoài
pool. Trên dev nút thắt chính là bước sinh; câu nói đời thường còn vướng rerank (4/10 câu mẫu), dev/test không đo được.

## 5. Chín vấn đề của kế hoạch

1. Ngày trong câu hỏi mất khi ô ngày trống — sửa (`answer_cached` truyền `None`; khoá `auto@<hôm nay>`).
2. `today` cố định — đặt lại cả `AnswerContext` và `Analyzer` trong lock, theo giờ Việt Nam.
3. Khoá cache — `cache_fingerprint`: LLM, prompt, dữ liệu, truy hồi, embedding, reranker. Tham số chung trong
   `configs/llm.yaml` (temperature, seed) **không** nằm trong khoá.
4. `RetrievalResult` — truy hồi một lần, lưu cùng cache.
5. Đa luồng — lock + một worker.
6. τ hiệu chỉnh trên reranker gốc — không đổi; với reranker fine-tune: 24/489 câu val dưới τ (gốc 17), 16/75 câu dev
   trong phạm vi dưới τ, 40/40 câu dev ngoài phạm vi dưới τ.
7. VRAM — đã đo (mục 3).
8. Mốc dữ liệu và Khoản lỗi thời — cảnh báo từ `amendment_todo.csv` (89 mục, gồm cả `nhan_khong_khop` và
   `thay_the_mot_phan`).
9. LLM vẫn sai — cảnh báo bằng chữ; bỏ con số theo yêu cầu người dùng.

Phát hiện thêm: analyzer M11 ghi nguyên văn câu hỏi ra đĩa ⇒ demo giữ ở bộ nhớ; kết luận không còn ý có nguồn ⇒ ẩn.

## 6. Giới hạn

- Chất lượng trả lời như mục 4; trích dẫn hợp lệ **không** có nghĩa nội dung đúng (chọn nhầm Khoản cùng chủ đề).
- Lượt sửa số có thể vượt 8.192 token: 9/604 prompt (val + dev) dài hơn 5.000 token; khi đó phần chưa kiểm bị bỏ kèm
  cảnh báo.
- Cảnh báo lỗi thời chưa được bật bởi câu hỏi trực tiếp nào trong phiên (đã kiểm bằng test và 604 câu trả lời đã lưu,
  53 cảnh báo). Ba chỉ dẫn `mau_khong_ro` không nêu unit nên không cảnh báo được.
- CI không cài gradio ⇒ `tests/demo/test_app.py` bị skip trên CI, chỉ chạy ở local.
- Người dùng đã dùng thử 30/11/2026, không bấm đánh giá nào (dòng duy nhất trong `feedback.jsonl` là kiểm thử của Claude).

## 7. Hậu kiểm v2 (gộp `main` 02/12/2026)

Từ 02/12/2026 `configs/answer.yaml` bật `verify_v2` (M18–M19, `docs/m18_verify_v2.md`), demo dùng
chung cấu hình nên **demo hiện chạy hậu kiểm v2**. Mọi kết quả ở mục 3–4 (phiên GPU 12, 30/11/2026) đo với
hậu kiểm **cũ** và giữ nguyên; kết quả đo lại với v2 ở mục 8.

- **Bản phát lại cũ không dùng được nữa.** `prompt_hash` đổi (hồ sơ shared `7080bfd6…` → `72f863a5…`)
  ⇒ `cache_fingerprint` đổi ⇒ `--replay` từ chối cả 10 câu mẫu ("Bản ghi của câu này được tạo với dữ liệu
  hoặc mô hình khác cấu hình hiện hành"). Đã kiểm ở local trên `data/demo/answer_cache.jsonl` (file không
  bị sửa). Đây là hành vi đúng: không phát lại câu trả lời của hệ thống cũ như của hệ thống hiện hành.
  Bản cũ giữ ở `data/demo/hau_kiem_cu_30-11/` (không commit); bản mới ghi ở phiên GPU 13 (mục 8).
- **Trích dẫn `ok_cap_nguon`** (nhãn điểm mô hình ghi sai, ý bám nguồn ⇒ trích cả khoản/đoạn): hiện nhãn
  cấp khoản kèm "cả khoản (nhãn điểm mô hình ghi không khớp)", nguyên văn là cả khoản; không gắn "nối qua
  đồ thị" (chỉ `ok_bang_so`).
- **Mọi ý bị loại**: pipeline đổi `answered` → `insufficient` với kết luận cố định `NO_POINT_TEXT`. Giao
  diện coi đây là "không còn ý nào có nguồn kiểm được" (cùng thông điệp với trường hợp cũ), **không**
  hiện như "hệ thống từ chối … không đủ nguồn" hay "ngoài phạm vi", không hiện kết luận cố định. Từ chối
  do mô hình chọn vẫn hiện như cũ.
- Mã nguồn thô (`S1/1`) và ký hiệu `⟦⟧` do hậu kiểm bỏ; lớp hiển thị không thêm lại.
- `prompt_hash` G hồ sơ default nay bằng G của `results/m19-test` (test trong `tests/demo` kiểm cả hai giá
  trị bật/tắt v2).

## 8. Đo lại với hậu kiểm v2 (phiên GPU 13, 02/12/2026)

aidev gói Pro RTX 3090, cổng 20131, máy trắng; `scripts/gpu/demo_up.sh --bench` ở commit `d07838a`, chạy đúng
một lần, không đổi câu mẫu. Nguồn: `data/demo/runs.jsonl`, `data/demo/answer_cache.jsonl` (bản phát lại mới,
không commit; sha256 khớp giữa máy thuê và local), log `logs/demo_up_bench_v2.log`. Phiên 20:57–21:14 (~17 phút
≈ 4.800 VND).

| Bước `demo_up.sh` (máy trắng) | Xong lúc |
|---|---|
| Môi trường dự án | 101 s |
| venv vLLM | 204 s |
| Trọng số | 389 s |
| Đẩy dữ liệu | 394 s |
| vLLM sẵn sàng → bắt đầu bench | 671 s |
| Hết bench | 929 s |

- VRAM đỉnh khi bench (`nvidia-smi`): **19.363 / 24.576 MiB** (trùng số phiên 12). Nạp model 21,3 s.
- Độ trễ G (10 câu): lần 1 p50 **7,85 s**, p95 17,06 s; lần 2 p50 6,29 s, p95 15,57 s; từ cache 0,01 s.
  Cả 10 câu không lỗi, 0 `ERROR` trong log demo.
- Phản hồi đầu của LLM trùng nguyên văn phiên 12 ở **9/10 câu** (cache LLM tắt; câu khác là `dinh_nghia` —
  vLLM không tất định tuyệt đối giữa hai lần chạy). Khác biệt còn lại là do hậu kiểm.

**Kết quả 10 câu mẫu** (Claude đối chiếu nguyên văn trong đồ thị; người dùng chưa xác nhận từng câu):

| Câu | Ngày | So với phiên 12 | Đánh giá |
|---|---|---|---|
| muc_phat | trống | thêm 1 ý nêu "từ 03 người trở lên" | **sai** (vẫn 600–800 nghìn, trừ 2 điểm; đúng: 400–600 nghìn, Đ7 K2 g) |
| tru_diem | trống | không đổi | **sai** (2 điểm; đúng 4 điểm, Đ6 K16 b) |
| tre_em_truoc | 01/03/2026 | trước thiếu mức phạt; nay có mức phạt **nhưng sai** | **sai** — xem dưới |
| tre_em_sau | 01/09/2026 | thêm ý "trừ 02 điểm" trích điểm a khoản 3 (quá tốc độ) | **sai** (đúng: cảnh cáo, Đ6 K1a) |
| ngay_trong_cau | 10/02/2025 | không đổi | **sai một phần** |
| dinh_nghia | trống | gần như không đổi (thêm trích dẫn khoản 1) | **thiếu, sai một phần** (không có Luật 36 Đ34 K3) |
| da_buoc | trống | không đổi | đúng phần chính |
| so_sanh | trống | không đổi | **từ chối nhầm** |
| loi_thoi | trống | không đổi | chung chung |
| ngoai_pham_vi | trống | không đổi | đúng (từ chối) |

Vẫn **2/10 câu đúng phần chính**. Câu `tre_em_truoc` **tệ hơn** phiên 12: phản hồi đầu của LLM giống hệt, hậu
kiểm cũ bỏ 6 câu (chỉ còn một ý không có mức phạt), hậu kiểm v2 giữ lại các câu đó. Câu trả lời nay gắn mức
"từ 3.000.000 đồng đến 4.000.000 đồng (đối với cá nhân) … 6.000.000 đồng đến 8.000.000 đồng (đối với tổ chức)"
— mức của **Đ26 K4** (doanh nghiệp kinh doanh vận tải, nguồn S4) — cho hành vi của **Đ6 K3 m** (người lái xe;
đúng là 800.000–1.000.000 đồng), kèm "tước quyền sử dụng phù hiệu", và câu văn lặp chữ "đến từ". Các con số
đều có trong bảng con số (nên qua kiểm số); hậu kiểm chỉ gắn cờ `so_khong_thuoc_nguon_trich` (số của S4 ở ý
trích S1/m), **không** bỏ ý — đúng thiết kế M12/M18. Đây là quan sát cho module hậu kiểm, **không sửa ở M15**.
Giao diện vẫn hiện cảnh báo "con số lấy từ một nguồn khác với nguồn được trích".

Phiên này không có trích dẫn `ok_cap_nguon` và không có câu "mọi ý bị loại" trong 10 câu mẫu; hai trường hợp đó
chỉ được kiểm bằng test (`tests/demo/test_verify_v2_view.py`).
