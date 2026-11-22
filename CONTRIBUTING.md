# Quy trình GitHub – Nhóm 3 người

## Nguyên tắc
- `main` là nhánh ổn định; **không trực tiếp push lên main**.
- Mỗi task có GitHub Issue, người phụ trách và tiêu chí nghiệm thu.
- Mỗi branch chỉ làm một vấn đề: `feat/courses-ui`, `fix/upload-limit`, `docs/windows-setup`.
- Mọi thay đổi thông qua Pull Request, một người khác review, CI đạt rồi mới merge.
- Không tự mở rộng sang nghiệp vụ giảng viên.
- Nhánh phần AI đặt tên `feat/ai-<việc>` và làm theo [AI_ROADMAP.md](AI_ROADMAP.md). Không commit model weights, checkpoint, dataset training hoặc API key.

## Một vòng làm việc
```powershell
git switch main
git pull --ff-only origin main
git switch -c feat/ten-tinh-nang
# sửa code và test
git status
git add apps/student-app/app/courses.tsx
git commit -m "feat(courses): add student course list"
git push -u origin feat/ten-tinh-nang
```
Mở Pull Request trên GitHub: base `main` <- compare `feat/ten-tinh-nang`.

## Khi PR được merge
```powershell
git switch main
git pull --ff-only origin main
git branch -d feat/ten-tinh-nang
```

## Khi nhánh đang làm bị cũ
Lưu các sửa đổi (commit trước), sau đó:
```powershell
git fetch origin
git merge origin/main
```
Nếu conflict: mở các file có dấu `<<<<<<<`, `=======`, `>>>>>>>`, trao đổi với người sửa cùng file, chọn/chỉnh đoạn đúng, xóa marker, chạy test rồi:
```powershell
git add .
git commit
git push
```
Không dùng `git push --force` lên `main`. Không bấm `Accept All Incoming` khi chưa hiểu thay đổi.

## Phân công mặc định
- TV1: `services/api/app/core`, `identity`, `courses`, migrations, deploy.
- TV2: `services/api/app/api` phần tài liệu/ghi chú, bộ test, chuẩn bị ML (chỉ tài liệu trước).
- TV3: `apps/student-app`, UI responsive, Expo Web/Android/iOS.
- Cả 3: API contract, integration tests, PR review và demo.

## Commit
- `feat(scope): ...` thêm tính năng
- `fix(scope): ...` sửa lỗi
- `test(scope): ...` kiểm thử
- `refactor(scope): ...` sửa cấu trúc không đổi hành vi
- `docs: ...` tài liệu
- `chore: ...` cấu hình

## Thay đổi hợp đồng
Nếu PR thay schema/API: tạo issue, thảo luận request/response trước, cập nhật OpenAPI + migration + frontend tiêu thụ và test đi kèm. Với thay đổi phá vỡ tương thích, cần kế hoạch migrate rõ ràng.

## Definition of Done
Có code, test, xử lý lỗi cơ bản, không lộ dữ liệu cá nhân, có README docs nếu cần, PR đã được review; chạy thử trên web và Android ít nhất với các phần UI quan trọng. iOS phải kiểm thử qua bản build/thiết bị trong sprint phù hợp.
