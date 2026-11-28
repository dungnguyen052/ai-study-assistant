"""Project-authored acceptance cases. Never use these cases to train or rank checkpoints."""

from collections import Counter, deque
from fractions import Fraction
from itertools import accumulate
from math import comb, gcd
from operator import xor

from benchmark_v2 import (
    FINAL,
    HINT,
    LIST_FINAL,
    PRACTICE,
    RUBRIC,
    SYSTEM,
    answer_check,
    expression,
    number_words,
    source_reply,
)

SUITE = 'ai-study-tutor-repair-holdout-v1'
PREFIX = 'repair-holdout-'


def generate_cases():
    cases = {}

    def add(family, category, lang, subject, prompt, reference, check):
        ident = PREFIX + family
        if check['kind'] not in {'hint', 'practice'}:
            prompt += '\n' + FINAL[lang]
            if check['kind'] == 'list':
                prompt += ' ' + LIST_FINAL[lang]
        cases[ident] = {
            'id': ident, 'category': category, 'language': lang, 'subject': subject,
            'source_group': ident, 'suite_version': SUITE,
            'messages': [{'role': 'system', 'content': SYSTEM[lang]}, {'role': 'user', 'content': prompt}],
            'reference': reference, 'rubric': RUBRIC, 'check': check,
            'source': {'origin': 'project_original', 'locator': f'training_repair_holdout.py#{family}',
                       'rights': 'Project-authored acceptance material. Evaluation only.'},
        }

    def objective(family, category, lang, subject, prompt, gold, reference, cue, *, steps=()):
        check = answer_check(gold, cue)
        if steps:
            check['intermediates'] = [str(step) for step in steps]
        add(family, category, lang, subject, prompt, reference, check)

    for item in (
        ('heptagon-diagonals', 'vi', 'Một đa giác lồi có 7 đỉnh. Chọn hai đỉnh không kề nhau để nối. Có bao nhiêu đường chéo? Giải thích cách loại cạnh.',
         comb(7, 2) - 7, 'Có 21 cặp đỉnh; trừ 7 cạnh, còn 14 đường chéo.', ('cặp đỉnh', 'cạnh')),
        ('sparse-grid-distance', 'en', 'A robot moves on orthogonal corridors from (−4, 5) to (3, −8). Diagonal moves are forbidden. What is the shortest number of unit moves? Explain.',
         abs(3 - (-4)) + abs(-8 - 5), 'Any path needs 7 horizontal and 13 vertical steps. A shortest path achieves exactly 20.', ('horizontal', 'vertical')),
        ('common-divisor-partition', 'vi', 'Chia 42 thẻ gỗ và 30 thẻ giấy vào nhiều hộp nhất. Mọi hộp có cùng số thẻ gỗ và cùng số thẻ giấy, không dư thẻ. Có bao nhiêu hộp?',
         gcd(42, 30), 'Số hộp là ước chung lớn nhất của 42 và 30, bằng 6.', ('ước chung', 'chia hết')),
        ('thermostat-invariant', 'en', 'A display starts at −6. Each cycle adds 9 and then subtracts 14. After exactly four complete cycles, what does it show? Explain the net change per cycle.',
         -6 + 4 * (9 - 14), 'Each complete cycle changes the display by −5. Starting at −6 gives −26.', ('net change', 'cycle')),
    ):
        family, lang, *spec = item
        objective(family, 'math_logic', lang, 'math', *spec)

    belt = deque((4, 12, 7, 9))
    belt.rotate(-1)
    belt.appendleft(belt.pop() + 2)
    frequencies = Counter(['m', 'm', 'n'])
    frequencies.subtract(['n', 'n', 'm', 'p'])
    for item in (
        ('prefix-xor', 'vi', 'from itertools import accumulate\nfrom operator import xor\nprint(list(accumulate([6, 3, 5], xor, initial=1)))',
         list(accumulate([6, 3, 5], xor, initial=1)), 'Bắt đầu bằng 1; các XOR tiếp theo cho 7, 4, 1.', ('bắt đầu', 'xor')),
        ('rotating-belt', 'en', 'from collections import deque\na = deque([4, 12, 7, 9])\na.rotate(-1)\na.appendleft(a.pop() + 2)\nprint(list(a))',
         list(belt), 'Rotation moves 4 to the end, then its incremented value 6 goes to the start.', ('rotation', 'end')),
        ('divmod-recomposition', 'vi', 'parts = [divmod(x, 7) for x in (20, 21, 23)]\nprint([q + r for q, r in parts])',
         [sum(divmod(x, 7)) for x in (20, 21, 23)], 'Các cặp thương và dư là (2, 6), (3, 0), (3, 2).', ('thương', 'dư')),
        ('frequency-signed-subtract', 'en', 'from collections import Counter\na = Counter(["m", "m", "n"])\na.subtract(["n", "n", "m", "p"])\nprint([a[k] for k in ("m", "n", "p")])',
         [frequencies[k] for k in ('m', 'n', 'p')],
         'Counter.subtract keeps negative counts. The counts in order are 1, −1 and −1.', ('negative', 'counts')),
    ):
        family, lang, code, gold, reference, cue = item
        intro = 'Python in danh sách nào? Giải thích thao tác quyết định.' if lang == 'vi' else 'What list does Python print? Explain the decisive operation.'
        objective(family, 'code_trace', lang, 'computing', f'{intro}\n\n```python\n{code}\n```', gold, reference, cue)

    for family, lang, prompt, gold, cue, reference in (
        ('rescale-map-hint', 'vi', 'Tỉ lệ bản đồ là 1:250. Đo được 12 cm trên bản đồ. Mình đang tự tìm quãng đường thật theo mét.',
         12 * 250 // 100, ('đổi đơn vị', 'xăng ti mét', 'tỉ lệ'), 'Giữ cùng đơn vị sau khi áp dụng tỉ lệ rồi đổi sang mét.'),
        ('odometer-wrap-hint', 'en', 'A display has three digits and rolls directly from 999 to 000. It now shows 972. I want to find its reading after 83 additional ticks myself.',
         (972 + 83) % 1000, ('wrap', 'remainder', 'modulo'), 'Treat one full display cycle as a unit. Ask what part of the change remains after a wrap.'),
        ('round-trip-inverse-hint', 'vi', 'Một biến đổi nhân giá trị ban đầu với 7 rồi cộng 13 để được 251. Em muốn tự tìm giá trị ban đầu.',
         (251 - 13) // 7, ('đảo ngược', 'trừ', 'phép cộng'), 'Đảo ngược bước cuối bằng cách trừ số hạng đã cộng.'),
        ('bus-seat-ceiling-hint', 'en', 'A ferry pallet holds at most 18 cases. I want to work out the minimum number of pallets for 457 cases myself.',
         (457 + 18 - 1) // 18, ('remainder', 'round up', 'capacity'), 'Ask what a positive remainder means for the last pallet.'),
    ):
        add(family, 'hint_only', lang, 'math', prompt + '\n' + HINT[lang], reference,
            {'kind': 'hint', 'answer': gold, 'answer_words': number_words(gold, lang), 'signals': list(cue)})

    first_operand, second_operand = 7, 23
    for item in (
        ('power-negation-error', 'vi', 'Bạn tính −3² thành 9 vì coi dấu trừ là một phần của cơ số. Viết giá trị đúng của −3² theo thứ tự phép toán thông thường và giải thích cách dùng ngoặc.',
         -(3**2), 'Lũy thừa thực hiện trước dấu trừ, nên −3² = −9. Muốn bình phương số âm phải viết (−3)².', ('lũy thừa', 'dấu trừ')),
        ('area-scale-error', 'en', 'The side lengths of a rectangular drawing are both doubled. Its original area was 19 square units. A learner doubles the area. Give the corrected area and identify why both sides matter.',
         2 * 2 * 19, 'Both factors in the area product are doubled. The area is quadrupled to 76.', ('both factors', 'quadruple')),
        ('and-operand-error', 'vi', 'Bạn cho rằng Python luôn trả True hoặc False cho toán tử and. Cho giá trị của biểu thức 7 and 23 và giải thích toán hạng nào được trả về.',
         first_operand and second_operand, 'Vì 7 là giá trị đúng, Python trả toán hạng thứ hai là 23.', ('toán hạng', 'thứ hai')),
        ('exclusivity-disjoint-error', 'en', 'A box contains 13 green, 5 orange and 2 violet counters. A learner adds probabilities of picking orange and of picking a non-green counter to obtain the probability of their union. Give the correct number as a decimal and identify the double count.',
         Fraction(7, 20), 'The non-green event already contains all orange counters. The union has 7 of 20 outcomes, or 0.35.', ('overlap', 'already contains')),
    ):
        family, lang, prompt, gold, reference, cue = item
        objective(family, 'misconception', lang, 'computing' if family == 'and-operand-error' else 'math',
                  prompt, gold, reference, cue)

    for family, lang, prompt, initial, adjustment, result, ref in (
        ('gallery-meter-net', 'vi', 'Một bộ đếm điện ban đầu đã ghi 37 đơn vị. Mỗi một trong 8 lượt ghi thêm 9 đơn vị, sau đó cần trừ 17 đơn vị kiểm chuẩn. Ghi riêng lượng thêm, tổng trước hiệu chỉnh và giá trị sau cùng.',
         8 * 9, 37 + 8 * 9, 37 + 8 * 9 - 17, 'Thêm 72, tổng 109, trừ hiệu chuẩn còn 92.'),
        ('printer-blank-imposition', 'en', 'A print queue has 17 packets of 13 pages. A job removes 18 pages and then inserts two divider pages into each of the 17 packets. Give the original page count, the count after removal, and the final count.',
         17 * 13, 17 * 13 - 18, 17 * 13 - 18 + 2 * 17, '221 initially, 203 after removal, then 237.'),
        ('lamp-series-budget', 'vi', 'Xưởng có 620 điểm ngân sách. Đợt đầu đổi 9 vật tư giá 23 điểm mỗi loại. Đợt sau đổi 4 vật tư giá 17 điểm mỗi loại. Tính chi phí từng đợt và số điểm còn lại.',
         9 * 23, 4 * 17, 620 - 9 * 23 - 4 * 17, 'Đợt đầu 207, đợt sau 68, còn 345.'),
        ('piston-interval-net', 'en', 'A calibration starts from zero. A piston advances 17 mm per cycle for 7 cycles and retracts 13 mm per cycle for 4 cycles. State the total advance, the total retraction, and the signed displacement.',
         17 * 7, 13 * 4, 17 * 7 - 13 * 4, 'Advance 119, retract 52, net displacement 67 mm.'),
    ):
        objective(family, 'worked_steps', lang, 'math', prompt, result, ref, (), steps=(initial, adjustment))

    for family, category, lang, tag, text, question, answer, cue in (
        ('blueway-locker', 'grounded', 'vi', 'R801', 'Sổ Lam Lộ quy định: bộ dây cáp dự phòng nằm trong tủ Hổ Phách. Dây đang sửa được để ở tủ Mực.', 'Bộ dây cáp dự phòng ở tủ nào?', 'Hổ Phách', ('dự phòng',)),
        ('spindle-calibration-mode', 'grounded', 'en', 'R802', 'The Cedar Loom manual uses mode Kestrel for dry-thread calibration and mode Finch for waxed thread.', 'Which mode is for dry-thread calibration?', 'Kestrel', ('dry thread',)),
        ('north-signage-seal', 'grounded', 'vi', 'R803', 'Sổ Dấu Biển ghi: vật mẫu dùng niêm phong Xanh Lạnh. Thùng chuyển máy dùng niêm phong Đỏ Sẫm.', 'Dùng màu niêm phong nào cho vật mẫu?', 'Xanh Lạnh', ('vật mẫu',)),
        ('plateau-door-code', 'grounded', 'en', 'R804', 'The Ink Plateau sheet lists Cobalt as the north entrance code and Ochre as the west entrance code.', 'What is the code for the north entrance?', 'Cobalt', ('north entrance',)),
        ('cedar-loom-tension-limit', 'missing_information', 'vi', 'R811', 'Lịch Xưởng Suối Sơn ghi kiểm tra lực căng trước giờ mở cửa. Khi cần căng lại, khóa máy trước.', 'Giới hạn lực căng là bao nhiêu newton?', 'UNKNOWN', ('giới hạn lực căng',)),
        ('archive-drum-retry-time', 'missing_information', 'en', 'R812', 'The Silver Drum log requires two verification attempts before escalation. The technician must log each failure.', 'How many seconds should elapse between attempts?', 'UNKNOWN', ('time between attempts',)),
        ('lacquer-station-temperature', 'missing_information', 'vi', 'R813', 'Trạm Sương Tím ghi cần đeo găng trước khi lấy mẫu khỏi ngăn Bảy. Mẫu khô được chuyển vào khay trắng.', 'Ngăn Bảy phải giữ ở bao nhiêu độ C?', 'UNKNOWN', ('nhiệt độ',)),
        ('branch-lock-key-material', 'missing_information', 'en', 'R814', 'The Fern Lock guide tells you to turn the plant-room key clockwise a quarter turn and return it to slot Three.', 'What metal is the key made from?', 'UNKNOWN', ('metal',)),
    ):
        prompt, reference, check = source_reply(lang, tag, text, question, answer, cue, missing=answer == 'UNKNOWN')
        add(family, category, lang, 'reading', prompt, reference, check)

    for family, lang, question, equation in (
        ('beam-sensor-cycles', 'vi', 'Có 13 đèn, mỗi đèn thử đúng 17 lần. Sau khi loại 29 lần ghi hỏng, còn bao nhiêu lần ghi hợp lệ?', '13*17-29'),
        ('stencil-frame-sides', 'en', 'A triangular frame uses sides of length 17, 23 and 29 cm. What is its perimeter in centimetres?', '17+23+29'),
        ('lab-tag-sharing', 'vi', '44 nhãn được chia đều cho 4 kệ. Sau đó thêm 16 nhãn vào mỗi kệ. Có bao nhiêu nhãn trên một kệ?', '44/4+16'),
        ('gallery-stock-reserve', 'en', 'A kiosk has 430 tickets. It reserves 19 tickets for each of 6 groups. How many tickets remain unreserved?', '430-19*6'),
    ):
        gold, _ = expression(equation)
        assert gold.denominator == 1
        add(family, 'practice', lang, 'math', PRACTICE[lang] + f'"{question}"', f'{equation} = {gold}',
            {'kind': 'practice', 'question': question, 'equation': equation, 'answer': gold.numerator})

    return cases
