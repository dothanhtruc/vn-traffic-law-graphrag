# M19 — Trả lời gọn, bỏ nguồn bổ sung, câu hỏi người viết (kế hoạch ghi trước khi đo)

Ghi ngày 01/12/2026, **chưa chạy GPU**. Test không dùng để chỉnh.

## Giả thuyết

Trên 67 câu dev có gold (bản verify2): 37 câu judge chưa cho đúng hoàn toàn, 25 câu trong đó đã đủ
gold; 31/37 câu bị ghi có nội dung sai hoặc thừa. Câu 1–2 ý đúng 18/24, 5 ý trở lên đúng 12/38. Đây là
tương quan: câu đa bước vừa dài vừa khó, judge gộp "thừa nhưng đúng luật" vào "sai".

## Biến thể (mỗi biến thể đổi đúng một thứ so với `base`)

| Run | Cấu hình | Khác |
| --- | --- | --- |
| `m19-dev-base` | `answer_verify2.yaml` | G của M14 + hậu kiểm v2 (gồm bỏ mã nguồn thô, bản 01/12) |
| `m19-dev-concise` | `answer_concise.yaml` | prompt `answer_concise` (chỉ khác quy tắc 2) |
| `m19-dev-noextra` | `answer_noextra.yaml` | `max_graph_extra: 0` |

Dry-run: 115 câu/lượt, khoảng 0,05 giờ GPU mỗi lượt sinh. Ý tưởng `noextra` một phần đến từ kết quả
test M14 ("đủ con số" của G thấp hơn B3, không có ý nghĩa thống kê) và dev M18.

## Tiêu chí quyết định

Ba lượt cùng máy, cùng phiên, cache LLM rỗng, mỗi lượt một lần. Tập đo: 75 câu dev, 40 câu ngoài phạm
vi, và phần dev người viết nếu đã có (báo riêng và gộp). So từng câu với `base`.

- **Hợp lệ**: không `error`, không lượt sửa số lỗi, judge chấm đủ.
- **Giữ concise** nếu cả năm điều đúng: (1) số câu judge tăng trừ giảm ≥ 5; (2) tổng citation recall
  giảm không quá 2,0; (3) số câu đủ con số giảm không quá 1; (4) từ chối đúng câu ngoài phạm vi giảm
  không quá 1; (5) câu có gold bị từ chối nhầm tăng không quá 1. Điều 2, 3, 5 chặn việc "ngắn" mà mất
  nội dung, vì judge có thể thiên vị câu ngắn.
- **Giữ noextra** nếu: tăng trừ giảm ≥ 2; đủ con số giảm không quá 0; citation recall giảm không quá
  1,0; từ chối đúng giảm không quá 1.
- Cả hai đạt thì chạy thêm một lượt gộp và so với biến thể tốt hơn (tăng trừ giảm ≥ 0). Không biến thể
  nào đạt thì giữ `base`. Không chỉnh prompt rồi chạy lại trên cùng tập.

Mức nhiễu đã biết: sinh lại cùng cấu hình trên máy khác đổi 3 điểm judge trong 115 câu. Dev nhỏ và judge
khớp người ở mức vừa phải, nên tiêu chí chọn cấu hình chứ không chứng minh ý nghĩa thống kê.

## Câu hỏi người viết

`scripts.human_questions export` sinh hai phiếu HTML chạy không mạng (`data/qa/human/`), chỉ gợi ý điều
khoản; câu hỏi, đáp án, gold do người viết, không dùng AI.

| | dev | khoá |
| --- | --- | --- |
| Gợi ý / cần | 39 / 30 | 77 / 60 |
| Mục đích | chọn cấu hình | đo **một lần** ở lượt test cuối |
| Điều khoản đã train (M14) | 0 | 0 |
| Chạm gold test | 0 | 215/347 ô |
| Chạm gold dev | 116/195 ô | 0 |
| Chung giữa hai phần | 0 | 0 |

Đếm bằng script kiểm độc lập, trên mọi ô gold người viết có thể chọn (gồm chế tài nối ngoài đoạn).

- Vì sao phải sạch train: positive của fine-tune phủ 2.545 điều khoản; hỏi vào đó thì G được lợi so với
  A3, B2, B3. Chỉ 778/3.127 đoạn hiện hành là sạch, phần lớn vì chính là gold test/dev.
- Phần khoá: file người viết do người viết giữ, không commit, không đưa cho Claude; `check` in số câu,
  mã lỗi và sha256 mà không in nội dung. Nên ghi lại sha256 trước lượt đo cuối.
- `import` bỏ câu lỗi validator, không sửa câu nào; phần khoá đòi `--unlock`.

Hạn chế:

- Hầu hết câu chế tài và **toàn bộ** câu đa bước, so sánh của phần khoá nằm trên điều khoản gold của
  test: câu hỏi mới nhưng không độc lập với test về điều khoản.
- So sánh thiếu điều khoản sạch: dev 0/5, khoá 4/12 gợi ý. Phần dev chỉ có 2 gợi ý theo thời điểm.
- Gợi ý đa bước lấy từ cạnh DAN_CHIEU/BI_XU_PHAT nên thiên vị hệ thống dùng đồ thị.
- Một người viết, là người làm hệ thống; người viết thấy sẵn điều khoản nên câu hỏi gần văn bản hơn câu
  hỏi thật.

## Lần nộp phần dev thứ nhất (01/12/2026) — không dùng để chọn cấu hình

32 câu (34 dòng), sha256 `9220f051…`, giữ nguyên ở máy người viết, không nhập. Lý do: câu hỏi bám văn
bản quá sát nên không phân biệt được cấu hình.

| | Lần 1 | dev cũ | test |
| --- | --- | --- | --- |
| Âm tiết chép liền từ gold (trung vị) | 14,5 | 6 | 5 |
| Câu chép liền từ 10 âm tiết | 76% | 16% | 10% |
| Độ dài câu hỏi (trung vị, chữ) | 46 | 28 | 28 |
| BM25 hạng 1 trúng gold | 88% | 61% | 60% |

Một câu sai số bị validator chặn (`muc_phat-05`). Người viết chọn viết lại. Phiếu được siết **trước khi
có kết quả GPU**: không nhận câu chép liền từ 10 âm tiết, dài quá 40 chữ, hay nêu số Điều/khoản; câu có
AI hỗ trợ phải đánh dấu và không được nhập làm câu người viết. Ba ngưỡng là quy tắc chung, không nhắm
câu nào; gợi ý điều khoản không đổi. Hệ quả: dùng BM25 để quyết định loại lần 1 nên tập viết lại có thể
khó hơn với BM25 so với tập tự nhiên.

## Lần nộp phần dev thứ hai (02/12/2026) — chưa nhập

37 câu (39 dòng), sha256 `4e6d09db…`, người viết khai không có câu nào dùng AI. Chép liền từ gold: trung
vị 5 âm tiết, 0% từ 10 trở lên; dài trung vị 30 chữ; BM25 hạng 1 trúng gold 67%. Claude đọc đối chiếu
trước khi có kết quả GPU, đề nghị loại 12 câu (2 câu bị validator chặn); không sửa câu nào. Chờ người
viết quyết định.

**Lỗi lập gợi ý của M9** (phát hiện khi đối chiếu): với gợi ý đa bước, đoạn thứ hai lấy từ bảng gồm cả
trạng thái đã hết hiệu lực. Ảnh hưởng: phiếu dev 1 gợi ý (`da_buoc-09`, TT79 Đ4 K3 bãi bỏ từ
01/03/2025), phiếu khoá 0. Trong gợi ý nháp test có 7, một gợi ý thành câu test (`t4-da_buoc-013`); dev
cũ có 4, hai gợi ý thành câu (`tD-da_buoc-008`, `-022`). Đối chiếu: đáp án cả ba câu không lấy từ đoạn
hết hiệu lực, gold đều còn hiệu lực ⇒ không đổi test, không đổi số đã báo. Phiếu mới bỏ các gợi ý này
(có test); phiếu đã phát giữ nguyên để không mất bài đang viết.

## Chốt trước khi đo (02/12/2026)

- Nhập **25** câu người viết (nguồn `human`, theo lời khai không dùng AI; Claude không kiểm chứng được).
  Bỏ 12 câu theo `data/qa/human/drop_dev.json`: Claude đề nghị kèm lý do, người viết đồng ý, trước khi có
  kết quả GPU; không sửa câu nào. Cơ cấu: thủ tục 8, mức phạt 7, hành vi 5, đa bước 5.
- Tập đo `data/qa/dev_m19.jsonl` = 75 dev cũ + 25 câu người viết, cộng 40 câu ngoài phạm vi. Các ngưỡng ở
  mục Tiêu chí áp cho **100 câu gộp**; báo riêng hai nhóm. Không đổi ngưỡng.
- Truy hồi 115 câu cũ dùng lại `m14-dev`; 25 câu mới truy hồi bằng embedder + reranker fine-tune trên
  máy thuê (cùng revision), analyzer LLM như cấu hình G. Ba biến thể dùng chung một file truy hồi.
- Dry-run: tổng ≈ 0,4 giờ tính toán; chưa gồm dựng máy, tải 4 model.

## Kết quả (02/12/2026, phiên GPU 14, aidev cổng 20171, vLLM 0.33.0) — không biến thể nào đạt

Hợp lệ: 3 × 140 câu `ok`, 0 lượt sửa số lỗi, 3 × 140 bản chấm `ok`. Truy hồi 25 câu mới trên máy thuê;
dựng lại ở local từ cache trùng top-5 140/140. Cả phiên khoảng 30 phút máy bật.

| 100 câu dev gộp | base (verify2) | concise | noextra |
| --- | --- | --- | --- |
| Judge 2 / 1 / 0 | 46 / 41 / 13 | **59** / 25 / 16 | 45 / 41 / 14 |
| — dev cũ 75 | 37 / 31 / 7 | 45 / 19 / 11 | 36 / 31 / 8 |
| — người viết 25 | 9 / 10 / 6 | 14 / 6 / 5 | 9 / 10 / 6 |
| Tổng citation recall (67 câu có gold) | 66,33 | 62,00 | 64,83 |
| Đủ con số (40 câu có số) | 29 | **24** | 28 |
| Từ chối nhầm câu có gold | 5 | **8** | 6 |
| Từ chối đúng ngoài phạm vi (40) | 40 | 39 | 40 |
| Câu còn vi phạm số sau sửa | 2 | **9** | 4 |
| Số ý trung bình | 3,44 | 1,79 | 3,33 |

- **concise: KHÔNG ĐẠT.** Judge tăng 23, giảm 9 (+14, cả hai nhóm câu cùng chiều) nhưng hỏng ba điều
  kiện chặn: citation recall −4,33 (ngưỡng 2,0), đủ con số −5 (ngưỡng 1), từ chối nhầm +3 (ngưỡng 1).
  Đúng loại rủi ro đã ghi trước: judge thưởng câu ngắn trong khi nội dung kiểm được giảm.
- **noextra: KHÔNG ĐẠT.** Tăng 1, giảm 2; không có tác dụng đo được.
- Giữ `base`. Không chạy lượt gộp, không chỉnh prompt rồi chạy lại trên tập này.

Quan sát sau khi có kết quả (mô tả, không dùng để đổi kết luận): với prompt gọn, model hay ghép hai mã
khung phạt thành một khoảng ("từ {N1} đến {N2}") ⇒ verify bỏ câu, 7/9 câu còn vi phạm là `khoang_ghep`;
5 câu bị từ chối mới đều do không còn ý nào sau kiểm tra. Lợi ích judge của câu gọn là có thật trên
dev nhưng chưa tách được khỏi thiên lệch độ dài của judge; muốn thử lại phải đặt giả thuyết mới và đo
trên tập chưa dùng (không phải dev này).
