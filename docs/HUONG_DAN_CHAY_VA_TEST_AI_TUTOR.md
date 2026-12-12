# Hướng dẫn Cài đặt, Chạy và Kiểm thử Gia sư AI (AI Tutor — Adapter v2)

Tài liệu này hướng dẫn thành viên trong nhóm **pull nhánh `feature/AILearning`**, nạp **Adapter v2**, khởi chạy toàn bộ hệ thống (PostgreSQL + Model AI Offline + Backend FastAPI + Web App) và kiểm thử đầy đủ các tính năng mới của **Gia sư AI**.

---

## 1. Những gì đã có trong Git vs. File nặng cần nhận riêng

> **Quan trọng:** Theo quy ước của dự án (và giới hạn dung lượng 100 MB của GitHub), **model GGUF, adapter LoRA, bộ thực thi `llama.cpp`, và file `.env` không được đưa lên Git**.

- **Đã có sẵn khi `git pull`:**
  - Backend FastAPI nâng cấp đọc **PDF / DOCX / PPTX**, tìm đoạn IDF + bigram/trigram, hỗ trợ tiếng Việt không dấu/viết tắt, tổng hợp câu trả lời kèm trích dẫn nguyên văn và API sinh trắc nghiệm `POST /api/v1/tutor/generate-quiz`.
  - Frontend Expo Web (`apps/student-app/app/tutor.tsx`) hỗ trợ chọn file PDF/DOCX/PPTX, chế độ **tự làm bài trắc nghiệm → Nộp bài → Chấm điểm đúng/sai + hiện giải thích → Làm lại / Lưu vào bộ câu hỏi**.
  - Script chạy model `scripts/run_tutor_model.ps1` và bộ đánh giá `ai-training/vi_runtime_eval.py`.
- **Cần nhận riêng từ trưởng nhóm AI (Google Drive / Kaggle Output) và đặt vào `D:\AIStudy_Artifacts\`:**
  1. **Model gốc Q4_K_M (~2.5 GB):** `Qwen_Qwen3-4B-Instruct-2507-Q4_K_M.gguf`
  2. **Adapter v2 GGUF (~66.1 MB):** `qwen-vi-full-lora-f16.gguf`
     - Run ID: `kaggle-vi-full-20261209T151700Z-c791fd`
     - SHA-256 đối chiếu: `132475e19905e95912d3dac3cb8ab62aaad29ff96094ad7d1fa80e3bb40312cb`
  3. **File chọn model & manifest:** `tutor-selection.json` và thư mục `adapters\kaggle-vi-full-20261209T151700Z-c791fd\training-manifest.json`
  4. **Bộ chạy `llama.cpp` bản `b12833` (Windows CUDA 13.5 x64 hoặc CPU):** giải nén vào `D:\AIStudy_Artifacts\tools\llama.cpp\`

Cấu trúc thư mục chuẩn trên máy Windows:

```text
D:\AIStudy_Artifacts\
├── models\
│   ├── tutor-selection.json
│   ├── adapters\
│   │   └── kaggle-vi-full-20261209T151700Z-c791fd\
│   │       └── training-manifest.json
│   └── gguf\
│       ├── Qwen_Qwen3-4B-Instruct-2507-Q4_K_M.gguf
│       └── qwen-vi-full-lora-f16.gguf
├── secrets\
│   └── tutor-llm-api-key.txt
└── tools\
    └── llama.cpp\
        └── llama-server.exe (+ các file .dll đi kèm)
```

*(Nếu ổ khác `D:\`, bạn có thể đặt biến môi trường `$env:AI_STUDY_ARTIFACTS = "C:\AIStudy_Artifacts"` trước khi chạy script.)*

---

## 2. Yêu cầu môi trường

- **Hệ điều hành:** Windows 10/11 (PowerShell)
- **GPU khuyến nghị:** NVIDIA GPU ≥ 4 GB VRAM (đã test mượt trên RTX 3050 Laptop 4 GB VRAM, ~4.9–6.8s/câu)
- **Python:** 3.12 (`python --version`)
- **Node.js:** v20+ (`node -v`)
- **PostgreSQL:** Chạy bằng Docker (`infrastructure/docker-compose.yml`) **hoặc** cài trực tiếp qua Scoop (`scoop install postgresql`) trên cổng `15432` nếu máy không bật Docker/WSL.

---

## 3. Cài đặt lần đầu (chạy tại thư mục gốc repo)

### Bước 1: Pull code mới nhất
```powershell
git checkout feature/AILearning
git pull origin feature/AILearning
```

### Bước 2: Khởi động PostgreSQL (cổng `15432`, user `study`, pass `study_local_only`, db `study_db`)
- **Cách A — Dùng Docker:**
  ```powershell
  docker compose -f infrastructure/docker-compose.yml up -d db
  ```
- **Cách B — Không dùng Docker (Scoop PostgreSQL trên Windows):**
  Tạo sẵn user `study` (mật khẩu `study_local_only`), database `study_db`, cấu hình `port = 15432` trong `postgresql.conf`, rồi chạy:
  ```powershell
  & "$env:USERPROFILE\scoop\apps\postgresql\current\bin\postgres.exe" -D "$env:USERPROFILE\scoop\persist\postgresql\data"
  ```

### Bước 3: Tạo API key nội bộ cho `llama.cpp`
```powershell
New-Item -ItemType Directory -Force -Path "D:\AIStudy_Artifacts\secrets" | Out-Null
[guid]::NewGuid().ToString("N") | Set-Content -NoNewline "D:\AIStudy_Artifacts\secrets\tutor-llm-api-key.txt"
```

### Bước 4: Cài đặt Backend Python & cấu hình `services/api/.env`
```powershell
cd services/api
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements-dev.txt
```

Tạo file `services/api/.env` (thay `<API_KEY_TRONG_FILE>` bằng nội dung trong `D:\AIStudy_Artifacts\secrets\tutor-llm-api-key.txt`):
```env
DATABASE_URL=postgresql+psycopg://study:study_local_only@127.0.0.1:15432/study_db
JWT_SECRET_KEY=local-dev-secret-change-me-at-least-32-chars
TUTOR_ENABLED=true
TUTOR_LLM_BASE_URL=http://127.0.0.1:8085
TUTOR_LLM_API_KEY=<API_KEY_TRONG_FILE>
TUTOR_SELECTION_PATH=D:\AIStudy_Artifacts\models\tutor-selection.json
```

Chạy migration tạo bảng cơ sở dữ liệu:
```powershell
.\.venv\Scripts\alembic.exe upgrade head
cd ..\..
```

### Bước 5: Cài đặt Frontend Expo Web
```powershell
npm ci
```

Tạo file `apps/student-app/.env`:
```env
EXPO_PUBLIC_API_URL=http://127.0.0.1:8000/api/v1
```

---

## 4. Khởi chạy hệ thống (mở 3 cửa sổ PowerShell song song)

**Cửa sổ 1 — Bật Server AI Model (`llama.cpp` cổng `8085`, nạp Adapter v2):**
```powershell
$env:TUTOR_LLM_API_KEY = (Get-Content -Raw "D:\AIStudy_Artifacts\secrets\tutor-llm-api-key.txt").Trim()
powershell -ExecutionPolicy Bypass -File scripts\run_tutor_model.ps1
```
*(Chờ tới khi thấy dòng `listening on http://127.0.0.1:8085`.)*

**Cửa sổ 2 — Bật Backend FastAPI (cổng `8000`):**
```powershell
cd services/api
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

**Cửa sổ 3 — Bật Web App (cổng `8081`):**
```powershell
npm run web
```

**Kiểm tra nhanh trạng thái hệ thống:**
```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health
```
Kết quả chuẩn phải có `"status": "ok"` và `"ai_enabled": true`. Sau đó mở trình duyệt vào **http://localhost:8081**.

---

## 5. Hướng dẫn kiểm thử các tính năng AI

### A. Kiểm thử trên giao diện Web (`http://localhost:8081`)
1. Đăng ký / đăng nhập tài khoản sinh viên → tạo 1 **Môn học** → tải lên 1 tài liệu **PDF, DOCX hoặc PPTX** trong mục **Tài liệu**.
2. Vào tab **Gia sư AI**:
   - **Hỏi đáp bám tài liệu:** Chọn nguồn **Tài liệu** → chọn file vừa tải → đặt câu hỏi từ dễ đến khó, thử cả gõ không dấu/viết tắt (ví dụ `tom tat noi dung chinh giup toi`) và thử 1 câu **không có trong tài liệu** (AI phải báo *"Chưa tìm thấy dữ kiện đủ..."* chứ không bịa).
   - **Trắc nghiệm AI tự làm & chấm điểm:** Chuyển sang chế độ **Luyện tập → Tạo từ Ghi chú / Tài liệu** → chọn file & số câu (**3 / 5 / 10 / 15 / 20**) → bấm **Tạo câu hỏi**. Chọn đáp án A/B/C/D cho từng câu → bấm **Nộp bài & Xem kết quả** để xem điểm số, câu đúng/sai, giải thích chi tiết, bấm **Làm lại** hoặc **Lưu vào bộ câu hỏi**. Bấm tạo lại lượt 2 để kiểm tra câu hỏi được random không trùng lặp.
   - **Sửa lỗi bài làm:** Chọn chế độ **Sửa lỗi**, nhập đề bài và lời giải nháp có lỗi sai để xem AI chỉ ra bước sai đầu tiên.

### B. Chạy Unit Test tự động (Backend + Frontend)
```powershell
# Backend lint & pytest (31/31 tests)
cd services/api
.\.venv\Scripts\ruff.exe check app/services/tutor_engine.py tests/test_tutor_engine.py
.\.venv\Scripts\pytest.exe -q tests/test_tutor_engine.py tests/test_tutor_runtime.py
cd ..\..

# Frontend typecheck & unit tests (9/9 tests)
npm run typecheck --workspace @study/student-app
node --test apps/student-app/tests/tutor.test.cjs
```

### C. Chạy lại Benchmark 108 câu chuẩn (so sánh Base vs Adapter v2)
*(Cần có thư mục bộ test `split-vi-v1` và server `llama.cpp` đang chạy ở cổng `8085`)*:
```powershell
$env:TUTOR_LLM_API_KEY = (Get-Content -Raw "D:\AIStudy_Artifacts\secrets\tutor-llm-api-key.txt").Trim()
services\api\.venv\Scripts\python.exe -B ai-training\vi_runtime_eval.py `
  --split-dir "D:\AIStudy_Artifacts\vi-run-v2\kaggle-upload\split-vi-v1" `
  --server-url "http://127.0.0.1:8085" `
  --api-key-env "TUTOR_LLM_API_KEY" `
  --output-dir "D:\AIStudy_Artifacts\eval\kiem-tra-local-v2"
```

---

## 6. Kết quả đối chiếu đã đo trên RTX 3050 Laptop (4 GB VRAM)

| Bài kiểm thử | Kết quả Adapter v2 | Ghi chú |
| --- | :---: | --- |
| **Benchmark chuẩn 108 câu (GGUF local)** | **97.2%** (105/108) | Vượt Base `74.1%` (+23.1 điểm %) và Adapter v1 `95.4%`; tốc độ ~4.9s/câu |
| **Kiểm thử thực tế 50 câu DOCX (Kinh tế chính trị)** | **98.0%** (49/50) | 100% Dễ, 100% Khó, 100% Không dấu, 100% Bẫy chống bịa (0% bịa đặt) |
| **Stress-test 300 câu PDF Slide 51 trang (Lịch sử Đảng)** | **80.7%** (242/300) | Trung bình `88.6%`, Khó `88.0%`, Hỏi ngắn 2–5 từ `70.0%`; ~6.8s/câu |
