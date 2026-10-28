# AI Study Assistant – Foundation v0.1

> **Ứng dụng học tập AI cá nhân dành cho sinh viên.** Web + Android + iOS. Nhóm 3 người, kế hoạch 8 tuần. Chốt phong cách **Notebook Atelier** – thân thiện, gọn nhẹ, sắc màu ấm.

**Đây là Starter Codebase, chưa phải sản phẩm hoàn chỉnh.** Theo quyết định của chủ dự án: **Foundation First – AI Last**. Không có chức năng giảng viên.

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
| AI Tutor, RAG, Fine-tuning | **Chưa triển khai**, giao diện hiển thị trạng thái đúng |
| Android/iOS build kiểm chứng | **Chưa thể kiểm chứng trong môi trường tạo artifact** |
| PostgreSQL | Docker Compose + Alembic migration; kiểm thử cần máy có Docker |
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

PostgreSQL trong Docker được công bố tại `localhost:15432`; Backend và Alembic dùng cổng này theo mặc định. Có thể ghi đè bằng `DATABASE_URL` trong môi trường phát triển.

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
5. Khi nền tảng ổn định mới triển khai RAG, AI Tutor và Fine-tuning.
