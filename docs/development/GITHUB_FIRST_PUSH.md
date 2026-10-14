# GitHub – First Push sau khi chạy thử

**Không cần chia sẻ tài khoản GitHub.** Trưởng nhóm tạo 1 repo Private tên `ai-study-assistant`, sau đó mời TV2 và TV3 tại `Settings > Collaborators`.

## Trưởng nhóm (lần đầu, PowerShell trong project root)
```powershell
git init -b main
git status
# Phải KHÔNG có .env, .venv, node_modules, uploads, model weights
git add .
git commit -m "chore: bootstrap student-only foundation v0.1"
git remote add origin https://github.com/<USERNAME>/ai-study-assistant.git
git push -u origin main
```

Khi tạo trên website GitHub, chọn repo rỗng (không tạo README/license trên web) để tránh lịch sử commit khác nhau.

## Thành viên còn lại
```powershell
git clone https://github.com/<USERNAME>/ai-study-assistant.git
cd ai-study-assistant
code .
```
Đọc README và thiết lập `.env` trên máy **từng người**.

## Quy trình thường ngày
```powershell
git switch main
git pull --ff-only origin main
git switch -c feat/my-task
# code và test
git add apps/student-app/app/notes.tsx
git commit -m "feat(notes): improve note editor"
git push -u origin feat/my-task
```
Sau đó vào GitHub mở PR base `main`. Không merge nếu CI đỏ hoặc có unresolved comments.

## Tính năng mới
Issue -> phạm vi -> định nghĩa API/schema -> branch -> code -> test -> PR -> reviewer -> merge -> mọi người pull main.

## Branch Protection
Nếu plan hỗ trợ, bật Require PR, ít nhất 1 approval, required checks, không force push. Nếu không hỗ trợ trên repo private hiện tại thì thực hiện đúng quy trình thủ công.

> Tuyệt đối không commit `JWT_SECRET`, file `.env`, file của sinh viên hoặc checkpoint AI. Nếu lỡ commit secret, phải thu hồi/đổi secret ngay; xóa khỏi git ở commit mới là chưa đủ.
