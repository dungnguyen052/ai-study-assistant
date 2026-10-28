# Windows 10/11 + VS Code – Cài đặt từng bước

## 0. Cài công cụ
- Git (đăng nhập GitHub cá nhân)
- Node.js **22.13+**, npm; dùng `node --version`, `npm --version`
- Python **3.12**; kiểm tra `py -3.12 --version`
- Docker Desktop + WSL2; bật Docker Engine
- VS Code + Python, Pylance, ESLint, Expo Tools (tùy chọn)
- Android Studio + Android SDK + tạo Emulator (Android 7+)

## 1. Chạy PostgreSQL
Mở PowerShell ở thư mục root dự án:
```powershell
docker compose -f infrastructure/docker-compose.yml up -d
```
Lần đầu Docker tải image PostgreSQL qua mạng.

## 2. Khởi động API
```powershell
cd services/api
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
# THAY JWT_SECRET trong .env bằng chuỗi ngẫu nhiên dài
alembic upgrade head
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```
Nếu PowerShell chặn activation, dùng trực tiếp `.\.venv\Scripts\python.exe -m pip ...` hoặc đổi ExecutionPolicy cho **Process** theo hướng dẫn của Microsoft; không tắt bảo vệ toàn máy.

Kiểm tra: `http://localhost:8000/api/v1/health` phải có `"ai_enabled": false`.
Swagger: `http://localhost:8000/docs`.

## 3. Chạy Expo (terminal thứ hai, về root)
```powershell
npm install
Copy-Item apps/student-app/.env.example apps/student-app/.env
npm run web
```
Mở URL Expo hiển thị, thường là `http://localhost:8081`.

### Android Emulator
Mở Android Emulator trước. **Sửa** `apps/student-app/.env`:
```dotenv
EXPO_PUBLIC_API_URL=http://10.0.2.2:8000/api/v1
```
Lưu file, dừng Metro, rồi chạy:
```powershell
npm run android
```
`10.0.2.2` là địa chỉ đến máy host theo cơ chế Android Emulator. Nếu dùng điện thoại Android thật, sử dụng IP LAN của máy tính và điều chỉnh tường lửa an toàn.

### Web và Android đồng thời
Một URL API không thể tự động dùng `localhost` cho web và `10.0.2.2` cho Android. Nên chạy hai phiên khác nhau với config tương ứng, hoặc viết adapter theo platform khi đã chốt networking nội bộ. Trước mỗi test hãy kiểm tra `EXPO_PUBLIC_API_URL`.

### iOS trên Windows
Không có iOS Simulator native trên Windows. Chỉ có thể kiểm thử giao diện iOS bằng iPhone thật và bản build phù hợp hoặc dùng Mac từ nhóm/trường. Expo EAS Build có thể cloud-build, nhưng cài/test trên iPhone và phân phối iOS cần đáp ứng điều kiện của Apple và Expo; chưa xác nhận có build iOS thành công trong v0.1.

## 4. Smoke test
1. `GET /api/v1/health` trả `200`.
2. `http://localhost:8000/docs`: `POST /api/v1/auth/register` và `POST /auth/login` thành công.
3. Frontend: mở Home, Courses, Documents, Notes, Practice, Progress, Profile.
4. Frontend: mở Đăng nhập, tạo tài khoản; quay lại Courses -> thêm môn; Notes -> thêm ghi chú; Documents -> upload PDF thật.
5. Đăng nhập người dùng thứ hai và kiểm tra **không nhìn thấy** môn, ghi chú và file của tài khoản thứ nhất.
6. Test mobile có bàn phím ảo, tab bar, viewport nhỏ và thao tác chọn file.
7. Backend tests: `pytest -q`; typecheck: `npm run typecheck`.

## Lỗi thường gặp
- `ModuleNotFoundError`: cài package trong đúng `.venv`.
- DB connection refused: `docker ps`, kiểm tra host port 15432 và cấu hình `DATABASE_URL`.
- Android `Network request failed`: sai `EXPO_PUBLIC_API_URL`, chưa chạy API, firewall hoặc Metro chưa khởi động lại.
- Expo version mismatch: ở root chạy `npx expo install --fix` trong `apps/student-app`, sau đó `npx expo-doctor`.
- iOS Simulator không xuất hiện trên Windows: đây là giới hạn nền tảng, không phải lỗi dự án.
