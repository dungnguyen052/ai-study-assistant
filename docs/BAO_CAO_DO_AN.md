# Khung báo cáo đồ án chuyên ngành – AI Study Assistant

Tài liệu này là **khung sườn** để viết báo cáo. Mỗi mục ghi: nội dung cần viết, bằng chứng lấy ở đâu, hình/bảng nên có và trạng thái.

Ký hiệu trạng thái: **[Có]** đã có đủ dữ liệu trong repo hoặc kết quả · **[Bổ sung]** cần làm hoặc đo thêm · **[Viết]** chỉ cần viết.

Nguyên tắc chung: chỉ ghi số liệu đã đo (nguồn chính là [VALIDATION_REPORT.md](../VALIDATION_REPORT.md)); nói rõ giới hạn; trích dẫn mọi nguồn ngoài (model, thư viện, bộ dữ liệu, bài báo).

---

## Phần mở đầu

| Mục | Nội dung | Trạng thái |
| --- | --- | --- |
| Bìa, lời cam đoan, lời cảm ơn | Theo mẫu của khoa | [Viết] |
| Tóm tắt (≈ 1 trang) | Bài toán, giải pháp (ứng dụng học tập + gia sư AI chạy cục bộ, QLoRA), kết quả chính (adapter 95,4% so với 63,9–69,4% của model gốc trên 108 câu), giới hạn | [Viết] |
| Mục lục, danh mục hình, bảng, từ viết tắt | LLM, RAG, QLoRA, LoRA, GGUF, SFT, JWT, API… | [Viết] |

---

## Chương 1. Giới thiệu

1.1. **Bối cảnh và lý do chọn đề tài** – sinh viên tự học với học liệu rời rạc; nhu cầu hỏi bài, sửa bài, ôn tập; hạn chế của chatbot chung (bịa nội dung, không dựa trên tài liệu riêng, lộ dữ liệu). [Viết]

1.2. **Mục tiêu** – (1) không gian học tập cá nhân: môn học, ghi chú, tài liệu, việc học, luyện tập, tiến độ; (2) gia sư AI tiếng Việt: giải thích, sửa bài, trả lời có trích dẫn, tạo câu luyện tập; (3) **tự huấn luyện** adapter và chạy cục bộ, không gọi API AI thương mại. [Viết]

1.3. **Phạm vi và đối tượng** – chỉ dành cho sinh viên (không có giảng viên/lớp, xem ADR-001 trong [docs/architecture](architecture/DECISIONS.md)); tiếng Việt; Web + Android (Expo). Ngoài phạm vi: huấn luyện từ đầu, OCR, đa phương thức, triển khai công khai. [Viết]

1.4. **Đóng góp chính** – liệt kê 4–5 ý: ứng dụng đầy đủ nghiệp vụ; quy trình dữ liệu tiếng Việt có kiểm chứng tự động; huấn luyện QLoRA trên GPU miễn phí; chạy model 4B trên GPU 4 GB; cơ chế chống bịa (trích dẫn nguyên văn, oracle cho trắc nghiệm). [Viết]

1.5. **Bố cục báo cáo**. [Viết]

---

## Chương 2. Tổng quan và cơ sở lý thuyết

2.1. **Các sản phẩm liên quan** – so sánh với Notion/Google Classroom/Quizlet/Khanmigo/ChatGPT theo bảng tiêu chí: học liệu cá nhân, trích dẫn nguồn, tiếng Việt, chạy cục bộ, quyền riêng tư. [Bổ sung: khảo sát + bảng]

2.2. **Mô hình ngôn ngữ lớn** – Transformer, instruction tuning, chat template; Qwen3-4B-Instruct-2507 (lý do chọn: Apache-2.0, tiếng Việt, vừa GPU nhỏ). [Viết, trích model card]

2.3. **Fine-tuning hiệu quả tham số** – LoRA (ma trận hạng thấp), QLoRA (NF4, double quant, paged optimizer); vì sao fine-tune dạy *hành vi* (định dạng, trích dẫn, từ chối) chứ không dạy kiến thức. [Viết, trích bài báo LoRA/QLoRA]

2.4. **Truy xuất ngữ cảnh (RAG) và chống bịa** – lấy ngữ cảnh từ học liệu người dùng; chỉ chấp nhận trích dẫn có thật trong nguồn; từ chối khi thiếu dữ kiện; prompt injection từ tài liệu. [Viết]

2.5. **Lượng tử hóa và suy luận cục bộ** – GGUF, Q4_K_M, llama.cpp, LoRA nạp lúc chạy, bật/tắt theo request. [Viết]

2.6. **Công nghệ ứng dụng** – Expo/React Native, FastAPI, SQLAlchemy/Alembic, PostgreSQL, JWT + refresh token xoay vòng. [Viết]

Hình gợi ý: sơ đồ LoRA; sơ đồ QLoRA; sơ đồ RAG có kiểm tra trích dẫn.

---

## Chương 3. Phân tích và thiết kế hệ thống

3.1. **Yêu cầu chức năng** – bảng chức năng (lấy từ mục "Chức năng hiện tại" của [README](../README.md)) + sơ đồ use case (Sinh viên; hệ thống AI). [Có dữ liệu · Bổ sung hình use case]

3.2. **Yêu cầu phi chức năng** – bảo mật (quyền sở hữu dữ liệu, JWT, API key nội bộ, server model chỉ ở loopback), riêng tư (không gửi dữ liệu ra ngoài), hiệu năng (≤ 30 giây/câu, thực tế 3,6 giây), khả dụng (AI lỗi không ảnh hưởng chức năng khác). [Có]

3.3. **Kiến trúc tổng thể** – sơ đồ: Expo → FastAPI → PostgreSQL; FastAPI → llama.cpp (127.0.0.1). Giải thích vì sao modular monolith (ADR-003). [Có · Bổ sung hình]

3.4. **Thiết kế cơ sở dữ liệu** – ERD các bảng: users, auth_sessions, courses, notes, documents, last_opened, study_tasks, quiz_sets, quiz_questions, practice_attempts (migration `0001`–`0006` trong `services/api/migrations/versions`). [Có · Bổ sung ERD]

3.5. **Thiết kế API** – bảng endpoint (mục "API và phiên đăng nhập" của README) + đặc tả `/tutor/answer`: request (`mode`, `question`, `student_attempt`, `grounded`, `course_id`, `document_ids`) và response (`status`, `answer`, `model`, `citations`, `practice`). [Có]

3.6. **Thiết kế Gia sư AI** – sơ đồ tuần tự một câu hỏi: kiểm quyền → lấy ngữ cảnh → prompt runtime → model → kiểm tra đầu ra → trả về; bảng 4 chế độ và quy tắc kiểm tra từng chế độ (`services/api/app/services/tutor_engine.py`); cơ chế chọn adapter bằng SHA-256 manifest và quay về model gốc (`tutor_runtime.py`). [Có · Bổ sung sơ đồ tuần tự]

3.7. **Thiết kế giao diện** – phong cách Notebook Atelier (ADR-005, `docs/design`), các màn hình chính, màn Gia sư AI. [Có · Bổ sung ảnh chụp]

---

## Chương 4. Xây dựng dữ liệu và huấn luyện mô hình

4.1. **Bài học từ thí nghiệm trước** – bộ V2/V2.1 khoảng 92% tiếng Anh, câu trả lời cụt, prompt khác runtime → adapter 54% so với 82% của model gốc (holdout 28 câu). Kết luận: dữ liệu phải tiếng Việt và đúng định dạng runtime. Nguồn: `final-rescore-v2.json` trong kho artifacts của nhóm. [Có]

4.2. **Thiết kế bộ dữ liệu `vi-synth-v1`** – 5 loại mẫu; 8 dạng toán + thông báo môn học hư cấu; đáp số tính bằng số hữu tỉ chính xác; lời giải sai có chủ đích cho chế độ sửa lỗi; bảng thống kê (mục 2 của VALIDATION_REPORT). Mã: `ai-training/vi_tutor_synth.py`. [Có]

4.3. **Kiểm soát chất lượng dữ liệu** – kiểm tra định dạng runtime; kiểm tra độc lập (`vi_tutor_audit.py`, 2.376 phép tính, 0 lỗi); thử cài lỗi để chứng minh bộ kiểm tra hoạt động; lọc trùng; duyệt theo khuôn (`REVIEW_SAMPLE.csv`); chia tập theo nhóm nguồn. Kể các lỗi thật đã phát hiện và sửa (lặp loại từ, phương án vô lý, nghiệm x = 0, chia tập lệch). [Có]

4.4. **Quy trình huấn luyện** – Kaggle T4; cấu hình QLoRA (mục 3 của VALIDATION_REPORT); PREFLIGHT → SMOKE → FULL; checkpoint lưu vào Private Dataset; xử lý sự cố thực tế (lượt bị hủy, chạy lại cùng RUN_ID). Mã: `train_sft.py`, `qwen-sft-vi-kaggle.ipynb`. [Có · Bổ sung đường loss]

4.5. **Đưa model vào chạy cục bộ** – chuyển LoRA sang GGUF; llama.cpp trên RTX 3050 4 GB; đo VRAM và tốc độ. [Có]

Bảng/hình gợi ý: thống kê bộ dữ liệu; ví dụ 1 mẫu mỗi loại; cấu hình huấn luyện; đường loss theo bước; sơ đồ quy trình dữ liệu → Kaggle → GGUF → ứng dụng.

[Bổ sung] Lấy đường loss: tab **Output** của notebook Kaggle → `ai-study-qwen/sft/<RUN_ID>/reports/` (hoặc log) và vẽ biểu đồ.

---

## Chương 5. Cài đặt, kiểm thử và đánh giá

5.1. **Môi trường cài đặt** – phần cứng (RTX 3050 Laptop 4 GB), phần mềm (Python 3.12, Node 22, PostgreSQL 17, llama.cpp b12833). [Có]

5.2. **Kiểm thử tự động** – bảng số test (mục 1 của VALIDATION_REPORT); giải thích các test quan trọng (quyền sở hữu, quay về model gốc, chỉ loopback). [Có]

5.3. **Phương pháp đánh giá AI** – chấm theo cách ứng dụng xử lý thật (`vi_runtime_eval.py`): trắc nghiệm phải là JSON hợp lệ và đúng đáp án; trích dẫn phải nguyên văn và đúng câu; sửa lỗi phải đúng bước và đúng đáp số; ngưỡng chấp nhận đặt trước. [Có]

5.4. **Kết quả** – bảng so sánh 4 cột (mục 4 của VALIDATION_REPORT); biểu đồ cột theo loại câu hỏi; phân tích: cải thiện lớn nhất ở sửa lỗi (17% → 96%) và trắc nghiệm; tác động của lượng tử hóa (−2 điểm); thời gian trả lời. Tệp kết quả chi tiết: `base.jsonl`, `fine_tuned.jsonl`, `report.json`. [Có · Bổ sung biểu đồ]

5.5. **Phân tích lỗi** – lấy 5–10 câu adapter sai hoặc diễn đạt chưa chuẩn từ `fine_tuned.jsonl`, phân loại nguyên nhân. [Bổ sung]

5.6. **Đánh giá độc lập bằng câu hỏi viết tay** – 20–30 câu do nhóm tự viết, khác khuôn dữ liệu; chấm tay model gốc vs adapter theo thang 0–2 (đúng, dễ hiểu, không bịa). **Rất nên làm** để số liệu thuyết phục hơn. [Bổ sung]

5.7. **Kiểm thử đầu–cuối và giao diện** – 6 kịch bản (mục 5 của VALIDATION_REPORT) kèm ảnh chụp màn hình. [Có · Bổ sung ảnh]

5.8. **Đánh giá bảo mật và quyền riêng tư** – các kiểm tra đã làm (mục 5 của VALIDATION_REPORT). [Có]

5.9. **(Tùy chọn) Khảo sát người dùng** – 10–20 sinh viên dùng thử, bảng câu hỏi SUS hoặc Likert. [Bổ sung]

---

## Chương 6. Kết luận và hướng phát triển

6.1. **Kết quả đạt được** – đối chiếu từng mục tiêu ở 1.2. [Viết]

6.2. **Hạn chế** – lấy từ mục 6 của VALIDATION_REPORT: test cùng khuôn với train; diễn đạt đôi khi chưa chuẩn; dữ liệu hẹp; Gợi ý cố định; chưa đọc PDF; tìm nguồn theo từ khóa; chưa kiểm trên Android/iOS; một luồng suy luận. [Có]

6.3. **Hướng phát triển** – dữ liệu viết tay đa dạng hơn (nhiều môn); Việt hóa GSM8K (`qwen-vi-gsm-draft-kaggle.ipynb` đã có sẵn); tìm nguồn bằng embedding (pgvector) và đọc PDF; gợi ý do model sinh có kiểm tra không lộ đáp án; lặp lại ngắt quãng cho ôn tập (SM-2); triển khai server có GPU cho nhiều người dùng. [Viết]

---

## Tài liệu tham khảo (tối thiểu)

- Hu et al., *LoRA: Low-Rank Adaptation of Large Language Models*, 2021.
- Dettmers et al., *QLoRA: Efficient Finetuning of Quantized LLMs*, 2023.
- Lewis et al., *Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks*, 2020.
- Qwen Team, model card *Qwen3-4B-Instruct-2507* (Hugging Face).
- llama.cpp và định dạng GGUF (GitHub ggml-org/llama.cpp).
- Tài liệu Hugging Face Transformers, PEFT, TRL; FastAPI; Expo; PostgreSQL.
- (nếu dùng) Cobbe et al., *Training Verifiers to Solve Math Word Problems* (GSM8K), 2021.

## Phụ lục

A. Hướng dẫn cài đặt và chạy (rút từ README, mục "Chạy cục bộ" và "Gia sư AI"). [Có]
B. Ví dụ dữ liệu huấn luyện mỗi loại (1–2 mẫu). [Có]
C. Bảng kết quả đánh giá chi tiết theo từng câu (rút từ `report.json`). [Có]
D. Ảnh chụp màn hình ứng dụng. [Bổ sung]
E. Đặc tả API `/tutor/answer` (lấy từ `/docs` của backend). [Có]

---

## Danh sách việc cần làm thêm trước khi viết xong

| # | Việc | Ai | Ghi chú |
| --- | --- | --- | --- |
| 1 | Bộ 20–30 câu hỏi viết tay + chấm tay model gốc vs adapter | Model | Quan trọng nhất cho phần đánh giá |
| 2 | Biểu đồ loss và biểu đồ cột kết quả | Model | Từ report Kaggle và `report.json` |
| 3 | Phân tích 5–10 câu adapter sai | Model | Từ `fine_tuned.jsonl` |
| 4 | Sơ đồ use case, kiến trúc, ERD, sơ đồ tuần tự Tutor | Backend | draw.io hoặc PlantUML |
| 5 | Ảnh chụp màn hình các màn hình chính và Gia sư AI | Frontend/QA | Dùng tài khoản và dữ liệu minh họa |
| 6 | Bảng so sánh sản phẩm liên quan | Cả nhóm | Chương 2 |
| 7 | Kiểm thử trên Android Emulator | Frontend/QA | Hiện **CHƯA KIỂM** |
| 8 | (Tùy chọn) Khảo sát người dùng | Cả nhóm | Chương 5.9 |

## Gợi ý slide bảo vệ (12–15 slide)

Bài toán → Mục tiêu → Kiến trúc → Demo ứng dụng → Gia sư AI hoạt động thế nào → Thí nghiệm thất bại và bài học → Dữ liệu tiếng Việt có kiểm chứng → Huấn luyện QLoRA trên Kaggle → Chạy trên GPU 4 GB → Kết quả (bảng + biểu đồ) → Hạn chế → Hướng phát triển.

**Kịch bản demo (5–7 phút):** đăng nhập → tạo ghi chú môn học → hỏi theo ghi chú (thấy trích dẫn) → hỏi điều không có (thấy từ chối) → sửa bài phương trình → tạo câu luyện tập rồi lưu → làm bài trong Luyện tập → xem Tiến độ.

## Câu hỏi phản biện nên chuẩn bị

- Vì sao không dùng ChatGPT/Gemini API? (riêng tư, chi phí, yêu cầu tự huấn luyện)
- Fine-tune khác gì RAG, vì sao cần cả hai?
- 95% có đáng tin không khi test sinh cùng khuôn với train? (trả lời bằng bộ câu viết tay ở việc #1)
- Làm sao biết AI không bịa? (trích dẫn nguyên văn, oracle trắc nghiệm, từ chối khi thiếu nguồn)
- Chạy cho nhiều người dùng thì sao? (một luồng; hướng phát triển server GPU)
- Dữ liệu người dùng có bị dùng để huấn luyện không? (không; dữ liệu train tự tạo, CC0)
