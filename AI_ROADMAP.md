# AI Roadmap & Handoff

Cập nhật: 2026-11-22. Dành cho thành viên nhận phần AI. Đọc thêm: [README.md](README.md), [VALIDATION_REPORT.md](VALIDATION_REPORT.md), [AGENTS.md](AGENTS.md), [CONTRIBUTING.md](CONTRIBUTING.md), ADR-008 trong [DECISIONS.md](docs/architecture/DECISIONS.md).

## 1. Bắt đầu

`main` chưa có code MVP, nên tạo nhánh từ `feature/huy-foundation` (tên nhánh `feat/ai-<việc>`):

```powershell
git fetch origin
git switch -c feat/ai-eval origin/feature/huy-foundation
```

Cài môi trường theo README. MVP chạy được không cần AI key (`ai_status=not_configured` là hợp lệ). PR về `main` nếu `main` đã có MVP, ngược lại về `feature/huy-foundation`.

## 2. Hiện trạng

- **Đã có (code + test, chưa chạy provider thật):** trích xuất PDF/DOCX, chunking, embedding + pgvector, semantic retrieval, chat RAG có citation `[S1]`, tóm tắt tài liệu.
- **Chưa có:** model local, bộ đánh giá, AI sinh Quiz/Flashcard, PPTX/OCR, fine-tuning.
- **Quyết định:** chỉ dùng model chạy local, **không gọi API AI bên ngoài**. `GeminiProvider` có sẵn trong code nhưng không dùng, không cần API key.

| File (`services/api/app/…`) | Vai trò |
|---|---|
| `services/ai_provider.py` | Interface `AIProvider` (`embed_document`, `embed_query`, `generate`), `GeminiProvider`, `get_ai_provider()` — chỗ gắn `LocalProvider` |
| `services/rag.py` | Prompt, nguồn `<source>`, hỏi đáp, tóm tắt, lọc citation |
| `services/retrieval.py` | `semantic_search` (pgvector cosine) |
| `services/indexing.py` | Tạo embedding, lưu `embedding_model` theo chunk |
| `services/document_processing.py` | Trích xuất, chunk 1200 ký tự / overlap 200 |
| `api/ai.py`, `api/documents.py` | Endpoint chat, tóm tắt, `POST /documents/{id}/index` |
| `core/config.py` | Cấu hình AI (model, `rag_top_k`, `rag_min_similarity`, …) |
| `tests/test_ai.py` | `FakeAI` — mẫu để test, không gọi provider thật |

**Ràng buộc:** embedding khóa **768 chiều** (config + migration `0003`), đổi số chiều cần migration được duyệt; đổi model embedding phải lập chỉ mục lại. Máy dev có RTX 3050 4GB: chỉ chạy được model GGUF Q4 1.7B–4B, train dùng Kaggle/Colab.

**Không được:** commit `.env`/key/weights/checkpoint/dataset; dùng tài liệu người dùng hoặc DB chính để eval/train; chạy migration/reindex DB chính khi chưa duyệt và backup; gọi provider thật trong unit test; push thẳng `main`.

## 3. Lộ trình (~8 tuần)

Nguyên tắc: **đo trước → model local → cải thiện RAG → mới fine-tune.** Fine-tune dạy hành vi (JSON, trích dẫn, từ chối khi thiếu nguồn), không thay RAG.

| Giai đoạn | Việc chính | Xong khi |
|---|---|---|
| A. Chốt (tuần 1) | Merge `feature/huy-foundation` → `main`; duyệt ADR-008 | ADR duyệt, `main` có MVP |
| B. Eval (tuần 1–2) | Golden set từ tài liệu công khai: ~150 câu có nguồn + ~30 câu ngoài tài liệu; script đo Recall@k, MRR, correctness, citation/refusal accuracy, latency | Script chạy được, có bảng chỉ số cho model đầu tiên |
| C. Model local (tuần 2–3) | `LocalProvider` qua Ollama/llama.cpp localhost, cấu hình chọn provider; thử Qwen3-1.7B/4B, Gemma 3 4B; embedding 768 chiều (`multilingual-e5-base`, `vietnamese-bi-encoder`) | Bảng so sánh các model local, chọn cấu hình |
| D. RAG (tuần 3–4) | Hybrid search (full-text + vector), reranker, tinh chỉnh chunk/top-k/ngưỡng | Recall và citation accuracy tăng rõ |
| E. Quiz/Flashcard AI (tuần 4–5) | Sinh nháp JSON từ tài liệu, sinh viên duyệt trước khi lưu, validator tự động | Tỉ lệ JSON hợp lệ/có căn cứ đạt ngưỡng |
| F. Fine-tune (tuần 5–7, chỉ khi eval cho thấy cần) | QLoRA 4-bit (Unsloth hoặc PEFT+TRL) trên Qwen3-1.7B/4B; 1–3k mẫu, chia train/val/test theo tài liệu; r=16, alpha=32, lr 2e-4, 2–3 epoch; xuất GGUF Q4_K_M chạy bằng Ollama | Vượt base model trên test set, không giảm refusal accuracy |
| G. Nghiệm thu (tuần 7–8) | Model card, lưu weights ngoài GitHub, cập nhật VALIDATION_REPORT | Báo cáo eval cuối |

Kiểm tra license của model và dữ liệu trước khi dùng. Dữ liệu train tự soạn hoặc lấy từ nguồn công khai có license cho phép.

## 4. Kiểm thử

```powershell
cd services/api
.\.venv\Scripts\python.exe -m pytest -q
```
