# Báo cáo nghiệm thu – Gia sư AI (nhánh `feature/AILearning`)

**Ngày:** 2026-11-29 · **Commit được kiểm:** `ec4c1b1` · **Kết luận:** Gia sư AI chạy được đầu–cuối trên máy cá nhân với adapter do nhóm huấn luyện; đạt ngưỡng chấp nhận đã đặt trước. Có các giới hạn ở mục 6.

Chỉ ghi kết quả đã chạy thật. Mục nào chưa chạy ghi rõ **CHƯA KIỂM**.

## 1. Kiểm thử tự động

| Bộ test | Lệnh | Kết quả |
| --- | --- | --- |
| Backend | `pytest -q` (SQLite trong bộ nhớ) | 172/172 PASS |
| Backend lint | `ruff check app tests --select E4,E7,E9,F` | PASS |
| Frontend | `node --test apps/student-app/tests/*.test.cjs` | 110/110 PASS |
| Frontend kiểu | `npm run typecheck` | PASS |
| Dữ liệu/huấn luyện | `python -m unittest discover -s ai-training` | 259/259 PASS |

Test mới cho phần AI: gọi server model giả (thành công, lỗi HTTP, JSON hỏng, timeout, adapter lỗi rồi quay về model gốc), chỉ chấp nhận địa chỉ loopback, tệp chọn adapter khớp/không khớp SHA-256, đáp án luyện tập chỉ lấy từ câu hỏi của chính người dùng, notebook Kaggle nhúng đúng mã nguồn hiện tại, bộ kiểm tra dữ liệu phát hiện lỗi được cài cố ý.

**Lỗi có sẵn, chưa sửa:** một vài test trong `test_practice.py` và `test_progress.py` thỉnh thoảng thất bại ngẫu nhiên; đã tái hiện trên commit trước khi có phần AI (3/6 lần chạy). Không do phần AI gây ra.

## 2. Dữ liệu huấn luyện

| Hạng mục | Kết quả |
| --- | --- |
| Bộ `vi-synth-v1` | 1.080 mẫu tiếng Việt, 360 nhóm nguồn: giải thích 240, sửa lỗi 240, trắc nghiệm 240, trả lời có trích dẫn 240, từ chối 120 |
| Định dạng | Đúng system prompt và payload JSON mà `tutor_engine` gửi lúc chạy |
| Kiểm tra độc lập | 2.376 phép tính được tính lại: 0 sai; đáp số khớp giữa các chế độ; trích dẫn đúng chủ đề; không lỗi lặp từ |
| Duyệt | Người duyệt đọc mẫu theo khuôn, chấp nhận toàn bộ; giấy phép CC0-1.0 cho dữ liệu tự tạo |
| Chia tập | train 864 / validation 108 / test 108, chia theo nhóm nguồn, kiểm tra chéo không trùng |
| Độ dài | mẫu dài nhất 621 token (giới hạn 1.024) |

## 3. Huấn luyện

| Hạng mục | Giá trị |
| --- | --- |
| Model gốc | `Qwen/Qwen3-4B-Instruct-2507`, revision `cdbee75f…0554` |
| Phương pháp | QLoRA NF4, LoRA r=16, alpha=32, tất cả lớp linear, lr 1e-4, 2 epoch, 216 bước |
| Hạ tầng | Kaggle, GPU T4, notebook `qwen-sft-vi-kaggle.ipynb` |
| Lượt | `kaggle-vi-full-20261128T120423Z-1f6047` |
| Loss | 1,50 (bước đầu, lượt smoke) → khoảng 0,63 ở 5% đầu lượt full |
| Tệp adapter | SHA-256 `adapter_model.safetensors` = `8bfb2d46…ccab2`, khớp `training-manifest.json` sau khi tải về |

## 4. Đánh giá theo định dạng runtime (108 câu test)

| Loại câu hỏi | Kaggle – gốc | Kaggle – adapter | Máy cá nhân – gốc | Máy cá nhân – adapter |
| --- | --- | --- | --- | --- |
| Sửa lỗi (29) | 17,2% | 96,5% | 17,2% | 96,5% |
| Giải thích (29) | 93,1% | 93,1% | 89,7% | 93,1% |
| Trả lời có trích dẫn (14) | 85,7% | 100% | 85,7% | 100% |
| Từ chối khi thiếu nguồn (7) | 100% | 100% | 100% | 100% |
| Tạo trắc nghiệm (29) | 62,1% | 100% | 86,2% | 93,1% |
| **Tổng** | **63,9%** | **97,2%** | **69,4%** | **95,4%** |

- Kaggle: transformers + bitsandbytes 4-bit. Máy cá nhân: llama.cpp b12833, `Qwen3-4B Q4_K_M` + LoRA f16, RTX 3050 Laptop 4 GB.
- Ngưỡng chấp nhận đặt trước: adapter ≥ 90% và hơn model gốc ≥ 2 điểm, không loại nào giảm quá 5 điểm. **Đạt** trên cả hai môi trường.
- Thời gian trả lời trung bình trên máy cá nhân: adapter 3,6 giây/câu, model gốc 6,3 giây/câu. VRAM khoảng 3,0/4,1 GB. Tốc độ sinh 44–55 token/giây.
- Chuyển sang GGUF 4-bit làm adapter giảm khoảng 2 điểm, chủ yếu ở trắc nghiệm.

## 5. Kiểm thử đầu–cuối trên trình duyệt

Môi trường: Expo Web + FastAPI + PostgreSQL (`ai-learning-db`, migration `0006`) + llama.cpp, tài khoản thử tổng hợp.

| Kịch bản | Kết quả |
| --- | --- |
| Giải thích bài giảm giá 20% | ĐẠT: đúng 360.000 đồng, nhãn "Gia sư đã huấn luyện" |
| Hỏi theo ghi chú của môn | ĐẠT: trích đúng câu, kèm "Ghi chú · Thông báo môn học · Đoạn 1" |
| Hỏi điều ghi chú không có | ĐẠT: "Không đủ dữ kiện trong học liệu", không bịa |
| Sửa bài phương trình bậc nhất | ĐẠT về kết quả (đúng bước sai, x = 5); lời giải thích diễn đạt chưa chuẩn |
| Luyện tập: tạo phương án rồi lưu | ĐẠT: 4 phương án, đúng đáp án, lưu vào bộ câu hỏi thành công |
| Giao diện khổ điện thoại 375 px | ĐẠT: không tràn ngang |

Bảo mật đã kiểm: server model chỉ nghe `127.0.0.1`, thiếu/sai API key bị từ chối 401; `.env` không bị Git theo dõi và chưa từng được commit; API key không nằm trong tệp nào của repo và không xuất hiện trong `/health`, `/openapi.json`; backend từ chối `TUTOR_LLM_URL` không phải loopback.

## 6. Giới hạn và việc chưa kiểm

- Tập test sinh cùng khuôn với dữ liệu train: con số đo khả năng làm đúng định dạng và nhiệm vụ, **chưa** đo chất lượng với câu hỏi tự do. Cần thêm bộ câu hỏi viết tay độc lập.
- Lời giải thích đôi khi diễn đạt chưa chuẩn dù kết quả đúng (ví dụ lý do chuyển vế).
- Dữ liệu chủ yếu là toán và thông báo học vụ hư cấu; văn phong khá đều.
- Gợi ý luôn trả một câu cố định; tài liệu PDF chưa dùng được làm nguồn; tìm nguồn theo từ khóa, chưa dùng embedding.
- **CHƯA KIỂM:** Tutor trên Android/iOS; nhiều người dùng đồng thời (server chạy 1 luồng); máy không có GPU.
- Bộ holdout 28 câu của thí nghiệm trước dùng prompt khác runtime và chủ yếu chấm Gợi ý, nên không dùng cho adapter này.

## Lịch sử

Báo cáo trước (Foundation v0.1, 2026-10-14) chỉ có 4 test backend và chưa kiểm Expo, PostgreSQL thật hay AI; đã được thay bằng báo cáo này.
