# AI Study Assistant

AI Study Assistant là không gian học tập cá nhân cho sinh viên. Ứng dụng dùng tiếng Việt và giao diện **Notebook Atelier** trên Web, Android và iOS. Nhánh Foundation v0.2 tập trung vào học liệu, việc cần làm, luyện tập và tiến độ học. Phần AI Tutor được phát triển và đánh giá riêng trước khi bật cho người dùng.

## Chức năng hiện tại

| Nhóm | Chức năng |
| --- | --- |
| Tài khoản | Đăng ký, đăng nhập, khôi phục và thu hồi phiên. Chế độ xem thử có dữ liệu minh họa riêng. |
| Môn học và ghi chú | Tạo, sửa, xóa và tìm kiếm. Ghi chú có thể gắn môn học hoặc để độc lập. |
| Tài liệu | Tải lên, tìm kiếm, lọc theo môn và tải xuống PDF, DOCX, PPTX. Web xem PDF, Android/iOS dùng cơ chế chia sẻ tệp của thiết bị. Giới hạn mặc định 10 MB mỗi tệp. |
| Trang tổng quan | Tiếp tục tài liệu hoặc ghi chú đã mở gần nhất. Quản lý việc cần làm, ngày đến hạn và trạng thái hoàn thành. |
| Luyện tập | Quản lý bộ câu hỏi trắc nghiệm, làm và nộp bài, chấm điểm trên API, xem lại lời giải và luyện lại câu sai hoặc bỏ trống. |
| Tiến độ | Tổng hợp kết quả và lịch sử các lượt đã nộp, theo từng môn và toàn bộ tài khoản. |
| AI Tutor | Có engine và tuyến API tùy chọn để thử tích hợp. Ứng dụng và API khởi động mặc định vẫn hiển thị AI chưa khả dụng. |

Một luồng dùng thử là đăng ký, tạo môn, thêm tài liệu và ghi chú, tạo việc học rồi hoàn thành một lượt luyện tập. Tiến độ và lịch sử được lưu theo tài khoản. Khi bộ câu hỏi thay đổi, lượt luyện tập cũ vẫn được chấm và xem lại theo dữ liệu đã chụp lúc bắt đầu.

## Kiến trúc

| Thành phần | Vị trí và công nghệ |
| --- | --- |
| Ứng dụng | [`apps/student-app`](apps/student-app) · Expo Router, React Native, TypeScript, npm workspace |
| API | [`services/api`](services/api) · FastAPI, SQLAlchemy, Alembic |
| Cơ sở dữ liệu | [`infrastructure/docker-compose.yml`](infrastructure/docker-compose.yml) · PostgreSQL 17 |
| Thử nghiệm AI | [`ai-training`](ai-training) · Qwen, QLoRA, kiểm tra dữ liệu, đánh giá và checkpoint |
| Thiết kế và quyết định kỹ thuật | [`docs/design`](docs/design), [`docs/architecture`](docs/architecture) |
| CI | [`.github/workflows`](.github/workflows) · kiểm tra backend và TypeScript khi mở PR hoặc push vào `main` |

Expo gọi API REST dưới prefix `/api/v1`. API kiểm tra phiên và quyền sở hữu trước khi truy cập dữ liệu. PostgreSQL lưu tài khoản, học liệu, phiên đăng nhập và kết quả luyện tập. File tài liệu được lưu trong thư mục upload của API.

## Chạy cục bộ trên Windows

Cần **Node.js 22.13+**, npm, **Python 3.12** và Docker Desktop đang chạy. Để dùng Android Emulator, chuẩn bị Android Studio và mở một thiết bị ảo trước khi chạy Expo.

### 1. Khởi động PostgreSQL

Chạy từ thư mục gốc.

```powershell
docker compose -f infrastructure/docker-compose.yml up -d
docker compose -f infrastructure/docker-compose.yml ps
```

Compose ánh xạ PostgreSQL đến `127.0.0.1:15432`. Database và tài khoản trong Compose dành cho phát triển cục bộ.

### 2. Khởi động API

Trong terminal khác, chạy từ thư mục gốc. Khối cấu hình chỉ tạo `.env` khi tệp chưa tồn tại.

```powershell
Set-Location services/api
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt

if (-not (Test-Path .env)) {
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    $secretBytes = New-Object byte[] 32
    try { $rng.GetBytes($secretBytes) } finally { $rng.Dispose() }
    $secretValue = [Convert]::ToBase64String($secretBytes)
    $envTemplate = Get-Content .env.example -Raw
    $envTemplate.Replace(':5432/', ':15432/').Replace('CHANGE_ME_TO_A_LONG_RANDOM_SECRET', $secretValue) |
        Set-Content .env -Encoding ascii
}

.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Nếu đã có `services/api/.env`, kiểm tra `DATABASE_URL` trỏ đến database phát triển đúng cổng trước khi chạy migration. `JWT_SECRET` cần ít nhất 32 ký tự. Migration hiện tại là `0006_attempt_review`. Kiểm tra API qua [health](http://localhost:8000/api/v1/health) và [Swagger UI](http://localhost:8000/docs).

| Biến API | Công dụng |
| --- | --- |
| `DATABASE_URL` | DSN SQLAlchemy, dùng `postgresql+psycopg` cho PostgreSQL |
| `JWT_SECRET` | Khóa ký access token |
| `CORS_ORIGINS` | Danh sách origin Web, phân tách bằng dấu phẩy |
| `UPLOAD_DIR`, `MAX_UPLOAD_MB` | Thư mục tệp và giới hạn dung lượng |
| `ACCESS_TOKEN_TTL_SECONDS`, `SESSION_COOKIE_SAMESITE` | Thời hạn access token và chính sách cookie phiên |

### 3. Khởi động Expo

Trong terminal khác, chạy từ thư mục gốc.

```powershell
npm ci
if (-not (Test-Path apps/student-app/.env)) {
    Copy-Item apps/student-app/.env.example apps/student-app/.env
}
npm run web
```

Mở URL Metro in ra. Nếu Metro dùng cổng khác cổng đã cấu hình, thêm đúng origin vào `CORS_ORIGINS` rồi khởi động lại API.

| Nơi chạy | Cấu hình trong `apps/student-app/.env` |
| --- | --- |
| Web trên máy chạy API | `EXPO_PUBLIC_API_URL=http://localhost:8000/api/v1` |
| Android Emulator | `EXPO_PUBLIC_API_URL_ANDROID=http://10.0.2.2:8000/api/v1` |
| Android thật | `EXPO_PUBLIC_API_URL_ANDROID=http://<IP-LAN-máy-chạy-API>:8000/api/v1` |
| iPhone thật | `EXPO_PUBLIC_API_URL=http://<IP-LAN-máy-chạy-API>:8000/api/v1` |

Chạy `npm run android` để mở ứng dụng trên Android Emulator. Với thiết bị thật, kết nối cùng mạng với máy chạy API và khởi động lại Metro sau khi đổi URL. Dự án có script `npm run ios --workspace @study/student-app` cho môi trường macOS với iOS Simulator. Runtime iOS chưa được nghiệm thu.

## API và phiên đăng nhập

| Nghiệp vụ | Endpoint chính |
| --- | --- |
| Phiên và hồ sơ | `/auth/register`, `/auth/login`, `/auth/refresh`, `/auth/logout`, `/users/me` |
| Học liệu | `/courses`, `/notes`, `/documents`, `/documents/{id}/download` |
| Tiếp tục học và nhiệm vụ | `/last-opened`, `/study-tasks` |
| Luyện tập | `/quizzes`, `/quizzes/{id}/questions`, `/quizzes/{id}/attempts`, `/attempts/{id}/submit`, `/attempts/{id}/review` |
| Tiến độ | `/progress`, `/attempts` |
| Tutor tùy chọn | `/tutor/answer`, đăng ký khi truyền Tutor Engine vào `create_app` |

Các đường dẫn trong bảng đều có prefix `/api/v1`. Access token mặc định hết hạn sau 15 phút. Phiên refresh có vòng đời 30 ngày, token được luân chuyển và chỉ lưu hash phía server. Web dùng cookie HttpOnly, Secure. Native lưu refresh token bằng Expo SecureStore. API hỗ trợ thu hồi phiên khi đăng xuất và kiểm tra quyền sở hữu trên tài nguyên cá nhân.

## AI Tutor và thử nghiệm Qwen

Backend có các chế độ giải thích, gợi ý, sửa lỗi và luyện tập. Engine tùy chọn lấy ngữ cảnh từ ghi chú và đoạn trích DOCX/PPTX của người dùng, kiểm tra trích dẫn với nội dung nguồn và yêu cầu oracle cho Practice. Adapter LLM, truy xuất bằng embedding và đọc PDF cho Tutor chưa được nối vào ứng dụng mặc định. API health mặc định trả `ai_enabled: false`.

Thí nghiệm hiện tại tập trung vào **gợi ý vừa đủ** và **giúp người học phát hiện, sửa lỗi sai**.

- Base là `Qwen/Qwen3-4B-Instruct-2507` tại revision `cdbee75f17c01a7cc42f958dc650907174af0554`. Notebook dùng QLoRA NF4 trên một T4 với tối đa 8 bước trên gói dữ liệu hiện hành.
- Gói chuyên biệt ở ngoài Git gồm **37 train / 36 validation / 28 holdout**. Manifest ghi nguồn, checksum và trạng thái `READY_FOR_EXPERIMENT`. Kiểm duyệt nội dung bởi AI và kiểm tra bằng oracle được ghi riêng với phê duyệt của con người.
- Bộ chấm so sánh Base, Base + Tutor Prompt và fine-tuned + cùng Tutor Prompt. Checkpoint được chọn theo chất lượng validation. Holdout đánh giá adapter đã chọn. Chất lượng gia sư đo riêng với độ chính xác toán/Code và lỗi nghiêm trọng.
- Notebook hiện hành là [`qwen-tutor-specialized-kaggle.ipynb`](ai-training/qwen-tutor-specialized-kaggle.ipynb). Có thể gắn ZIP nguyên vẹn hoặc thư mục Kaggle đã giải nén có manifest và các nội dung khớp checksum. README không chứa dữ liệu, trọng số hay thông tin truy cập kho thí nghiệm.

Để kiểm tra, import notebook, gắn dataset và chạy `MODE = "PREFLIGHT"` với accelerator `None` và Internet bật. Khi bắt đầu thí nghiệm GPU, dùng Private Dataset checkpoint riêng với marker [`qwen-kaggle-store.txt`](ai-training/qwen-kaggle-store.txt) và cấp `KAGGLE_API_TOKEN` bằng Kaggle Secrets. `RESUME` giữ nguyên RUN_ID, dữ liệu và kho checkpoint. Hướng dẫn theo từng bước nằm trong notebook. Phiên bản notebook hiện hành đã kiểm tra preflight cục bộ bằng CPU. Huấn luyện và resume thực tế trên Kaggle chưa được nghiệm thu với pipeline chuyên biệt này.

## Kiểm thử

Chạy các lệnh sau từ thư mục gốc.

```powershell
npm run typecheck
node --test 'apps/student-app/tests/*.test.cjs'
python -B -X utf8 -m unittest discover -s ai-training -p 'test_*.py'

Push-Location services/api
.\.venv\Scripts\python.exe -m ruff check app tests --select E4,E7,E9,F
.\.venv\Scripts\python.exe -m pytest -q
Pop-Location
```

Test backend dùng SQLite trong bộ nhớ. Để kiểm tra thêm trên PostgreSQL, tạo database thử riêng, chạy Alembic và thực hiện luồng đăng ký, tạo học liệu, luyện tập, xem tiến độ. Dùng hai tài khoản thử để xác minh mỗi tài khoản chỉ thấy dữ liệu của mình. Môi trường Web và Android Expo Go đã có các lượt kiểm thử chức năng trước đây. Bản build native phát hành và runtime iOS cần kiểm thử riêng.

## Quản lý dữ liệu và đóng góp

Giữ `.env`, uploads, database cục bộ, dataset thật, adapter, checkpoint và báo cáo thí nghiệm ngoài Git. Chỉ đưa dữ liệu minh họa và benchmark có sẵn trong allowlist của `ai-training` vào repository. Thư mục upload hiện dành cho phát triển cục bộ. Triển khai công khai cần cấu hình HTTPS, lưu trữ riêng, giám sát và kiểm soát tải tệp phù hợp.

`main` là nhánh ổn định. Nhánh phát triển hiện tại là `feature/foundation-v0.2`. Xem [quy trình đóng góp](CONTRIBUTING.md) khi mở pull request.
