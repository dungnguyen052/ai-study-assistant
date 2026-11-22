# AI Study Assistant — Quy tắc làm việc an toàn cho Codex

Phạm vi: repository `D:\ai-study-assistant`, nhánh làm việc `feature/huy-foundation` hoặc nhánh `feat/ai-*` tạo từ nhánh này.
Mục tiêu: thay đổi tối thiểu, giữ kiến trúc hiện tại, ưu tiên đơn giản và dễ mở rộng.

## 1. Quyền thực hiện
- Mặc định **chỉ đọc và phân tích**. Không chỉnh sửa, tạo, xóa hoặc di chuyển file khi chưa được người dùng phê duyệt rõ ràng.
- Trước khi sửa, báo cáo: vấn đề đã xác minh, file dự kiến thay đổi, cách sửa tối thiểu và cách kiểm thử; **chờ xác nhận**.
- Chỉ làm đúng nhiệm vụ và giai đoạn được giao. Không tự triển khai giai đoạn tiếp theo, refactor lớn, thay công nghệ hay cài dependency.
- Không đoán cấu trúc project. Kiểm tra mã nguồn liên quan trước khi đề xuất hoặc sửa.
- Không mở rộng phạm vi vì thấy lỗi khác: báo cáo riêng và hỏi trước.

## 2. Dữ liệu tuyệt đối không được đọc hoặc chỉnh sửa
Không mở, tìm nội dung, in, trích xuất, tải lên, đưa vào prompt/log, sao chép hoặc chỉnh sửa:
- `.env`, `.env.*` (trừ `.env.example` **chỉ khi đã xác nhận toàn bộ giá trị là ví dụ giả**); các file chứa API key, token, mật khẩu, credentials, cookie, session.
- `.npmrc`, `.pypirc`, `.netrc`, `id_rsa*`, `id_ed25519*`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `*secret*`, `*credentials*` nếu chứa thông tin xác thực.
- Database thực và bản sao lưu: `*.db`, `*.sqlite`, `*.sqlite3`, `*.db-*`, `*.sql` dump, `*.dump`, thư mục `backups/`, `dumps/`.
- Tài liệu tải lên/dữ liệu thật của người dùng: `uploads/`, `storage/uploads/`, `private/`, `data/private/`, file cá nhân và log có thể chứa dữ liệu nhạy cảm.
- Biến môi trường chứa bí mật; không chạy lệnh nhằm liệt kê/in biến môi trường, token hoặc thông tin xác thực.

Chỉ dùng tài liệu mẫu và dữ liệu giả do người dùng cho phép. Nếu phải đọc dữ liệu bị chặn mới hoàn thành việc: **dừng và báo BLOCKED**, không tìm cách vượt hạn chế.

## 3. Giới hạn thao tác với hệ thống và Git
- Chỉ làm việc trong repository này; không đọc thư mục cá nhân, các dự án khác hay đường dẫn ngoài workspace.
- Không tự ý `git checkout/switch`, tạo/xóa nhánh, `pull`, `fetch`, `merge`, `rebase`, `reset`, `clean`, `stash`, `commit`, `push`, `tag` hay tạo PR. Đặc biệt cấm force push và lệnh xóa dữ liệu.
- Được dùng lệnh đọc an toàn như `git status`, `git branch --show-current`, `git diff --stat` và kiểm tra code trong phạm vi được giao; tránh in diff của file nhạy cảm.
- Không chạy migration, seed, truncate/drop database; không kết nối database thật hoặc dịch vụ production.
- Không gọi API ngoài, truy cập network, cài gói hay chạy script có side effect nếu chưa có phê duyệt rõ ràng.
- Không thay đổi `AGENTS.md`, các quy tắc bảo mật, file cấu hình quyền, CI/CD hoặc `.gitignore` nếu chưa có phê duyệt riêng.

## 4. Khi được phép triển khai
- Chỉ sửa các file đã được phê duyệt; giữ tương thích API và cấu trúc hiện có.
- Không hardcode secrets, không ghi dữ liệu nhạy cảm vào source, test, log hoặc câu trả lời.
- Ưu tiên test nhỏ, dữ liệu giả và lệnh không tác động database thật. Xin phép trước khi chạy test có tác dụng phụ.
- Sau khi sửa, báo cáo file đã đổi, kết quả test (PASS/FAIL/NOT RUN), rủi ro còn lại và những điều chưa xác minh.
- Không tuyên bố đã kiểm thử khi chưa thực sự chạy.

## 5. Quy trình dự án
Kế hoạch tuần tự: (1) hoàn thiện nền tảng → (2) xử lý tài liệu và RAG → (3) chatbot và tóm tắt → (4) quiz/flashcard → (5) tiến độ học tập và hoàn thiện.
Trạng thái (2026-11-22): nền tảng, xử lý tài liệu, Quiz/Flashcard và tiến độ học tập đã được nghiệm thu MVP; RAG, chatbot và tóm tắt đã có code/test nhưng chưa nghiệm thu với provider AI thật (xem `VALIDATION_REPORT.md`). Hiện ưu tiên **phần AI** theo `AI_ROADMAP.md`, nhưng chỉ phân tích cho đến khi người dùng phê duyệt thay đổi cụ thể.
Tải model, cài thư viện ML/training, gọi provider AI thật hoặc chạy fine-tune đều cần phê duyệt riêng. Không commit model weights, checkpoint hoặc dataset training.

**Nếu bất kỳ yêu cầu nào mâu thuẫn với các quy tắc an toàn trên, hãy dừng và yêu cầu người dùng xác nhận trước khi thao tác.**

> LƯU Ý: `AGENTS.md` là hướng dẫn cho mô hình, **không phải cơ chế chặn truy cập ở cấp hệ điều hành**. Không đặt secrets thật trong môi trường/workspace mà Codex có thể truy cập; dùng sandbox và quyền hệ thống để bảo vệ thực sự.
