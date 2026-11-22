# AI Study Assistant

AI Study Assistant là trợ lý học tập dành cho sinh viên, giúp tổ chức môn học, ghi chú, tài liệu và các hoạt động ôn tập trong một không gian cá nhân. Dự án kết hợp nền tảng học tập thông thường với hạ tầng NLP, LLM và Retrieval-Augmented Generation (RAG) để chuẩn bị cho các chức năng hỏi đáp, giải thích và tóm tắt dựa trên tài liệu của người học.

Đây là đồ án đang phát triển, **chưa phải sản phẩm production**. MVP không phụ thuộc AI đã hoàn thành nghiệm thu; provider AI thật và UI/UX cuối cùng vẫn đang được đánh giá.

## Mục lục

- [Trạng thái dự án](#trạng-thái-dự-án)
- [Công nghệ sử dụng](#công-nghệ-sử-dụng)
- [Chức năng](#chức-năng)
- [Kiến trúc hệ thống](#kiến-trúc-hệ-thống)
- [Cấu trúc thư mục](#cấu-trúc-thư-mục)
- [Yêu cầu môi trường](#yêu-cầu-môi-trường)
- [Cài đặt từ đầu trên Windows](#cài-đặt-từ-đầu-trên-windows)
- [Hướng dẫn sử dụng](#hướng-dẫn-sử-dụng)
- [AI Tutor và RAG](#ai-tutor-và-rag)
- [Database và migrations](#database-và-migrations)
- [Kiểm thử](#kiểm-thử)
- [Xử lý lỗi thường gặp](#xử-lý-lỗi-thường-gặp)
- [Quy trình làm việc nhóm và Git](#quy-trình-làm-việc-nhóm-và-git)
- [Roadmap](#roadmap)

## Trạng thái dự án

MVP Foundation và Core Learning đã được nghiệm thu:

- Backend: 117/117 tests PASS.
- Frontend: 89/89 tests PASS.
- TypeScript và Ruff quality gate: PASS.
- Expo Doctor: 21/21 PASS; Web Export: PASS.
- PostgreSQL chính: 17.11, pgvector 0.8.7, Alembic revision `0004_core_learning`.
- PostgreSQL migration, API E2E và Browser E2E: PASS.
- Authentication, ownership và cách ly dữ liệu giữa tài khoản đã được kiểm thử.
- Quiz, Flashcard, Learning Progress và Dashboard sử dụng dữ liệu thật trên server.
- Không còn lỗi P0/P1 đã biết trong phạm vi MVP không phụ thuộc AI.

AI provider thật chưa được cấu hình hoặc nghiệm thu. Định hướng: chỉ dùng mô hình local (có thể fine-tune), không gọi API AI bên ngoài. Chi tiết kiểm thử gần nhất nằm trong [VALIDATION_REPORT.md](VALIDATION_REPORT.md).

Thành viên nhận phần AI: đọc [AI_ROADMAP.md](AI_ROADMAP.md).

## Công nghệ sử dụng

| Nhóm | Công nghệ thực tế |
|---|---|
| Frontend | Expo SDK 57, React 19, React Native 0.86, TypeScript 6, Expo Router, React Native Web |
| Backend | FastAPI, Uvicorn, SQLAlchemy 2, Pydantic Settings, Alembic |
| Database | PostgreSQL 17, pgvector 0.8.7, Psycopg 3 |
| Authentication | JWT access token với PyJWT, Argon2 password hashing, ownership theo người dùng |
| Document Processing | `pypdf`, `python-docx`, multipart upload, chunking nội dung |
| AI Infrastructure | Google Gen AI SDK, embeddings 768 chiều, pgvector, semantic retrieval, RAG, citation và conversation history |
| Testing | Pytest, HTTPX/TestClient, Node.js test runner, TypeScript typecheck |
| Dev Tools | Docker Compose, Ruff, Expo Doctor, GitHub Actions, PowerShell |

Kiến trúc hiện tại là **modular monolith**: một ứng dụng Expo, một FastAPI service và một PostgreSQL database. Dự án chưa tách microservices.

## Chức năng

### 1. Authentication và User Profile — đã hoàn thành

- Đăng ký, đăng nhập và lấy thông tin người dùng hiện tại.
- Password được hash bằng Argon2; API bảo vệ bằng JWT access token.
- Dữ liệu Courses, Notes, Documents, Quiz, Flashcard và lịch sử học được giới hạn theo owner.
- Web lưu phiên trong `sessionStorage`; thiết bị native dùng Expo SecureStore.
- Chưa có refresh token, email verification, password reset hoặc quản trị tài khoản production.
- Các mục cài đặt hồ sơ như mục tiêu học tập, thông báo, theme và quyền riêng tư hiện mới là khung giao diện.

### 2. Courses — đã hoàn thành

- Tạo, xem, sửa và xóa môn học cá nhân.
- Môn học có thể liên kết với ghi chú, tài liệu, quiz và bộ flashcard.
- Người dùng không thể truy cập môn học của tài khoản khác.

### 3. Notes — đã hoàn thành

- Tạo, xem, sửa và xóa ghi chú.
- Ghi chú có thể gắn với một môn học hoặc để độc lập.
- Nội dung được lưu trên PostgreSQL theo tài khoản.

### 4. Documents — nền tảng đã hoàn thành

- Upload, liệt kê, tải xuống, mở và xóa tài liệu theo tài khoản.
- Hỗ trợ định dạng `.pdf`, `.docx` và `.pptx`, giới hạn mặc định 10 MB.
- PDF có text và DOCX được trích xuất, chia thành chunks và lưu metadata trang/vị trí khi có.
- PDF scan chỉ chứa ảnh chưa có OCR nên có thể không trích xuất được text.
- PPTX hiện **chỉ hỗ trợ upload/lưu trữ**, chưa extraction/chunking.
- Có endpoint lập chỉ mục embedding thủ công; upload không tự gửi tài liệu tới AI khi `AI_AUTO_INDEX=false`.

### 5. Quiz — đã hoàn thành

- Tạo/sửa/xóa quiz thủ công, gắn môn học tùy chọn.
- Thêm/sửa/xóa câu hỏi và nhiều lựa chọn, xác định một đáp án đúng.
- Backend chấm điểm, lưu attempt, đáp án snapshot và lời giải thích.
- Xem kết quả ngay sau khi nộp và lịch sử trong Learning Progress.
- **Chưa có AI tự sinh quiz từ tài liệu.**

### 6. Flashcard — đã hoàn thành

- Tạo/sửa/xóa bộ thẻ và từng card, gắn môn học tùy chọn.
- Lật mặt trước/mặt sau và đánh dấu thẻ đã nhớ.
- Trạng thái học được lưu theo tài khoản và còn nguyên sau khi đăng nhập lại.
- **Chưa có AI tự sinh flashcard từ tài liệu.**

### 7. Learning Progress — đã hoàn thành

- Tổng hợp số lượt làm quiz, điểm trung bình và tỷ lệ đúng.
- Tổng hợp số flashcard đã học, đã nhớ và chưa nhớ.
- Hiển thị tiến độ theo môn học và lịch sử quiz gần đây.
- Dữ liệu được tính từ Quiz Attempts và Flashcard Learning State, không lưu aggregate trùng lặp.

### 8. Dashboard — đã hoàn thành

- Hiển thị số Courses, Documents, Quiz và Flashcard Decks của người đang đăng nhập.
- Hiển thị môn học gần đây và liên kết nhanh tới các màn hình học tập.
- Không sử dụng số liệu mock khi chạy ở chế độ đăng nhập thật.

### 9. AI Tutor và RAG — có hạ tầng, chưa nghiệm thu provider thật

- Source đã có conversation history, message, citation, document summary, indexing và semantic retrieval.
- UI cho phép chọn phạm vi Course/Document và xem lịch sử hội thoại.
- Khi chưa có AI key, health trả `ai_status=not_configured`; các chức năng MVP thông thường vẫn hoạt động.
- Chất lượng câu trả lời, quota, latency và model thực tế chưa được kiểm thử với provider thật.

## Kiến trúc hệ thống

```mermaid
flowchart LR
    U[Web / Android / iOS] --> F[Expo + React Native]
    F -->|REST + JWT| A[FastAPI modular monolith]
    A --> P[(PostgreSQL 17)]
    P --> V[pgvector]
    A --> S[Local document storage]
    A -. khi được cấu hình .-> L[AI provider]
```

- **Frontend:** điều hướng bằng Expo Router, gọi REST API và quản lý phiên người dùng.
- **FastAPI:** xác thực, ownership, nghiệp vụ Courses/Notes/Documents/Quiz/Flashcard/Progress và orchestration AI.
- **PostgreSQL:** lưu dữ liệu nghiệp vụ, chunks, conversations, citations và vector embeddings.
- **Document/RAG flow:** upload → kiểm tra định dạng → lưu file → trích xuất PDF/DOCX → chunk → lập chỉ mục embedding khi người dùng yêu cầu → semantic retrieval → tạo context → AI trả lời/tóm tắt kèm nguồn.
- **AI provider:** là thành phần tùy chọn; chưa được chọn và nghiệm thu chính thức.

## Cấu trúc thư mục

```text
ai-study-assistant/
├─ apps/student-app/             # Expo app: Web, Android, iOS
│  ├─ app/                       # Routes/screens của Expo Router
│  ├─ src/                       # API clients, auth, components, theme
│  └─ tests/                     # Frontend API-client/unit tests
├─ services/api/                 # FastAPI service
│  ├─ app/api/                   # REST routes
│  ├─ app/core/                  # Config, database, security
│  ├─ app/models/                # SQLAlchemy models
│  ├─ app/services/              # Document processing, indexing, RAG
│  ├─ migrations/versions/       # Alembic migrations 0001–0004
│  └─ tests/                     # Backend tests
├─ infrastructure/               # Docker Compose PostgreSQL + pgvector
├─ docs/                         # Architecture, design và setup Windows
├─ .github/                      # CI workflows và templates
├─ package.json                  # npm workspace và root scripts
├─ CONTRIBUTING.md               # Quy trình làm việc nhóm
└─ VALIDATION_REPORT.md          # Bằng chứng nghiệm thu gần nhất
```

## Yêu cầu môi trường

Dành cho Windows 10/11:

- Git.
- Node.js **22.13+** và npm.
- Python **3.12**.
- Docker Desktop với Linux containers/WSL2.
- VS Code (tùy chọn).
- Android Studio + Android SDK/Emulator nếu kiểm thử Android.

Kiểm tra nhanh:

```powershell
git --version
node --version
npm --version
py -3.12 --version
docker info
```

Windows không có iOS Simulator native. Kiểm thử iOS cần thiết bị thật/bản build phù hợp hoặc máy Mac.

## Cài đặt từ đầu trên Windows

### 1. Clone repository

```powershell
git clone https://github.com/dungnguyen052/ai-study-assistant.git
cd ai-study-assistant
git switch feature/huy-foundation
```

Khi nhánh đã được merge, dùng nhánh ổn định do nhóm công bố thay vì lệnh `git switch` trên.

### 2. Cài dependencies frontend

Chạy tại thư mục root:

```powershell
npm install
```

### 3. Tạo Python virtual environment và cài backend

```powershell
cd services/api
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

`requirements-dev.txt` đã bao gồm dependencies runtime và công cụ test/lint.

### 4. Tạo file cấu hình mà không ghi đè file hiện có

Trong `services/api`:

```powershell
if (-not (Test-Path .env)) {
    Copy-Item .env.example .env
} else {
    Write-Host 'services/api/.env đã tồn tại; không ghi đè.'
}
```

Mở `services/api/.env` và thay `JWT_SECRET` placeholder bằng chuỗi ngẫu nhiên dài. Không commit file này. `GEMINI_API_KEY` có thể để trống khi chạy MVP cơ bản.

Tạo cấu hình frontend từ thư mục root:

```powershell
cd ../..
if (-not (Test-Path apps/student-app/.env)) {
    Copy-Item apps/student-app/.env.example apps/student-app/.env
} else {
    Write-Host 'apps/student-app/.env đã tồn tại; không ghi đè.'
}
```

Web mặc định dùng `EXPO_PUBLIC_API_URL=http://localhost:8000/api/v1`. Đây là URL công khai cho client, không đặt secrets trong biến `EXPO_PUBLIC_*`.

### 5. Chuẩn bị external Docker volume

Compose dùng external volume `infrastructure_study_db_pgvector_v2`, vì vậy Docker **không tự tạo volume này**.

Kiểm tra trước:

```powershell
docker volume inspect infrastructure_study_db_pgvector_v2
```

Chỉ trên máy mới, khi lệnh trên báo volume chưa tồn tại:

```powershell
docker volume create infrastructure_study_db_pgvector_v2
```

Nếu máy đã có database/dữ liệu, không xóa, reset hoặc tạo volume thay thế. Xác minh đúng volume và backup trước khi nâng cấp.

### 6. Khởi động PostgreSQL

Tại thư mục root:

```powershell
docker compose -f infrastructure/docker-compose.yml up -d db
docker compose -f infrastructure/docker-compose.yml ps
```

PostgreSQL được publish tại `127.0.0.1:15432`. Chờ trạng thái database chuyển sang `healthy` trước khi chạy migration/backend.

### 7. Chạy migrations

```powershell
cd services/api
.\.venv\Scripts\python.exe -m alembic current
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic current
```

Máy mới sẽ tạo schema tới revision hiện tại `0004_core_learning`. Với database đã có dữ liệu, phải backup và review migration trước; không reset database để xử lý lỗi migration.

### 8. Khởi động FastAPI

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Kiểm tra:

- Health: <http://localhost:8000/api/v1/health>
- Swagger/OpenAPI: <http://localhost:8000/docs>

Khi chưa cấu hình AI, health vẫn phải trả `status=ok` và `ai_status=not_configured`.

### 9. Khởi động Expo Web

Mở terminal PowerShell khác tại thư mục root:

```powershell
npm run web
```

Mở URL Expo hiển thị, thường là <http://localhost:8081>.

### 10. Android Emulator

Mở Emulator trước, đổi `EXPO_PUBLIC_API_URL` trong `apps/student-app/.env` thành:

```dotenv
EXPO_PUBLIC_API_URL=http://10.0.2.2:8000/api/v1
```

Sau đó khởi động lại Metro:

```powershell
npm run android
```

Điện thoại thật phải dùng IP LAN của máy chạy Backend và cấu hình firewall phù hợp; không dùng `localhost` của điện thoại.

Xem thêm [hướng dẫn Windows chi tiết](docs/development/WINDOWS_SETUP.md).

## Hướng dẫn sử dụng

1. Mở ứng dụng và chọn **Đăng nhập / tạo tài khoản**.
2. Chuyển sang **Đăng ký**, nhập email, tên và mật khẩu; sau đó đăng nhập.
3. Vào **Môn học**, chọn **+ Thêm môn học**, nhập thông tin và lưu.
4. Vào **Ghi chú**, tạo ghi chú mới; chọn môn học nếu muốn liên kết.
5. Vào **Tài liệu**, chọn file PDF/DOCX/PPTX, chọn môn học và upload. Dùng chức năng mở/tải xuống/xóa theo nhu cầu.
6. Vào **Luyện tập**, chọn **Tạo quiz**, mở quiz và chọn **Thêm câu hỏi**. Nhập các đáp án và đánh dấu đáp án đúng.
7. Chọn đáp án cho từng câu, nhấn **Nộp bài**, xem điểm, đáp án đúng và lời giải thích.
8. Vào **Flashcard**, chọn **Tạo bộ thẻ**, mở bộ thẻ và chọn **Thêm thẻ** để nhập mặt trước/mặt sau.
9. Chọn **Lật thẻ**, sau đó **Đánh dấu đã nhớ** hoặc thay đổi trạng thái khi cần.
10. Vào **Tiến độ** để xem thống kê quiz, flashcard và tiến độ theo môn học.
11. Về **Trang chủ** để xem Dashboard và các số liệu tổng quan.
12. Vào **Hồ sơ**, chọn **Đăng xuất**, đăng nhập lại và kiểm tra dữ liệu vẫn được lưu.

Chế độ xem trước khi chưa đăng nhập chỉ minh họa giao diện. Dữ liệu học tập thật chỉ được tải và lưu sau khi đăng nhập.

## AI Tutor và RAG

Hạ tầng hiện có hỗ trợ:

- Trích xuất và chunk tài liệu PDF/DOCX.
- Tạo embedding cho từng chunk.
- Lưu vector trong pgvector.
- Semantic retrieval theo Course hoặc Document.
- Tạo context RAG có metadata nguồn/trang.
- Lưu conversation history, messages và citations.
- Hỏi đáp, giải thích và tóm tắt theo source scope trong code hiện tại.

Trạng thái quan trọng:

- Provider thật chưa được cấu hình hoặc kiểm thử trong nghiệm thu MVP.
- Không cần Gemini API key để dùng Authentication, Courses, Notes, Documents, Quiz, Flashcard, Progress và Dashboard.
- `AI_AUTO_INDEX=false` là mặc định; upload không tự động gửi nội dung tài liệu tới provider.
- Nếu sau này dùng Gemini và người dùng chọn **Lập chỉ mục AI**, nội dung chunks có thể được gửi tới dịch vụ bên ngoài để tạo embedding.
- Chỉ đặt `AI_CONNECTION_VERIFIED=true` sau khi nhóm đã kiểm thử kết nối thật.
- Không đưa API key vào frontend hoặc biến `EXPO_PUBLIC_*`.

Định hướng: chỉ dùng mô hình local (có thể fine-tune), không gọi API AI bên ngoài (ADR-008). Kế hoạch chi tiết: [AI_ROADMAP.md](AI_ROADMAP.md).

## Database và migrations

- Database: PostgreSQL 17 + pgvector 0.8.7.
- Migration tool: Alembic.
- Revision source hiện tại: `0004_core_learning`.
- Migrations không tự chạy khi container khởi động.

Kiểm tra và nâng cấp:

```powershell
cd services/api
.\.venv\Scripts\python.exe -m alembic current
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic current
```

### Máy mới

Tạo external volume trước, khởi động PostgreSQL rỗng rồi chạy `alembic upgrade head`.

### Máy đã có dữ liệu

1. Xác nhận đúng container, database và volume.
2. Dừng các writer trong maintenance window.
3. Tạo backup PostgreSQL custom-format ở ngoài repository và xác minh archive/checksum.
4. Chạy `alembic current`, review migration cần áp dụng, rồi mới chạy upgrade.
5. So sánh revision, schema và counts trước/sau; chạy smoke test API.

Không dùng downgrade/reset/xóa volume như cách xử lý lỗi thông thường. Nếu migration thất bại, dừng writer, ghi nhận revision và nhờ người phụ trách database đánh giá trước khi restore hoặc sửa tiếp.

## Kiểm thử

Không cần AI key hoặc dữ liệu người dùng thật để chạy các test hiện tại.

### Backend

```powershell
cd services/api
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check app tests --select E4,E7,E9,F
.\.venv\Scripts\python.exe -m compileall -q app
```

### Frontend

Chạy tại root:

```powershell
npm test
npm run typecheck
npm run doctor
```

### Web Export

```powershell
cd apps/student-app
npx expo export --platform web --output-dir dist
```

Kết quả nghiệm thu gần nhất:

- Backend: 117/117 tests PASS.
- Frontend: 89/89 tests PASS.
- TypeScript, Ruff và Python compile: PASS.
- Expo Doctor: 21/21 PASS.
- Web Export, PostgreSQL migration, API E2E và Browser E2E: PASS.
- Android/iOS runtime trên thiết bị/emulator và AI provider thật: **chưa được nghiệm thu**.

## Xử lý lỗi thường gặp

### Docker Desktop chưa chạy

Mở Docker Desktop, chờ Engine hoạt động rồi chạy `docker info` và `docker ps`.

### External volume chưa tồn tại

Chỉ trên máy mới, chạy:

```powershell
docker volume create infrastructure_study_db_pgvector_v2
```

Không tạo volume mới nếu máy đã có dữ liệu nhưng đang dùng sai Docker context hoặc Docker Desktop chưa khởi động.

### PostgreSQL connection refused

- Kiểm tra `docker compose -f infrastructure/docker-compose.yml ps`.
- Chờ healthcheck hoàn tất.
- Xác nhận Backend dùng host `127.0.0.1`, port `15432`.
- Kiểm tra cổng không bị ứng dụng khác chiếm.

### Database chưa được migrate

```powershell
cd services/api
.\.venv\Scripts\python.exe -m alembic current
.\.venv\Scripts\python.exe -m alembic upgrade head
```

Backup trước nếu database đã có dữ liệu.

### JWT secret chưa cấu hình

Tạo `services/api/.env` từ file mẫu nếu chưa có và thay `JWT_SECRET` placeholder. Production mode từ chối secret mặc định.

### Backend không khởi động

- Đảm bảo đang dùng Python 3.12 và đúng `.venv`.
- Cài `requirements-dev.txt`.
- Kiểm tra PostgreSQL healthy và migration hiện tại.
- Xem lỗi đầu tiên trong terminal thay vì xóa database/cache.

### Frontend không kết nối API

- Web: dùng `http://localhost:8000/api/v1`.
- Android Emulator: dùng `http://10.0.2.2:8000/api/v1`.
- Điện thoại thật: dùng IP LAN của máy chạy API.
- Khởi động lại Metro sau khi đổi `.env`.

### CORS

Thêm đúng origin của Expo Web vào `CORS_ORIGINS` ở Backend rồi khởi động lại API. Backend hiện hỗ trợ `GET`, `POST`, `PUT`, `PATCH` và `DELETE`.

### AI chưa cấu hình

`ai_status=not_configured` là trạng thái hợp lệ. MVP cơ bản vẫn hoạt động; không cần thêm key nếu chưa kiểm thử provider.

### PDF scan không có text

Project chưa có OCR. Hãy dùng PDF có text layer hoặc chuyển nội dung sang DOCX/PDF có thể chọn text.

### PPTX không được extraction

PPTX chỉ được upload/lưu trữ ở phiên bản hiện tại. Đây là giới hạn đã biết, không phải lỗi migration.

## Quy trình làm việc nhóm và Git

Nhánh làm việc hiện tại: `feature/huy-foundation`.

Quy trình khuyến nghị:

1. Tạo/chọn Issue và xác định phạm vi.
2. Làm việc trên feature branch, không push trực tiếp vào `main`.
3. Chạy test/typecheck liên quan.
4. Kiểm tra `git status` và `git diff --check`.
5. Chỉ `git add` các file thuộc phạm vi.
6. Commit theo dạng `feat(scope): ...`, `fix(scope): ...`, `test(scope): ...` hoặc `docs: ...`.
7. Push branch và mở Pull Request để thành viên khác review.

Không commit:

- `.env`, API keys, tokens hoặc credentials.
- Database dumps/backups và database files.
- Uploads/tài liệu người dùng.
- Model weights hoặc dữ liệu training không được phê duyệt.
- Cache, build artifacts và logs.

Xem quy trình chi tiết tại [CONTRIBUTING.md](CONTRIBUTING.md).

## Roadmap

### Hoàn thành

- Foundation: authentication, Courses, Notes và Documents.
- Document processing cho PDF/DOCX và hạ tầng pgvector/RAG.
- Core Learning: Quiz, Flashcard, Progress và Dashboard.
- Migration `0004_core_learning` trên database chính.
- Backend/Frontend/PostgreSQL/API/Browser MVP verification.

### Tiếp theo

Chi tiết từng giai đoạn AI: [AI_ROADMAP.md](AI_ROADMAP.md).

- Merge `feature/huy-foundation` vào `main` và duyệt ADR-008 (chỉ dùng model local).
- Xây bộ đánh giá (golden set + script eval) và đo baseline.
- Thêm `LocalProvider` (Ollama/llama.cpp), so sánh các model local.
- Cải thiện RAG: hybrid search, reranker, tinh chỉnh chunking.
- Xây dựng AI generation cho Quiz/Flashcard (sinh viên duyệt trước khi lưu).
- Fine-tune QLoRA chỉ khi số liệu eval cho thấy cần.
- Hoàn thiện UI/UX sau khi luồng AI ổn định.
- Kiểm thử runtime Android/iOS và nghiệm thu sản phẩm cuối.

---

Tài liệu bổ sung:

- [Windows Setup](docs/development/WINDOWS_SETUP.md)
- [Contribution Guide](CONTRIBUTING.md)
- [Validation Report](VALIDATION_REPORT.md)
- [Architecture Decisions](docs/architecture/)
- [AI Roadmap & Handoff](AI_ROADMAP.md)
