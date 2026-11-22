# Architecture Decision Records – v0.1

**ADR-001:** Student-only personal learning space. Không có lecturer, class, enrollment hoặc school dashboard.

**ADR-002:** Expo Universal một codebase (Web/Android/iOS) để tối ưu nguồn lực ba người tám tuần. Giao diện responsive giữ cùng hệ màu/typography. Nếu web cần bố cục riêng sẽ thêm component `.web.tsx`, không tách Next.js trong MVP.

**ADR-003:** FastAPI modular monolith (router theo auth/courses/notes/documents) + PostgreSQL, Alembic migrations. Không dùng microservices, queue, Redis hoặc pgvector khi chưa cần. AI tích hợp sau thông qua interface có version.

**ADR-004:** Mọi dữ liệu người dùng được kiểm tra ownership ở backend. Không lưu dữ liệu cá nhân trong mock demo; demo data chỉ hiển thị khi không đăng nhập.

**ADR-005:** Design freeze (giao diện đã được người dùng chốt): notebook/atelier, ấm áp, dễ dùng, indigo `#30469E`, peach `#F7B8A7`, mint `#BEE7D9`, yellow `#F7D37A`, off-white `#FBF8F2`, ink `#263049`. Không dùng robot mascot, dashboard SaaS rập khuôn hoặc phong cách sci-fi neon. Tham chiếu `docs/design/approved-ui-reference.png`.

**ADR-006:** Auth JWT access token 45 phút chỉ giữ trong memory cho v0.1, chưa có refresh token và secure persistence. Bắt buộc cải thiện trước phát hành công khai.

**ADR-007:** Uploaded files lưu local trong development, chưa có antivirus/production object storage. API chặn vượt 10MB và kiểm tra chữ ký file cơ bản. Cần object storage + quét malware trước production.

**ADR-008 (Proposed, 2026-11-22):** Chiến lược AI chỉ dùng model local, không gọi API AI bên ngoài. Model chạy qua Ollama/llama.cpp (GGUF) bằng `LocalProvider` triển khai interface `AIProvider` hiện có; `GeminiProvider` giữ trong code nhưng không dùng. Thứ tự bắt buộc: bộ đánh giá → model local → cải thiện RAG → fine-tune. Chỉ fine-tune (QLoRA) khi số liệu eval cho thấy model gốc chưa đạt; fine-tune dạy hành vi (định dạng, trích dẫn, từ chối), không thay RAG. Giữ embedding 768 chiều trừ khi có migration được duyệt. Không dùng dữ liệu người dùng để eval/training; không commit weights/dataset. Chi tiết: `AI_ROADMAP.md`.
