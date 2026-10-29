# Validation Report — Phase 2

Ngày kiểm tra: 2026-10-29.

## PASS

- Backend: `111 passed` với `pytest`; Gemini được mock, không gọi API thật.
- Frontend: `86 passed`; TypeScript `tsc --noEmit` PASS.
- Ruff (`E4`, `E7`, `E9`, `F`) và Python compile: PASS.
- Expo Doctor: `21/21` PASS.
- SQLite migration test: upgrade `base -> head` và downgrade `head -> base` PASS trên database tạm.
- Backup cuối trước cutover: custom-format `pg_dump` tại `D:\ai-study-assistant-backups\phase1-final-before-cutover-20261029-165855.dump`, 21,498 bytes, SHA-256 `A42B474AAFAB5114FD7746F21EF55783B0C936DC7B1F486E9492F33460157CF0`; archive list và restore PASS.
- Restore sang volume bền vững mới `infrastructure_study_db_pgvector_v2`: PASS; checksum trong container khớp file host.
- Locale/collation cũ và mới cùng `en_US.utf8`.
- Cutover database chính: PASS. `infrastructure-db-1` đang dùng `pgvector/pgvector:0.8.7-pg17-bookworm`, volume `infrastructure_study_db_pgvector_v2`, cổng `127.0.0.1:15432`, health `healthy`.
- Compose restart: PASS và vẫn gắn đúng volume mới.
- PostgreSQL 17.11, pgvector 0.8.7, Alembic `0003_phase2_ai`, cột `vector(768)` và exact cosine query: PASS.
- Dữ liệu Giai đoạn 1 giữ nguyên: `users=2`, `courses=0`, `notes=0`, `documents=1`, `document_chunks=15`; không có orphan hoặc duplicate chunk index.
- Constraints sau migration: 14 foreign keys, 9 primary keys. Các bảng AI mới bắt đầu rỗng đúng dự kiến.
- Volume cũ `infrastructure_study_db_data` vẫn tồn tại, không bị sửa/xóa và giữ database `0002_document_chunks` tại thời điểm backup/cutover.
- Backend smoke trên database mới: health, Swagger/OpenAPI, register/login, Course CRUD, Note CRUD, conversation/history/delete và hành vi AI không key/không source đều PASS. Dữ liệu tổng hợp đã cleanup, counts trở về baseline.
- Đã sửa URL database mặc định từ `localhost` sang `127.0.0.1`; trên Windows, `localhost:15432` bị treo do IPv6 trong khi IPv4 hoạt động.
- Gemini configuration: `gemini-embedding-2`, 768 chiều, `gemini-3.5-flash-lite`, timeout và bounded retry được kiểm tra bằng mock; `AI_AUTO_INDEX=false`.

## NOT VERIFIED

- Không gọi Gemini API thật; quota, latency và chất lượng câu trả lời thật chưa được kiểm tra.
- Chưa lập chỉ mục hoặc gửi tài liệu thật ra Gemini.
- Chưa chạy E2E trình duyệt với Backend + Gemini thật.
- Chưa kiểm tra Android/iOS runtime cho giao diện AI Tutor.
- Rollback về volume cũ chưa được thực thi sau cutover; volume cũ và quy trình rollback đã được bảo toàn/ghi lại. Nếu có dữ liệu mới sau cutover phải backup và đối soát trước khi rollback.

## Manual steps

1. Giữ hai file backup ngoài repository và bảo vệ quyền truy cập; không xóa volume cũ trước khi hoàn tất thời gian theo dõi sau cutover.
2. Thêm `GEMINI_API_KEY` vào `services/api/.env`; giữ `AI_AUTO_INDEX=false` và `AI_CONNECTION_VERIFIED=false`.
3. Khởi động Backend, kiểm tra health phải là `configured_not_verified`.
4. Khi chấp thuận phát sinh request/chi phí, dùng một tài liệu mẫu không nhạy cảm để kiểm tra index, Chat, citations, summary, quota và latency.
5. Chỉ sau kiểm thử Gemini thật thành công mới đặt `AI_CONNECTION_VERIFIED=true`.
