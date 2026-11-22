# AI sau nền tảng (chưa thực hiện)

> **Đã lỗi thời (v0.1).** RAG, citations và pgvector đã được xây dựng. Kế hoạch hiện hành nằm ở [AI_ROADMAP.md](../../AI_ROADMAP.md). File này giữ lại để tham khảo định hướng ban đầu.

## Mục tiêu
Không tải model, không chạy inference, không xây RAG, không Fine-tune trong v0.1. Để chuẩn bị, API và frontend tách theo module nghiệp vụ.

## Định hướng tích hợp
1. `KnowledgeService`: phân tích tài liệu PDF/DOCX/PPTX, chunking, citations và pgvector migration riêng.
2. `TutorService`: interface cho provider (mock/local/cloud/Qwen adapter), guardrails theo học liệu cá nhân.
3. `PracticeService`: AI tạo câu hỏi nhưng vẫn cần validation và lưu kết quả thật.
4. `DiagnosticService`: có thể fine-tune Qwen3-1.7B / mô hình classifier nhỏ hơn, so sánh baseline, train/val/test.
5. `Evals`: đo citation accuracy, correctness, error classification F1, latency và chi phí.

Không đưa model weights/checkpoint hoặc private datasets vào GitHub. Model Qwen3-1.7B mới là ứng viên, chưa phải quyết định khóa.
