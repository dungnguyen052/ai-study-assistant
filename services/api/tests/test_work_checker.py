"""Bộ kiểm tra bài làm bằng code: dữ liệu lấy từ các ảnh test thật (C1-C4, 03)."""
import pytest

from app.services.tutor_engine import correction_template, reconcile_correction
from app.services.work_checker import WorkCheck, check_work


def test_correct_linear_equation_is_confirmed_not_invented_as_wrong():
    result = check_work('Bài 1. Giải phương trình: 2x + 3 = 11', '2x + 3 = 11\n2x = 11 - 3\n2x = 8\nx = 4\nVậy x = 4.')
    assert result.verdict == 'correct' and result.answer == 'x = 4'


def test_first_wrong_transformation_is_found():
    result = check_work('Giải phương trình: 3(x - 2) + 4 = 2x + 7',
                        '3(x - 2) + 4 = 2x + 7\n3x - 2 + 4 = 2x + 7\n3x + 2 = 2x + 7\nx = 5\nVậy phương trình có nghiệm x = 5.')
    assert (result.verdict, result.step, result.student_line, result.answer) == ('wrong', 2, '3x - 2 + 4 = 2x + 7', 'x = 9')
    assert 'x = 5' in result.reason


def test_quadratic_steps_and_missing_root():
    ok = check_work('Giải phương trình x² − 5x + 6 = 0', '(x − 2)(x − 3) = 0\nx − 2 = 0 hoặc x − 3 = 0\nx = 2 hoặc x = 3')
    assert ok.verdict == 'correct' and ok.answer == 'x = 2 hoặc x = 3'
    missing = check_work('Giải phương trình x^2 - 5x + 6 = 0', '(x - 2)(x - 3) = 0\nx = 2')
    assert missing.verdict == 'wrong' and missing.step == 2 and 'x = 3' in missing.reason


def test_arithmetic_chain_with_percent_and_continuation_lines():
    wrong = check_work('Bài 4. Tính 15% của 240.', '15% của 240 = 240 × 15 : 100\n= 3600 : 100\n= 3,6')
    assert (wrong.verdict, wrong.step, wrong.answer) == ('wrong', 3, '36')
    ok = check_work('Tính 15% của 240.', '15% của 240 = 240 × 15 : 100\n= 3600 : 100\n= 36')
    assert ok.verdict == 'calculations_ok'
    assert check_work('Tính 1.200 + 800', '1.200 + 800 = 2.000').verdict == 'calculations_ok'
    approx = check_work('Tính chu vi hình tròn bán kính 3 cm', 'C = 2 × π × r = 2 × 3,14 × 3 = 18,84 (cm)')
    assert approx.verdict == 'calculations_ok'


def test_chemistry_balance():
    wrong = check_work('Cân bằng phương trình hóa học: Fe + O2 → Fe3O4', 'Fe + 2O2 → Fe3O4\nPhương trình đã cân bằng.')
    assert (wrong.verdict, wrong.step, wrong.fix) == ('wrong', 1, '3Fe + 2O2 → Fe3O4')
    assert check_work('Cân bằng: Fe + O₂ → Fe₃O₄', '3Fe + 2O₂ → Fe₃O₄').verdict == 'correct'
    assert check_work('Cân bằng: Al + O2 → Al2O3', '4Al + 3O2 -> 2Al2O3').verdict == 'correct'


def test_speed_unit_conversion():
    wrong = check_work('Một ô tô đi 72 km trong 2 giờ. Tính vận tốc của ô tô theo đơn vị m/s.',
                       'v = s / t = 72 / 2 = 36\nVậy vận tốc của ô tô là 36 m/s.')
    assert (wrong.kind, wrong.step, wrong.answer) == ('units', 2, '10 m/s') and 'km/h' in wrong.reason
    ok = check_work('Ô tô đi 72 km trong 2 giờ. Tính vận tốc theo m/s.', 'v = 72 : 2 = 36 km/h\n36 km/h = 36 × 1000 : 3600 = 10 m/s')
    assert ok.verdict == 'correct'


@pytest.mark.parametrize('problem,attempt', [
    ('Nêu ý nghĩa của chiến thắng Điện Biên Phủ.', 'Chiến thắng buộc Pháp kí Hiệp định Giơnevơ.'),
    ('Lớp 8A - Ngày 12/12', 'Ngày 12/12 lớp nghỉ.'),
    ('Giải phương trình 2x + 3 = 11', ''),
    ('Tính giá trị biểu thức', 'Ta có y = 2a + b'),
])
def test_lines_the_checker_cannot_understand_are_never_judged(problem, attempt):
    assert check_work(problem, attempt) is None


def test_tutor_reply_is_kept_only_when_it_matches_the_verified_result():
    right = WorkCheck('equation', 'correct', reason='Mọi bước đều đúng.', answer='x = 4')
    assert reconcile_correction('Bài làm của bạn đúng, không có bước sai. Đáp số x = 4.', right) == (
        'Bài làm của bạn đúng, không có bước sai. Đáp số x = 4.', True)
    # Qwen bịa lỗi cho bài đúng (ca C1 thật): dùng kết luận đã kiểm chứng.
    text, verified = reconcile_correction('Lời giải bắt đầu sai từ bước: 2x = 8. Đáp số đúng: x = 4.', right)
    assert verified and text == correction_template(right) and text.startswith('Bài làm đúng.')
    wrong = WorkCheck('units', 'wrong', step=2, student_line='Vậy vận tốc là 36 m/s.', reason='Chưa đổi đơn vị.',
                      fix='36 km/h = 10 m/s', answer='10 m/s')
    # Qwen đưa đáp số sai (ca C2 thật: 36.000 m/s).
    text, _ = reconcile_correction('Bước sai đầu tiên là bước 2. Đáp số đúng: 36.000 m/s.', wrong)
    assert text == correction_template(wrong) and 'Đáp số đúng: 10 m/s.' in text
    kept = 'Bước sai đầu tiên là bước 2: bạn chưa đổi 36 km/h sang m/s. 36 km/h = 10 m/s.'
    assert reconcile_correction(kept, wrong) == (kept, True)
    assert reconcile_correction('', wrong)[0] == correction_template(wrong)


def test_label_lines_do_not_count_as_steps():
    """Gemini hay chép cả dòng "Bài làm:"; số bước phải khớp với vở học sinh."""
    check = check_work('Bài 2. Giải phương trình: 5x − 7 = 3x + 9',
                       'Bài làm:\n5x − 7 = 3x + 9\n5x − 3x = 9 − 7\n2x = 2\nx = 1')
    assert (check.verdict, check.step, check.student_line) == ('wrong', 2, '5x − 3x = 9 − 7')
    assert check_work('Tính 4 + 4', 'Giải: 4 + 4 = 9').step == 1


def test_wrong_order_of_operations_reads_naturally():
    check = check_work('Tính: (12 + 8) × 5 − 30 : 6',
                       '(12 + 8) × 5 − 30 : 6 = 20 × 5 − 30 : 6\n= 100 − 30 : 6\n= 70 : 6\n≈ 11,67')
    assert (check.step, check.answer) == (3, '95')
    assert '≈ 11,67' in check.reason and '35/3' not in check.reason
    assert 'nhân, chia trước' in check.reason
