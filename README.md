# AI Study Assistant

AI Study Assistant là không gian học tập cá nhân cho sinh viên. Ứng dụng dùng tiếng Việt và giao diện **Notebook Atelier** trên Web, Android và iOS. Nền tảng gồm học liệu, việc cần làm, luyện tập và tiến độ học. **Gia sư AI** dùng `Qwen3-4B-Instruct-2507` kèm adapter QLoRA do nhóm tự huấn luyện, chạy trên máy bằng llama.cpp, không gọi API AI bên ngoài. Tutor tắt mặc định và chỉ bật khi cấu hình đủ server model.

## Chức năng hiện tại

| Nhóm | Chức năng |
| --- | --- |
| Tài khoản | Đăng ký, đăng nhập, khôi phục và thu hồi phiên. Chế độ xem thử có dữ liệu minh họa riêng. |
| Môn học và ghi chú | Tạo, sửa, xóa và tìm kiếm. Ghi chú có thể gắn môn học hoặc để độc lập. |
| Tài liệu | Tải lên, tìm kiếm, lọc theo môn và tải xuống PDF, DOCX, PPTX. Web xem PDF, Android/iOS dùng cơ chế chia sẻ tệp của thiết bị. Giới hạn mặc định 10 MB mỗi tệp. |
| Trang tổng quan | Tiếp tục tài liệu hoặc ghi chú đã mở gần nhất. Quản lý việc cần làm, ngày đến hạn và trạng thái hoàn thành. |
| Luyện tập | Quản lý bộ câu hỏi trắc nghiệm, làm và nộp bài, chấm điểm trên API, xem lại lời giải và luyện lại câu sai hoặc bỏ trống. |
| Tiến độ | Tổng hợp kết quả và lịch sử các lượt đã nộp, theo từng môn và toàn bộ tài khoản. |
| Gia sư AI | Bốn chế độ: giải thích từng bước, gợi ý, sửa bài (chỉ bước sai đầu tiên), tạo phương án trắc nghiệm từ câu hỏi có sẵn rồi lưu vào bộ câu hỏi. Có thể trả lời bằng trích dẫn nguyên văn từ ghi chú hoặc tài liệu DOCX/PPTX của chính người dùng, và từ chối khi nguồn không đủ. Tắt mặc định, xem [Chạy Gia sư AI](#chạy-gia-sư-ai-trên-máy). |

Một luồng dùng thử là đăng ký, tạo môn, thêm tài liệu và ghi chú, tạo việc học rồi hoàn thành một lượt luyện tập. Tiến độ và lịch sử được lưu theo tài khoản. Khi bộ câu hỏi thay đổi, lượt luyện tập cũ vẫn được chấm và xem lại theo dữ liệu đã chụp lúc bắt đầu.

## Kiến trúc

| Thành phần | Vị trí và công nghệ |
| --- | --- |
| Ứng dụng | [`apps/student-app`](apps/student-app) · Expo Router, React Native, TypeScript, npm workspace |
| API | [`services/api`](services/api) · FastAPI, SQLAlchemy, Alembic |
| Cơ sở dữ liệu | [`infrastructure/docker-compose.yml`](infrastructure/docker-compose.yml) · PostgreSQL 17 |
| Dữ liệu và huấn luyện AI | [`ai-training`](ai-training) · sinh/kiểm tra dữ liệu tiếng Việt, QLoRA trên Kaggle, đánh giá theo định dạng runtime |
| Chạy model | llama.cpp server chỉ ở `127.0.0.1`, khởi động bằng [`scripts/run_tutor_model.ps1`](scripts/run_tutor_model.ps1) |
| Thiết kế và quyết định kỹ thuật | [`docs/design`](docs/design), [`docs/architecture`](docs/architecture) |
| CI | [`.github/workflows`](.github/workflows) · kiểm tra backend và TypeScript khi mở PR hoặc push vào `main` |

Expo gọi API REST dưới prefix `/api/v1`. API kiểm tra phiên và quyền sở hữu trước khi truy cập dữ liệu. PostgreSQL lưu tài khoản, học liệu, phiên đăng nhập và kết quả luyện tập. File tài liệu được lưu trong thư mục upload của API. Khi bật Tutor, API lấy ngữ cảnh từ học liệu của chính người dùng, gửi prompt tới server model trên cùng máy, rồi kiểm tra đầu ra (trích dẫn có thật trong nguồn, JSON trắc nghiệm khớp đáp án) trước khi trả về.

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

Nếu đã có `services/api/.env`, kiểm tra `DATABASE_URL` trỏ đến database phát triển đúng cổng trước khi chạy migration. Nên dùng `127.0.0.1` thay cho `localhost` trong `DATABASE_URL`: trên Windows, `localhost` có thể thử IPv6 trước và làm kết nối database đầu tiên treo lâu. Nếu chỉ thử trên máy này hoặc Android Emulator, chạy API với `--host 127.0.0.1`; chỉ dùng `0.0.0.0` khi thử trên điện thoại thật cùng mạng. `JWT_SECRET` cần ít nhất 32 ký tự. Migration hiện tại là `0006_attempt_review`. Kiểm tra API qua [health](http://localhost:8000/api/v1/health) và [Swagger UI](http://localhost:8000/docs).

| Biến API | Công dụng |
| --- | --- |
| `DATABASE_URL` | DSN SQLAlchemy, dùng `postgresql+psycopg` cho PostgreSQL |
| `JWT_SECRET` | Khóa ký access token |
| `CORS_ORIGINS` | Danh sách origin Web, phân tách bằng dấu phẩy |
| `UPLOAD_DIR`, `MAX_UPLOAD_MB` | Thư mục tệp và giới hạn dung lượng |
| `ACCESS_TOKEN_TTL_SECONDS`, `SESSION_COOKIE_SAMESITE` | Thời hạn access token và chính sách cookie phiên |
| `TUTOR_ENABLED`, `TUTOR_LLM_URL`, `TUTOR_LLM_API_KEY`, `TUTOR_SELECTION_PATH` | Bật Gia sư AI, địa chỉ server model (chỉ chấp nhận `127.0.0.1`/`localhost`), khóa nội bộ và tệp chọn adapter. Xem mục Gia sư AI |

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
| Gia sư AI | `/tutor/answer`, chỉ có khi `TUTOR_ENABLED=true`. `/health` trả `ai_enabled` cho biết Tutor đang bật hay không |

Các đường dẫn trong bảng đều có prefix `/api/v1`. Access token mặc định hết hạn sau 15 phút. Phiên refresh có vòng đời 30 ngày, token được luân chuyển và chỉ lưu hash phía server. Web dùng cookie HttpOnly, Secure. Native lưu refresh token bằng Expo SecureStore. API hỗ trợ thu hồi phiên khi đăng xuất và kiểm tra quyền sở hữu trên tài nguyên cá nhân.

## Gia sư AI

### Cách hoạt động

```
Expo (màn Gia sư AI) → FastAPI /api/v1/tutor/answer
    JWT + quyền sở hữu → lấy ngữ cảnh từ ghi chú/tài liệu của chính người dùng
    → llama.cpp server (127.0.0.1): Qwen3-4B Q4_K_M + LoRA của nhóm
    → kiểm tra đầu ra (trích dẫn có thật trong nguồn, JSON trắc nghiệm khớp đáp án) → trả về
```

- **Giải thích / Sửa bài:** model trả lời tự do bằng tiếng Việt. Sửa bài cần bài làm của người học.
- **Có học liệu:** chỉ trả **trích dẫn nguyên văn** đã đối chiếu với nguồn; không đủ dữ kiện thì báo rõ thay vì đoán. Tài liệu hỗ trợ DOCX/PPTX, chưa hỗ trợ PDF.
- **Luyện tập:** chọn một câu có lời giải trong bộ câu hỏi của chính người dùng; model tạo phương án mới, backend kiểm tra đúng một phương án trùng đáp án trước khi cho lưu.
- **Gợi ý:** luôn trả một gợi ý an toàn cố định, không gọi model (để không lộ đáp án).
- Một server phục vụ cả model gốc và adapter (bật/tắt LoRA theo từng request). Adapter lỗi thì tự quay về model gốc; server model tắt thì API trả 503, các chức năng khác không ảnh hưởng.

### Chạy Gia sư AI trên máy

Cần GPU NVIDIA khoảng 4 GB VRAM (đã thử trên RTX 3050 Laptop). Các tệp lớn đặt ngoài repo, ví dụ `D:\AIStudy_Artifacts`:

| Tệp | Nguồn |
| --- | --- |
| `tools\llama.cpp\` | giải nén `llama-b12833-bin-win-cuda-13.5-x64.zip` và `cudart-llama-bin-win-cuda-13.5-x64.zip` từ [ggml-org/llama.cpp b12833](https://github.com/ggml-org/llama.cpp/releases/tag/b12833) |
| `models\gguf\Qwen_Qwen3-4B-Instruct-2507-Q4_K_M.gguf` | [bartowski/Qwen_Qwen3-4B-Instruct-2507-GGUF](https://huggingface.co/bartowski/Qwen_Qwen3-4B-Instruct-2507-GGUF) (SHA-256 `2fde00ce…4464e`) |
| `models\gguf\qwen-vi-full-lora-f16.gguf` | adapter của nhóm, chuyển bằng `convert_lora_to_gguf.py` của llama.cpp |
| `models\adapters\<RUN_ID>\` | adapter gốc tải từ Kaggle (`adapter_config.json`, `adapter_model.safetensors`, `training-manifest.json`) |
| `models\tutor-selection.json` | tệp chọn adapter, do `vi_runtime_eval.py --selection-out` ghi khi adapter đạt ngưỡng |

1. Tạo một chuỗi ngẫu nhiên làm API key nội bộ, lưu ngoài repo (ví dụ `D:\AIStudy_Artifacts\secrets\tutor-llm-api-key.txt`).
2. Bật server model (để cửa sổ này mở):

   ```powershell
   $env:TUTOR_LLM_API_KEY = (Get-Content -Raw "D:\AIStudy_Artifacts\secrets\tutor-llm-api-key.txt").Trim()
   powershell -ExecutionPolicy Bypass -File scripts\run_tutor_model.ps1
   ```

3. Thêm vào `services/api/.env` rồi khởi động lại API:

   ```
   TUTOR_ENABLED=true
   TUTOR_LLM_URL=http://127.0.0.1:8085
   TUTOR_LLM_API_KEY=<cùng chuỗi ở bước 1>
   TUTOR_SELECTION_PATH=D:/AIStudy_Artifacts/models/tutor-selection.json
   ```

4. Mở [health](http://localhost:8000/api/v1/health), cần thấy `"ai_enabled": true`. Trong ứng dụng, chọn mục **Gia sư AI ✦**.

Thiếu `TUTOR_SELECTION_PATH` hoặc tệp không khớp `training-manifest.json` thì Tutor dùng model gốc. Server model chỉ nghe `127.0.0.1` và từ chối request không có API key.

### Dữ liệu, huấn luyện và đánh giá

Quy trình đầy đủ ở [`ai-training/RUNBOOK-VI-DATA.txt`](ai-training/RUNBOOK-VI-DATA.txt).

1. `vi_tutor_synth.py pipeline`: sinh dữ liệu tiếng Việt theo đúng định dạng prompt runtime, đáp số tính chính xác, kiểm tra độc lập bằng `vi_tutor_audit.py`, tạo `REVIEW_SAMPLE.csv` (một mẫu cho mỗi khuôn).
2. Người duyệt đọc mẫu, ghi `OK`/`REJECT`; `pipeline --finalize --reviewer <tên>` xuất, chia train/validation/test và đóng gói thư mục tải lên Kaggle.
3. Train QLoRA trên Kaggle bằng [`qwen-sft-vi-kaggle.ipynb`](ai-training/qwen-sft-vi-kaggle.ipynb) (`PREFLIGHT` → `SMOKE` → `FULL`); notebook tự đánh giá model gốc và adapter theo định dạng runtime.
4. Trên máy: chuyển adapter sang GGUF, chạy `vi_runtime_eval.py --server-url` qua llama.cpp; chỉ khi adapter ≥ 90% và hơn model gốc mới ghi `tutor-selection.json`.

| Lượt `kaggle-vi-full-20261128T120423Z-1f6047` (108 câu test) | Model gốc | Adapter |
| --- | --- | --- |
| Kaggle T4, transformers 4-bit | 63,9% | 97,2% |
| Máy cá nhân, llama.cpp Q4_K_M + LoRA f16 | 69,4% | 95,4% |

Chi tiết theo loại câu hỏi và giới hạn ở [VALIDATION_REPORT.md](VALIDATION_REPORT.md). Tập test sinh cùng khuôn với dữ liệu train, nên con số phản ánh khả năng làm đúng định dạng và nhiệm vụ của ứng dụng, chưa phải chất lượng với mọi câu hỏi tự do. Không đưa dataset, adapter, checkpoint hay API key vào Git.

Các thí nghiệm trước (bộ dữ liệu V2/V2.1 tiếng Anh, notebook `qwen-sft-qlora-kaggle*.ipynb` và `qwen-tutor-specialized-kaggle.ipynb`) vẫn giữ trong `ai-training` để đối chiếu; adapter của chúng kém model gốc nên không được dùng.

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

`main` là nhánh ổn định. Nhánh nền tảng là `feature/foundation-v0.2`; phần Gia sư AI phát triển trên `feature/AILearning` (tạo từ `feature/foundation-v0.2`). Xem [quy trình đóng góp](CONTRIBUTING.md) khi mở pull request.
