

from __future__ import annotations

import argparse
import getpass
import sys
import uuid
from typing import Any, Callable

import httpx


class TestFailure(Exception):
    pass


def expect(response: httpx.Response, expected_status: int) -> Any:
    if response.status_code != expected_status:
        detail = ""
        try:
            error = response.json()
            if isinstance(error, dict):
                detail = str(error.get("detail", ""))[:140]
        except ValueError:
            pass
        raise TestFailure(f"HTTP {response.status_code}, cần {expected_status}" + (f"; {detail}" if detail else ""))
    if response.status_code == 204:
        return None
    try:
        return response.json()
    except ValueError:
        return response.content


def need(condition: bool, explanation: str) -> None:
    if not condition:
        raise TestFailure(explanation)


def make_pdf() -> bytes:
    """Generate a tiny syntactically valid one-page PDF in memory."""
    stream = b"BT /F1 12 Tf 72 720 Td (API smoke test only) Tj ET\n"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"endstream",
    ]
    result = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(len(result))
        result.extend(f"{index} 0 obj\n".encode())
        result.extend(obj)
        result.extend(b"\nendobj\n")
    xref = len(result)
    result.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        result.extend(f"{offset:010} 00000 n \n".encode())
    result.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(result)


class Smoke:
    def __init__(self, base_url: str):
        self.client = httpx.Client(base_url=base_url.rstrip("/"), timeout=15.0)
        self.passed = 0
        self.failed = 0
        self.skipped = 0
        self.course_id: str | None = None
        self.note_id: str | None = None
        self.document_id: str | None = None

    def test(self, title: str, operation: Callable[[], Any]) -> Any:
        try:
            value = operation()
        except (TestFailure, httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            self.failed += 1
            print(f"[FAIL] {title}: {exc}")
            return None
        except Exception as exc:
            self.failed += 1
            print(f"[FAIL] {title}: {type(exc).__name__}: {exc}")
            return None
        self.passed += 1
        print(f"[PASS] {title}")
        return value

    def skip(self, title: str, reason: str) -> None:
        self.skipped += 1
        print(f"[SKIP] {title}: {reason}")

    def api(self, method: str, path: str, status: int, **kwargs: Any) -> Any:
        return expect(self.client.request(method, path, **kwargs), status)

    def cleanup(self) -> None:
        print("\n--- Dọn dữ liệu thử nghiệm (chỉ các đối tượng script vừa tạo) ---")
        for label, path, resource_id in [
            ("tài liệu", "/api/v1/documents", self.document_id),
            ("ghi chú", "/api/v1/notes", self.note_id),
            ("môn học", "/api/v1/courses", self.course_id),
        ]:
            if not resource_id:
                continue
            try:
                response = self.client.delete(f"{path}/{resource_id}", timeout=15)
                if response.status_code in (204, 404):
                    print(f"[CLEAN] {label}: OK")
                else:
                    print(f"[WARN] Chưa dọn được {label}: HTTP {response.status_code}")
            except httpx.HTTPError as exc:
                print(f"[WARN] Chưa dọn được {label}: {exc}")

    def run(self, email: str, password: str) -> int:
        print("=== AI Study Assistant v0.1 - API Smoke Test ===")
        print("Chỉ kiểm thử Backend đang chạy trên máy bạn. Không thử AI hoặc Expo.\n")

        health = self.test("Health check", lambda: self.api("GET", "/api/v1/health", 200))
        if health is not None and health.get("status") != "ok":
            self.failed += 1
            print("[FAIL] Health response không có status='ok'")

        self.test("Từ chối truy cập môn học khi chưa đăng nhập", lambda: self.api("GET", "/api/v1/courses", 401))

        login = self.test(
            "Đăng nhập",
            lambda: self.api("POST", "/api/v1/auth/login", 200, json={"email": email, "password": password}),
        )
        if not isinstance(login, dict) or not login.get("access_token"):
            print("Không có access token. Dừng các bước cần xác thực.")
            return 1

        # Do not log the bearer token or password.
        self.client.headers.update({"Authorization": "Bearer " + login["access_token"]})
        try:
            user = self.test("Đọc hồ sơ cá nhân", lambda: self.api("GET", "/api/v1/users/me", 200))
            if isinstance(user, dict):
                self.test("Đúng chủ tài khoản", lambda: need(user.get("email", "").lower() == email.lower(), "Email không khớp"))

            suffix = uuid.uuid4().hex[:10]

            def create_course() -> dict[str, Any]:
                course = self.api("POST", "/api/v1/courses", 201, json={
                    "title": f"SMOKE_{suffix}",
                    "subject": "Kiểm thử tự động",
                    "description": "Có thể xóa; được tạo bởi smoke_test.py",
                })
                self.course_id = course["id"]
                return course

            self.test("Tạo môn học", create_course)
            if self.course_id:
                def list_courses() -> None:
                    items = self.api("GET", "/api/v1/courses", 200)
                    need(any(row["id"] == self.course_id for row in items), "Môn học không có trong danh sách")
                self.test("Danh sách môn học", list_courses)
                self.test("Chi tiết môn học", lambda: need(
                    self.api("GET", f"/api/v1/courses/{self.course_id}", 200)["id"] == self.course_id,
                    "Course ID không khớp",
                ))
                self.test("Sửa môn học", lambda: need(
                    self.api("PATCH", f"/api/v1/courses/{self.course_id}", 200, json={"title": f"SMOKE_UPDATED_{suffix}"})["title"] == f"SMOKE_UPDATED_{suffix}",
                    "Không lưu được tên mới",
                ))

                def create_note() -> dict[str, Any]:
                    item = self.api("POST", "/api/v1/notes", 201, json={
                        "title": f"SMOKE_NOTE_{suffix}",
                        "content": "Ghi chú kiểm thử tự động",
                        "course_id": self.course_id,
                    })
                    self.note_id = item["id"]
                    return item

                self.test("Tạo ghi chú", create_note)
                if self.note_id:
                    self.test("Danh sách ghi chú", lambda: need(
                        any(row["id"] == self.note_id for row in self.api("GET", "/api/v1/notes", 200)),
                        "Ghi chú không có trong danh sách",
                    ))
                    self.test("Sửa ghi chú", lambda: need(
                        self.api("PATCH", f"/api/v1/notes/{self.note_id}", 200, json={"content": "Đã cập nhật bằng smoke test"})["content"] == "Đã cập nhật bằng smoke test",
                        "Không cập nhật nội dung ghi chú",
                    ))
                else:
                    self.skip("Danh sách / sửa ghi chú", "Tạo ghi chú thất bại")

                self.test("Từ chối PDF không hợp lệ", lambda: self.api(
                    "POST", "/api/v1/documents", 415,
                    files={"file": ("bad.pdf", b"not a PDF", "application/pdf")},
                    data={"course_id": self.course_id},
                ))

                valid_pdf = make_pdf()
                def upload_document() -> dict[str, Any]:
                    item = self.api("POST", "/api/v1/documents", 201,
                                    files={"file": (f"smoke_{suffix}.pdf", valid_pdf, "application/pdf")},
                                    data={"course_id": self.course_id})
                    self.document_id = item["id"]
                    return item
                self.test("Upload PDF", upload_document)

                if self.document_id:
                    self.test("Danh sách tài liệu", lambda: need(
                        any(row["id"] == self.document_id for row in self.api("GET", "/api/v1/documents", 200)),
                        "Tài liệu không có trong danh sách",
                    ))
                    def download_document() -> None:
                        response = self.client.get(
    f"/api/v1/documents/{self.document_id}/download",
    timeout=60.0
)
                        expect(response, 200)
                        need(response.content == valid_pdf, "File tải xuống khác bản upload")
                    self.test("Tải xuống tài liệu và so khớp nội dung", download_document)
                else:
                    self.skip("Danh sách / tải xuống tài liệu", "Upload PDF thất bại")

            else:
                self.skip("Courses / Notes / Documents", "Không tạo được môn học")

            # Explicitly test deletes. Return True to distinguish a successful 204
            # (which has no body) from a failed test (test() returns None).
            if self.document_id:
                doc_id = self.document_id
                def delete_doc() -> bool:
                    self.api("DELETE", f"/api/v1/documents/{doc_id}", 204)
                    return True
                if self.test("Xóa tài liệu", delete_doc):
                    self.document_id = None
                    self.test("Tài liệu đã bị xóa", lambda: self.api("GET", f"/api/v1/documents/{doc_id}/download", 404))

            if self.note_id:
                note_id = self.note_id
                def delete_note() -> bool:
                    self.api("DELETE", f"/api/v1/notes/{note_id}", 204)
                    return True
                if self.test("Xóa ghi chú", delete_note):
                    self.note_id = None
                    self.test("Ghi chú đã bị xóa", lambda: self.api("PATCH", f"/api/v1/notes/{note_id}", 404, json={"title": "test"}))

            if self.course_id:
                course_id = self.course_id
                def delete_course() -> bool:
                    self.api("DELETE", f"/api/v1/courses/{course_id}", 204)
                    return True
                if self.test("Xóa môn học", delete_course):
                    self.course_id = None
                    self.test("Môn học đã bị xóa", lambda: self.api("GET", f"/api/v1/courses/{course_id}", 404))

        finally:
            self.cleanup()
            self.client.close()

        print(f"\n=== KẾT QUẢ: {self.passed} PASS | {self.failed} FAIL | {self.skipped} SKIP ===")
        print("Không có token, mật khẩu hoặc dữ liệu tài khoản được in ra.")
        return 0 if self.failed == 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Live API smoke tests for AI Study Assistant Foundation v0.1")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="Địa chỉ FastAPI đang chạy")
    parser.add_argument("--email", default="student.demo.2026@example.com", help="Email tài khoản thử nghiệm đã đăng ký")
    args = parser.parse_args()
    password = getpass.getpass("Mật khẩu tài khoản thử nghiệm (không hiện khi nhập): ")
    if not password:
        print("Chưa nhập mật khẩu, dừng kiểm thử.")
        return 2
    return Smoke(args.base_url).run(args.email, password)


if __name__ == "__main__":
    sys.exit(main())
