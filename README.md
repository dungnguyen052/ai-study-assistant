# AI Study Assistant

AI Study Assistant là không gian học tập cá nhân cho sinh viên. Ứng dụng dùng tiếng Việt và giao diện **Notebook Atelier** trên Web, Android và iOS. Nền tảng gồm học liệu, việc cần làm, luyện tập và tiến độ học. **Gia sư AI** dùng `Qwen3-4B-Instruct-2507` kèm adapter QLoRA do nhóm tự huấn luyện, chạy trên máy bằng llama.cpp, không gọi API AI bên ngoài. Tutor tắt mặc định và chỉ bật khi cấu hình đủ server model. Riêng phần **đọc ảnh** (giải thích hình, chép chữ từ ảnh) gọi Google Gemini qua backend. Gemini chỉ đọc ảnh; mọi việc của gia sư như sửa bài, tạo trắc nghiệm hay trả lời theo học liệu vẫn do model của nhóm làm trên văn bản Gemini đọc được. Phần này tắt mặc định và chỉ bật khi có `GEMINI_API_KEY`, xem [Đọc ảnh bằng Gemini](#đọc-ảnh-bằng-gemini).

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
| Đọc ảnh | Chọn hoặc chụp ảnh đề bài, bài làm, biểu đồ, trang sách. Gemini giải thích hình hoặc chép chữ; kết quả lưu thành ghi chú trong môn học. **Sửa bài từ ảnh**: Gemini chép đề và bài làm, Gia sư đã huấn luyện tự chấm ngay; người học sửa chữ đọc nhầm rồi chấm lại nếu cần. **Trắc nghiệm từ ảnh**: Gemini chép ảnh thành ghi chú, Gia sư đã huấn luyện tạo câu hỏi từ ghi chú đó. Xem [Đọc ảnh bằng Gemini](#đọc-ảnh-bằng-gemini). |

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

### Chạy nhanh bằng một lệnh (khuyên dùng)

Máy chỉ cần cài sẵn **Node.js 22.13+**, **Python 3.12** (tick "Add python.exe to PATH") và **Docker Desktop**. Sau khi clone repo:

1. Chạy lần đầu để script tự cài đặt:

   ```powershell
   npm run dev
   ```

2. Mở `services/api/.env` (vừa được tạo), dán khóa Gemini vào dòng `GEMINI_API_KEY=` (lấy tại [Google AI Studio](https://aistudio.google.com/apikey)). Dừng bằng Ctrl+C, `npm run dev:stop`, rồi chạy lại `npm run dev`.

Từ lần sau chỉ cần `npm run dev`. Script tự làm:

- tạo `services/api/.venv` và cài thư viện Python (cài lại khi `requirements*.txt` đổi), cài thư viện npm khi `package-lock.json` đổi;
- tạo `services/api/.env` từ `.env.example`, sinh `JWT_SECRET` và khóa nội bộ Tutor ngẫu nhiên, tạo `apps/student-app/.env`;
- bật Docker Desktop nếu cần, PostgreSQL (`127.0.0.1:15432`), chạy migration;
- bật model Qwen và Gia sư AI nếu tìm thấy thư mục `AIStudy_Artifacts` (llama.cpp + model GGUF + LoRA, không nằm trong Git) ở `C:\` hoặc `D:\`. Không có thì Gia sư AI tắt, các chức năng khác và Đọc ảnh vẫn chạy. Chép thư mục này từ máy đã có model, hoặc chỉ định bằng `npm run dev -- -ArtifactsRoot <thư mục>`;
- bật API rồi Expo Web (`http://localhost:8081`) trong terminal hiện tại. Model và API chạy trong hai cửa sổ PowerShell thu nhỏ để xem log khi cần.

Khóa trong `.env` không bao giờ được in ra màn hình.

| Lệnh | Tác dụng |
| --- | --- |
| `npm run dev` | Cài đặt nếu thiếu rồi bật tất cả. Thêm `-- -NoModel` để bỏ qua Qwen, `-- -NoWeb` để chỉ bật phần nền |
| `npm run dev:status` | Xem database, model, API, Gia sư AI, Đọc ảnh và Web có đang chạy không |
| `npm run dev:stop` | Dừng API, model và database (dữ liệu giữ nguyên). Cần chạy sau khi sửa `.env` |

Các bước 1–3 dưới đây là cách chạy thủ công từng phần, dùng khi cần gỡ lỗi.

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
| `VISION_ENABLED`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `VISION_MAX_IMAGE_MB`, `VISION_REQUESTS_PER_HOUR` | Đọc ảnh bằng Gemini (`VISION_ENABLED` trống = tự bật khi có khóa), khóa API, tên model, giới hạn dung lượng ảnh và số ảnh mỗi người dùng mỗi giờ. Xem mục Đọc ảnh |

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
| Đọc ảnh | `/tutor/image` (multipart: `file`, `mode` = `explain`/`transcribe`/`transcribe_work`, `question`, `course_id` tùy chọn), chỉ có khi đọc ảnh đang bật (có `GEMINI_API_KEY`, `VISION_ENABLED` không đặt `false`). `transcribe_work` trả thêm `problem`, `attempt` để chế độ Sửa bài chấm. `/tutor/generate-quiz` nhận thêm `note_ids` để tạo câu hỏi từ đúng ghi chú. `/health` trả `vision_enabled` |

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
- **Bộ kiểm tra bài làm bằng code** ([work_checker.py](services/api/app/services/work_checker.py), không dùng AI): trước khi gọi model, Sửa bài kiểm chứng từng dòng ở những dạng máy chắc chắn được: phương trình ẩn x bậc 1–2 (mỗi dòng phải giữ nguyên tập nghiệm của đề), chuỗi phép tính (kể cả phần trăm, dòng tiếp nối bắt đầu bằng "="), cân bằng phương trình hóa học (đếm nguyên tử, tự tìm hệ số đúng) và đổi đơn vị vận tốc km/h ↔ m/s. Kết quả đi kèm cho model diễn đạt; nếu model nói ngược (bịa lỗi cho bài đúng, sai bước, sai đáp số) thì dùng kết luận đã kiểm chứng. Câu trả lời đó có nhãn "Đã kiểm chứng bằng bộ kiểm tra". Dòng nào không phân tích chắc được thì bỏ qua, không bao giờ kết luận sai từ dòng không hiểu.
- **Trắc nghiệm từ học liệu:** ngoài kiểm tra định dạng, mỗi câu phải bám tài liệu: mọi số và phần lớn từ của đáp án đúng có trong đoạn nguồn, mã như "10A2", "7B" trong câu hỏi phải có trong nguồn, đáp án không lộ trong câu hỏi, không có phương án nằm trọn trong phương án khác, không trùng đáp án với câu trước, lời giải không ra số khác với đáp án và không nói tới một phương án khác, không phương án nhiễu nào cũng đúng theo tài liệu, và không hỏi kiểu phải đếm hoặc so sánh trên cả bảng ("có bao nhiêu", "nhiều nhất", "cao hơn"…) khi tài liệu không ghi sẵn. Câu vi phạm bị loại; nếu thiếu câu thì báo "Chỉ tạo được N/M câu".
- **Có học liệu:** chỉ trả **trích dẫn nguyên văn** đã đối chiếu với nguồn; không đủ dữ kiện thì báo rõ thay vì đoán. Tài liệu hỗ trợ PDF có lớp chữ, DOCX và PPTX.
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

## Đọc ảnh bằng Gemini

Nguyên tắc: **Gemini chỉ làm "mắt"** (giải thích hình, chép chữ). **Việc của gia sư** (sửa bài, tạo trắc nghiệm, trả lời theo học liệu) **luôn do model tự huấn luyện** (Qwen3-4B + LoRA) làm trên văn bản Gemini đọc được. Backend không có chế độ hay endpoint nào để Gemini chấm bài hoặc ra đề.

```
Ảnh ─→ POST /api/v1/tutor/image (JWT, multipart; kiểm tra magic bytes, dung lượng, giới hạn mỗi giờ) ─→ Gemini
   ├─ explain          → giải thích hình, biểu đồ, sơ đồ        → lưu ghi chú (tùy chọn)
   ├─ transcribe       → chép chữ (JSON readable/text)          → lưu ghi chú → Qwen trả lời theo ghi chú
   ├─ transcribe_work  → chép đề + bài làm → bộ kiểm tra bằng code + Qwen (Sửa bài) chấm
   │                     (ảnh chỉ có đề → Qwen giải thích cách làm, không chấm)
   └─ transcribe       → ghi chú                                → Qwen (/tutor/generate-quiz, note_ids) tạo trắc nghiệm
   Ảnh không đọc được (trống, nhiễu, quá mờ) → 422 kèm lý do; không lưu ghi chú, không gọi Qwen.
```

Giao diện ghi rõ nguồn: câu trả lời và câu hỏi do Qwen tạo mang nhãn "Gia sư đã huấn luyện" hoặc "Model gốc"; khi chuyển từ ảnh sang Sửa bài hoặc trắc nghiệm, banner nói rõ Gemini chỉ chép. Sửa bài và trắc nghiệm từ ảnh chỉ hiện khi Gia sư AI nội bộ đang bật.

- Chỉ backend giữ `GEMINI_API_KEY`. Khóa đi trong header `x-goog-api-key`, không có trong URL hay log. App không bao giờ thấy khóa.
- Ảnh chỉ nằm trong bộ nhớ của request, không lưu vào đĩa hay database. Log không ghi ảnh, câu hỏi hay câu trả lời.
- **Quyền riêng tư:** ảnh rời máy chủ tới Google. Ở gói miễn phí của Gemini API, Google có thể dùng dữ liệu gửi lên để cải thiện sản phẩm; kiểm tra điều khoản hiện hành trước khi dùng với dữ liệu thật. Màn hình có dòng nhắc người dùng.
- **Kết hợp với tính năng có sẵn:**
  - *Môn học:* chọn môn cho ảnh để Gemini dùng đúng thuật ngữ khi đọc. Backend chỉ nhận môn của chính người dùng.
  - *Ghi chú:* "Lưu thành ghi chú" tạo ghi chú trong môn đó (tiêu đề ghi "(Gemini)"). Ghi chú tìm kiếm được và là học liệu cho Gia sư AI ("Hỏi tiếp từ ghi chú").
  - *Sửa bài:* văn bản Gemini chép được điền vào ô Đề bài và Bài làm của chế độ Sửa bài và gửi Qwen chấm ngay; nếu chữ bị đọc nhầm, người học sửa rồi bấm "Hỏi gia sư" để chấm lại.
  - *Luyện tập:* trắc nghiệm do Qwen tạo từ ghi chú chép từ ảnh, dùng lại thẻ làm thử và lưu vào bộ câu hỏi như khi tạo từ học liệu.
  - *Lối vào:* trang Môn học ("Đọc ảnh bài tập"), ghi chú có môn ("Thêm từ ảnh") và Gia sư AI → Đọc ảnh. Đường dẫn `/tutor?mode=image&course_id=<id>` mở thẳng chế độ ảnh với môn đã chọn.
- Sửa bài bỏ các nhãn "Bài làm:", "Giải:" trước khi đánh số bước, để số bước khớp với vở.
- Prompt Gemini: xưng "mình – bạn", tự đọc ảnh bị xoay hoặc nghiêng, trang hai cột đọc hết cột trái rồi sang cột phải, biểu đồ và bảng chép thành từng dòng số liệu có nhãn; chế độ chép trả JSON có cờ `readable`.
- Lỗi được đổi thành lời nhắn tiếng Việt: 413 ảnh quá lớn, 415 không phải ảnh, 422 Gemini từ chối ảnh hoặc ảnh không đọc được, 429 hết hạn mức Gemini hoặc vượt giới hạn mỗi giờ, 503 khóa/model sai hoặc mất mạng.

Cách bật:

1. Tạo khóa API tại [Google AI Studio](https://aistudio.google.com/apikey).
2. Dán khóa vào `services/api/.env` (không commit tệp này). Chỉ cần khóa: `VISION_ENABLED` để trống thì tự bật khi có khóa, đặt `false` để tắt hẳn.

   ```
   GEMINI_API_KEY=<khóa của bạn>
   GEMINI_MODEL=gemini-3.5-flash-lite
   ```

   Danh sách model xem tại [trang Models](https://ai.google.dev/gemini-api/docs/models). Có thể đổi sang model mạnh hơn khi cần chất lượng cao hơn.
3. Khởi động lại API. Mở [health](http://localhost:8000/api/v1/health), cần thấy `"vision_enabled": true`.
4. Trong app, vào **Gia sư AI**, chọn **Đọc ảnh**. Native cần build lại (`npx expo run:android`) hoặc dùng Expo Go để có quyền camera và thư viện ảnh.

Khi chưa bật Tutor nội bộ (`TUTOR_ENABLED=false`), chỉ còn Giải thích hình và Chép chữ.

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
