# AI Study Assistant – Phase 2 v0.2

> **Ứng dụng học tập AI cá nhân dành cho sinh viên.** Web + Android + iOS. Nhóm 3 người, kế hoạch 8 tuần. Chốt phong cách **Notebook Atelier** – thân thiện, gọn nhẹ, sắc màu ấm.

**Đây là sản phẩm đang phát triển.** Không có chức năng giảng viên; Quiz, Flashcard và Progress server thuộc Giai đoạn 3.

## Trạng thái thực tế

| Hạng mục | v0.1 |
|---|---|
| Expo Universal, routing, responsive shell, giao diện tiếng Việt | Có source, cần cài npm và kiểm thử trên máy Windows |
| Health API, API Docs | Có source |
| Đăng ký, đăng nhập JWT access token | Có source; chưa có refresh token |
| Môn học cá nhân | Backend CRUD; frontend xem/tạo môn |
| Ghi chú cá nhân | Backend CRUD; frontend xem/tạo ghi chú |
| Lưu trữ tài liệu | Backend upload/list/download/delete; frontend upload/list/open/delete |
| Xử lý tài liệu | PDF có text và DOCX được trích xuất/chunk; PPTX vẫn lưu được nhưng chưa trích xuất |
| Practice, Progress | UI và dữ liệu minh họa; quiz có thể làm trong phiên, **không lưu server** |
| AI Tutor và RAG | Có embedding, exact cosine retrieval, citation, lịch sử và giao diện; cần cấu hình Gemini và lập chỉ mục |
| Tóm tắt, giải thích | Có source; tóm tắt dài theo nhiều bước, giải thích dựa trên retrieval |
| Fine-tuning | Không triển khai |
| Android/iOS build kiểm chứng | **Chưa thể kiểm chứng trong môi trường tạo artifact** |
| PostgreSQL | PostgreSQL 17 + pgvector 0.8.7, Docker Compose + Alembic |
| GitHub Repository | Chưa tạo / chưa push; nhóm tự tạo sau khi kiểm tra |

## Cấu trúc
```
apps/student-app/       Expo Router, TypeScript, Web/Android/iOS
services/api/          FastAPI, SQLAlchemy, Alembic, PostgreSQL
docs/design/           Reference hình đã chốt, theme tokens
docs/architecture/     ADR, kế hoạch AI tích hợp sau
docs/development/      Hướng dẫn setup Windows và emulator
infrastructure/        Docker Compose Postgres
.github/               CI, PR / Issue templates
```

## Bắt đầu trên Windows
Đọc kỹ **[`docs/development/WINDOWS_SETUP.md`](docs/development/WINDOWS_SETUP.md)**. Đây là file hướng dẫn từng lệnh cần chạy.

Tóm tắt:
```powershell
# Terminal 1: database
docker compose -f infrastructure/docker-compose.yml up -d

# Terminal 2: backend, sau khi tạo .venv, cài requirements và copy .env
cd services/api
alembic upgrade head
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# Terminal 3: frontend ở root
npm install
npm run web
```

## API docs
Khi API chạy: `http://localhost:8000/docs`. Hợp đồng OpenAPI sinh tự động từ FastAPI.

PostgreSQL trong Docker được công bố tại `127.0.0.1:15432`; Backend và Alembic dùng địa chỉ IPv4 này theo mặc định để tránh `localhost` phân giải sang IPv6 trên Windows. Có thể ghi đè bằng `DATABASE_URL` trong môi trường phát triển.

Database Giai đoạn 2 hiện dùng image `pgvector/pgvector:0.8.7-pg17-bookworm`, volume ngoài Compose `infrastructure_study_db_pgvector_v2` và Alembic revision `0003_phase2_ai`. Volume Giai đoạn 1 `infrastructure_study_db_data` được giữ nguyên để rollback có kiểm soát.

## Cấu hình AI

API key chỉ được đặt ở môi trường Backend. Không dùng biến `EXPO_PUBLIC_*` cho secrets.

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `GEMINI_API_KEY` | Không có | Khi chưa đặt, API AI trả về trạng thái chưa cấu hình |
| `EMBEDDING_MODEL` | `gemini-embedding-2` | Model tạo embedding |
| `EMBEDDING_DIMENSIONS` | `768` | Phải khớp migration `vector(768)`; đổi giá trị cần migration và reindex |
| `LLM_MODEL` | `gemini-3.5-flash-lite` | Model trả lời/tóm tắt; có thể ghi đè nếu tài khoản dùng model khác |
| `AI_AUTO_INDEX` | `false` | `false` bảo đảm upload không tự gửi nội dung ra Gemini; người dùng lập chỉ mục thủ công |
| `AI_CONNECTION_VERIFIED` | `false` | Chỉ đặt `true` sau khi đã chủ động kiểm thử Gemini thật thành công |
| `AI_REQUEST_TIMEOUT_SECONDS` | `45` | Timeout mỗi request; SDK retry tối đa 3 lần cho 408/429/5xx với backoff hữu hạn |
| `RAG_TOP_K` | `6` | Số chunks tối đa đưa vào context |
| `RAG_MIN_SIMILARITY` | `0.45` | Ngưỡng cosine ban đầu, cần hiệu chỉnh bằng dữ liệu mẫu |

Health API trả `ai_status=not_configured` khi chưa có key, `configured_not_verified` khi key đã được nạp, và `verified` chỉ khi operator đặt `AI_CONNECTION_VERIFIED=true` sau kiểm thử thật thành công. Không đặt cờ này chỉ vì key tồn tại.

Để tự cấu hình Gemini, copy `services/api/.env.example` thành `services/api/.env`, thay `JWT_SECRET` bằng giá trị riêng và đặt `GEMINI_API_KEY`. Không commit `.env`, không đặt key trong biến `EXPO_PUBLIC_*`, giữ `AI_AUTO_INDEX=false` và `AI_CONNECTION_VERIFIED=false` cho đến khi hoàn tất kiểm thử thật.

Sau khi cấu hình key, mở trang Tài liệu và chọn **Lập chỉ mục AI**. Thao tác này gửi nội dung chunks tới Gemini. Không bật `AI_AUTO_INDEX=true` nếu người dùng chưa đồng ý luồng dữ liệu này.

## Nâng cấp PostgreSQL an toàn

Docker image Giai đoạn 2 giữ nguyên PostgreSQL major 17 nhưng đổi từ Alpine sang image pgvector dựa trên Debian. Migration không được tự động chạy khi container khởi động.

Không đổi image trực tiếp trên volume Giai đoạn 1. Quy trình an toàn là tạo logical backup, restore và chạy migration trên container riêng trước; chỉ cutover database chính sau khi có phê duyệt:

```powershell
# Chọn tên duy nhất và thư mục bảo mật ngoài repository.
$backupName = 'study_db_before_phase2.dump'
$backupPath = "D:\secure-backups\$backupName"

# Tạo custom-format dump bên trong container rồi sao chép nhị phân ra host.
docker exec infrastructure-db-1 pg_dump -U study -d study_db -Fc -f "/tmp/$backupName"
docker cp "infrastructure-db-1:/tmp/$backupName" $backupPath
Get-Item -LiteralPath $backupPath
Get-FileHash -Algorithm SHA256 -LiteralPath $backupPath

# Restore vào PostgreSQL 17 + pgvector riêng, so sánh revision/schema/count,
# rồi chạy migration bằng DATABASE_URL trỏ tới bản sao đó.
# Không chạy `docker compose up -d db` hoặc Alembic trên cổng 15432 trong bước xác minh.
```

Không xóa/reset volume và không dùng lại volume Giai đoạn 1 cho container thử nghiệm. Sau khi backup, xác minh checksum/archive, số lượng bản ghi, khóa ngoại và Alembic revision trên bản restore. Với rollback, dùng `alembic downgrade 0002_document_chunks` **chỉ trên bản sao**; thao tác này xóa dữ liệu AI mới nhưng giữ schema Giai đoạn 1. Việc thay container/image chính và chạy `0003_phase2_ai` trên database chính là bước cutover riêng, cần phê duyệt trước.

### Rollback sau cutover

Volume cũ hiện vẫn là `infrastructure_study_db_data` với image tương thích `postgres:17-alpine`. Trước rollback phải dừng Backend và mọi writer. Nếu database mới đã nhận dữ liệu mới, tạo backup mới và đối soát dữ liệu trước; không tự bỏ dữ liệu phát sinh.

Quy trình khẩn cấp khi chưa có ghi mới sau cutover:

```powershell
docker compose -f infrastructure/docker-compose.yml stop db
docker rm infrastructure-db-1
docker run -d --name infrastructure-db-1 --restart unless-stopped `
  -e POSTGRES_USER=study -e POSTGRES_PASSWORD=study_local_only -e POSTGRES_DB=study_db `
  -p 127.0.0.1:15432:5432 `
  -v infrastructure_study_db_data:/var/lib/postgresql/data `
  --health-cmd "pg_isready -U study -d study_db" --health-interval 5s --health-timeout 5s --health-retries 10 `
  postgres:17-alpine
```

Sau rollback, xác minh health, revision `0002_document_chunks`, counts/integrity và Backend API. Để trở lại quản lý bằng Compose lâu dài, review và đổi lại image/volume trong `infrastructure/docker-compose.yml`; không dùng `down -v` hoặc xóa bất kỳ volume nào.

## UI và demo data
Mở ứng dụng lần đầu sẽ hiển thị dữ liệu mẫu để kiểm tra phong cách mà không cần đăng nhập. Các màn hình có nhãn `Bản xem trước`, `Dữ liệu minh họa`. Khi đăng nhập bằng API thật, Courses, Notes, Documents gọi dữ liệu cá nhân từ server.

## Bảo mật trước khi phát hành
- Thay `JWT_SECRET`, tắt demo mode cho sản phẩm thương mại, thêm refresh token/session management và lưu trữ phiên bảo mật.
- Không dùng local uploads ở production; dùng object storage, kiểm tra file và virus scanner.
- Thêm rate limiting, password reset, email verification, CORS production, CSRF nếu dùng cookie, logging/monitoring và backup.
- Không dùng dữ liệu người dùng để fine-tune khi chưa có cơ sở pháp lý/quyền riêng tư phù hợp.

## Tổ chức nhóm
Xem [`CONTRIBUTING.md`](CONTRIBUTING.md) và [`GITHUB_FIRST_PUSH.md`](docs/development/GITHUB_FIRST_PUSH.md). Chỉ merge vào `main` qua PR và review. Cấu trúc được cố ý giữ đơn giản, không tạo microservice và AI framework sớm.

## Hướng phát triển tiếp theo
1. Nhóm chạy và kiểm chứng environment Windows/Android.
2. Khóa CI + bổ sung file lock dependency và ghi nhận output test.
3. Hoàn thiện CRUD/edit thật cho Notes, course-link Documents, document viewer.
4. Hoàn thiện bảo mật và UX.
5. Hiệu chỉnh retrieval threshold bằng bộ câu hỏi Việt–Anh và theo dõi quota/chi phí Gemini.
