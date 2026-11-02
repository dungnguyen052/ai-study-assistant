# Validation Report — Final MVP Acceptance

Ngày kiểm tra cuối: 2026-11-02.

## Kết luận

**MVP VERIFIED – READY TO PUSH**

Không còn lỗi P0/P1 đã biết trong phạm vi MVP không phụ thuộc AI. Database chính đã nâng cấp có backup từ `0003_phase2_ai` lên `0004_core_learning`; schema, dữ liệu cũ và API smoke test đều PASS.

## Kết quả kiểm thử cuối

| Hạng mục | Trạng thái | Bằng chứng |
|---|---|---|
| Backend | PASS | `pytest`: 117 passed; regression CORS PUT: 1 passed; compile và Ruff gate `E4,E7,E9,F` PASS |
| Frontend | PASS | 89/89 tests PASS; `tsc --noEmit` PASS; Expo Doctor 21/21 PASS; Web export PASS |
| PostgreSQL bản sao | PASS | Restore backup, migration `0003 -> 0004`, đủ 8 bảng mới, 15 FK, 5 unique constraints; downgrade/re-upgrade PASS |
| PostgreSQL chính | PASS | Backup mới; migration `0003 -> 0004`; đủ 8 bảng, 15 FK, 5 unique; counts cũ không đổi; cleanup smoke hoàn tất |
| API E2E | PASS | Hai tài khoản; auth/ownership; Course/Note/Document; PDF/DOCX extraction; Quiz/Flashcard/Progress/Dashboard; cascade cleanup |
| Browser E2E | PASS | Đăng nhập; tạo/làm Quiz 100%; Flashcard `1/1` đã nhớ; Progress dữ liệu thật; Dashboard; logout/login giữ dữ liệu |
| Bảo mật/phạm vi | PASS | Không gọi Gemini thật; không commit secrets/dump; smoke dùng dữ liệu synthetic và cleanup về baseline |
| Android/iOS runtime | NOT VERIFIED | Chưa chạy trên thiết bị/emulator; unit tests cho upload native Android/iOS đã PASS |
| Gemini thật | NOT VERIFIED | Chủ ý không cấu hình/gọi provider trong đợt nghiệm thu này |

Backend còn 3 cảnh báo deprecation từ Starlette TestClient/Alembic; không có test fail và không ảnh hưởng hành vi MVP hiện tại.

## Lỗi thực tế đã sửa trong nghiệm thu

1. React Native Web báo `Unexpected text node` vì biểu thức JSX có thể trả chuỗi rỗng trực tiếp trong `View`. Điều kiện render ở Quiz và Flashcard đã được ép boolean; Browser E2E sau sửa không tái hiện lỗi.
2. CORS backend thiếu method `PUT`, làm thao tác lưu trạng thái Flashcard thất bại ở trình duyệt. `PUT` đã được thêm vào allow-list; regression test và preflight thực tế trả HTTP 200; Browser E2E xác nhận trạng thái `1/1 đã nhớ` được lưu.

## PostgreSQL và backup

- Database chính: container `infrastructure-db-1`, PostgreSQL 17.11 + pgvector 0.8.7, healthy; revision `0004_core_learning`.
- Counts database chính sau nghiệm thu vẫn khớp baseline: users=3, courses=0, notes=0, documents=1, document_chunks=15.
- Backup ngay trước cutover: `D:\ai-study-assistant-backups\mvp-pre-0004-main-20261102-precutover.dump` (custom-format, 31.169 byte, archive 74 entries).
- SHA-256 backup cutover: `26F3B250483B8201CBC94E2A4974BB06EB5F1BF517EE7A5DE62B32A908DAEF6C`.
- Backup custom-format đã restore/xác minh: `D:\ai-study-assistant-backups\mvp-pre-0004-20261101-acceptance.dump`.
- SHA-256: `42A1A97784355355AF7289ACF78E2E0AB5EBFCA291D12A589C1FFBDE6CFA6E5A`.
- PostgreSQL test riêng: container `ai-study-db-mvp-0004`, volume `infrastructure_study_db_mvp_acceptance_0004`, revision `0004_core_learning`, đủ 8 bảng learning.
- Dữ liệu cũ được bảo toàn qua restore/migration/downgrade/re-upgrade; API E2E và kiểm tra ownership trên bản sao đều PASS.

## Cutover database chính — hoàn tất

- Preflight xác nhận không có writer, session khác hoặc transaction mở.
- Alembic chạy đúng `upgrade 0004_core_learning`; không dùng `upgrade head`, không downgrade.
- Hậu migration: 8 bảng, 15 FK, 5 unique constraints, 10 CASCADE và 5 SET NULL.
- Smoke test chính: health/AI status, JWT 401, register/login, Course/Note/Document list, Quiz, Flashcard PUT, Progress, Dashboard và CORS PUT đều PASS.
- Tài khoản/dữ liệu synthetic đã cleanup; 8 bảng learning trở về rỗng, counts cũ giữ nguyên và không có orphan chunks/cards/states.

Không xóa/reset volume và không thay thế container chính trong quá trình nghiệm thu.

## Giới hạn còn lại

- AI provider thật, quota, latency và chất lượng câu trả lời chưa được nghiệm thu theo chủ ý.
- Runtime Android/iOS chưa được kiểm tra trực tiếp.
