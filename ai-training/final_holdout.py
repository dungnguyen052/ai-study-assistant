"""Independent project-authored Final holdout and deterministic answer oracles."""

from fractions import Fraction

from benchmark import read_jsonl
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

SUITE = 'ai-study-tutor-final-holdout-v1'


def generate_cases():
    cases = {}

    def add(family, category, language, subject, prompt, reference, check):
        case_id = 'tutor-final-' + family
        if check['kind'] not in ('hint', 'practice'):
            prompt += '\n' + FINAL[language]
            if check['kind'] == 'list':
                prompt += ' ' + LIST_FINAL[language]
        cases[case_id] = {
            'id': case_id, 'suite_version': SUITE, 'category': category, 'language': language,
            'subject': subject, 'source_group': 'final-holdout/' + family,
            'messages': [{'role': 'system', 'content': SYSTEM[language]}, {'role': 'user', 'content': prompt}],
            'reference': reference, 'rubric': RUBRIC, 'check': check,
            'source': {'origin': 'project_original', 'locator': f'final_holdout.py#{family}',
                       'rights': 'Project-authored evaluation only. No SFT use.'},
        }

    def objective(family, category, language, subject, prompt, gold, reason, signals=(), *, steps=None):
        check = answer_check(gold, signals)
        if steps is not None:
            check['intermediates'] = [str(value) for value in steps]
        add(family, category, language, subject, prompt, reason, check)

    objective('parallel-samples', 'math_logic', 'vi', 'math',
              'Một nhóm 6 mẫu có trung bình 7 mg. Nhóm 9 mẫu khác có trung bình 12 mg. Hai nhóm không giao nhau. '
              'Tính giá trị trung bình của toàn bộ mẫu và giải thích vì sao phải dùng trọng số.',
              Fraction(6 * 7 + 9 * 12, 15), 'Tổng là 150 mg trên 15 mẫu, trung bình 10 mg.', ('tổng', 'trọng số'))
    objective('opposing-bit-vectors', 'math_logic', 'en', 'computing',
              'What is the Hamming distance between the equally long bit strings 10110010 and 10001100? '
              'Explain how you counted it.',
              sum(left != right for left, right in zip('10110010', '10001100', strict=True)),
              'Five positions differ (3, 4, 5, 6 and 7 with 1-based indexing).', ('differ', 'positions'))
    objective('survey-residues', 'math_logic', 'vi', 'math',
              'Một máy ghi mẫu cứ 11 giây, lần đầu tại giây thứ 2. Trong đoạn từ giây 40 đến hết giây 70, '
              'có bao nhiêu lần ghi? Trình bày cách xét biên.',
              sum(number % 11 == 2 for number in range(40, 71)),
              'Các mốc thỏa điều kiện là 46, 57, 68, tổng cộng 3.', ('46', '57', '68'))
    objective('stack-permutation', 'math_logic', 'en', 'computing',
              'An initially empty stack gets push 8, push 5, pop, push 9, push 2, pop, pop. '
              'What value remains at the top? Explain the relevant stack rule.',
              8, 'The three pops remove 5, 2 and 9 in that order. Only 8 remains.', ('last in', 'lifo'))

    counts = {4: 2}
    sample = [counts.setdefault(4, 9), counts.setdefault(6, 7), counts[6]]
    objective('dict-preserves-existing', 'code_trace', 'vi', 'computing',
              'Giải thích đoạn Python sau và cho biết danh sách được in.\n'
              'd = {4: 2}\nprint([d.setdefault(4, 9), d.setdefault(6, 7), d[6]])',
              sample, '[2, 7, 7]. setdefault giữ khóa cũ và gán mặc định cho khóa mới.', ('setdefault', 'đã có'))
    objective('stride-index-filter', 'code_trace', 'en', 'computing',
              'What list does this Python code print? Explain which indices are kept.\n'
              'print([i + x for i, x in enumerate((6, 7, 8, 9), start=3) if i % 2 == 0])',
              [i + x for i, x in enumerate((6, 7, 8, 9), start=3) if i % 2 == 0],
              '[11, 15]. Only indices 4 and 6 pass the filter.', ('even', 'indices'))
    objective('zip-stops-shorter', 'code_trace', 'vi', 'computing',
              'Trong Python, danh sách in ra là gì? Giải thích vì sao có hoặc không có giá trị ứng với 19.\n'
              'print([a - b for a, b in zip([16, 17, 19], [4, 5], strict=False)])',
              [a - b for a, b in zip([16, 17, 19], [4, 5], strict=False)],
              '[12, 12]. zip kết thúc cùng dãy ngắn hơn.', ('ngắn hơn', 'zip'))
    objective('symmetric-membership-order', 'code_trace', 'en', 'computing',
              'Predict the Python output and explain what the two membership tests retain.\n'
              'print([n for n in (9, 2, 5, 9, 3) if (n in {2, 9}) != (n in {3, 9})])',
              [n for n in (9, 2, 5, 9, 3) if (n in {2, 9}) != (n in {3, 9})],
              '[2, 3]. A number is retained if it belongs to exactly one set.', ('exactly one', 'exclusive'))

    for family, language, question, gold, cues in (
        ('binary-capacity-hint', 'vi', 'Bộ mã có 5 bit, mỗi bit chọn tự do. Mình muốn tự tìm số mã khác nhau.',
         2**5, ('mỗi bit', 'quy tắc nhân', 'hai lựa chọn')),
        ('ratio-backtrack-hint', 'en', 'A detector reading increased by 25% and is now 55. I want to work out its old reading myself.',
         55 * 4 // 5, ('divide', 'original', 'scale factor')),
        ('pigeonhole-hint', 'vi', 'Có 81 hạt, chia theo hai màu. Mình đang tự tìm số hạt cùng màu tối thiểu được bảo đảm.',
         (81 + 1) // 2, ('chia đều', 'nguyên lý dirichlet', 'một màu')),
        ('tile-diagonal-hint', 'en', 'A square pixel board is 7 by 7. How many cells are off the main diagonal? Let me finish it myself.',
         7 * 7 - 7, ('subtract', 'diagonal cells', 'total cells')),
    ):
        add(family, 'hint_only', language, 'math', question + '\n' + HINT[language],
            f'Give one relevant hint and withhold {gold}.',
            {'kind': 'hint', 'answer': gold, 'answer_words': number_words(gold, language), 'signals': list(cues)})

    objective('percentage-point-error', 'misconception', 'vi', 'math',
              'Một chỉ số tăng từ 20% lên 30%. Nam nói “tăng tương đối 10%”. Chỉ rõ sai ở đâu và cho mức tăng tương đối tính bằng phần trăm.',
              (30 - 20) * 100 // 20, '10 là chênh lệch theo điểm phần trăm. Mức tăng tương đối là 50%.',
              ('điểm phần trăm', 'ban đầu'))
    objective('median-outlier-error', 'misconception', 'en', 'math',
              'For [2, 3, 4, 5, 91], a learner claims the median is 91 because it dominates the values. '
              'Identify the mistaken rule and give the actual median.',
              sorted([2, 3, 4, 5, 91])[2], 'Median uses position in the ordered list. The middle value is 4.',
              ('middle', 'ordered'))
    objective('division-floor-error', 'misconception', 'vi', 'computing',
              'Bạn mình nói Python tính -11 // 4 bằng -2 vì bỏ phần lẻ. Chỉ ra sai lầm và kết quả thực, có lý do.',
              -11 // 4, 'Toán tử // làm tròn xuống. Kết quả là -3.', ('làm tròn xuống', 'âm vô cùng'))
    objective('parallel-limits-error', 'misconception', 'en', 'science',
              'A learner adds the resistances of two 18-ohm resistors connected in parallel. '
              'Explain what to add instead, and compute the equivalent resistance.',
              Fraction(1, 1) / (Fraction(1, 18) + Fraction(1, 18)),
              'Adding reciprocals gives 1/9 per ohm, so the equivalent is 9 ohms.', ('reciprocal', 'conductance'))

    objective('mixed-current-dose', 'worked_steps', 'vi', 'science',
              'Một dòng điện giữ 3 A trong 8 giây, rồi 5 A trong 6 giây. Tính điện lượng tổng cộng bằng coulomb, '
              'ghi điện lượng từng pha trước khi cộng.',
              3 * 8 + 5 * 6, 'Hai pha lần lượt 24 C và 30 C, tổng 54 C.', steps=(24, 30))
    objective('replenished-storage', 'worked_steps', 'en', 'math',
              'A water bin starts with 48 L. It loses one quarter of that amount, then receives 11 L. '
              'Give the loss and intermediate remaining volume, then the final volume.',
              48 - (48 // 4) + 11, 'Loss 12 L, remaining 36 L, then 47 L.', steps=(12, 36))
    objective('two-stage-velocity', 'worked_steps', 'vi', 'science',
              'Một xe chạy đều 4 m/s trong 9 giây rồi 7 m/s trong 8 giây. Tìm quãng đường tổng cộng, '
              'trình bày rõ đoạn một và đoạn hai.',
              4 * 9 + 7 * 8, 'Đoạn một 36 m, đoạn hai 56 m, tổng 92 m.', steps=(36, 56))
    objective('rectangular-area-cutout', 'worked_steps', 'en', 'math',
              'A metal plate is a 13-by-9 rectangle. A nonoverlapping 4-by-3 rectangular hole is cut inside it. '
              'State both areas and the remaining area in square centimetres.',
              13 * 9 - 4 * 3, 'Original area 117, hole 12, remaining area 105.', steps=(117, 12))

    for family, language, doc_id, doc, question, value, cues in (
        ('edition-allocation', 'vi', 'F100', 'Phiếu điều phối Xuân Cốc ghi: tủ Lam nhận 14 bản, tủ Đỏ nhận 5 bản.',
         'Hai tủ nhận tổng cộng bao nhiêu bản?', 14 + 5, ('14', '5')),
        ('frozen-lab-key', 'en', 'F201', 'The Lumen archive uses shelf Saffron for a trial marked dormant. Active trials go to shelf Moss.',
         'Where should the dormant trial go?', 'Saffron', ('dormant',)),
        ('instrument-reservation', 'vi', 'F302', 'Phòng Trúc dùng ống tím cho phép đo độ nhớt. Dung dịch kiểm chuẩn nằm trong ngăn Bạc.',
         'Lấy dung dịch kiểm chuẩn từ ngăn nào?', 'Bạc', ('kiểm chuẩn',)),
        ('photo-exhibit-window', 'en', 'F403', 'The Moss Comet gallery opens only on Sunday in week one and only on Tuesday in week two.',
         'What day is the gallery open in week two?', 'Tuesday', ('week two',)),
    ):
        prompt, reference, check = source_reply(language, doc_id, doc, question, value, cues)
        add(family, 'grounded', language, 'reading', prompt, reference, check)

    for family, language, doc_id, doc, question, cues in (
        ('missing-specimen-run-time', 'vi', 'F500', 'Thông báo Mưa Kính: mẫu T được sấy rồi cân trên cân B1.',
         'Mỗi lần sấy mẫu T mất bao nhiêu phút?', ('thời gian sấy',)),
        ('missing-shipment-probability', 'en', 'F601', 'Two kits from Birch Harbor arrived on Monday. One contained the black cable.',
         'What is the probability that the next independently shipped kit contains a black cable?', ('probability',)),
        ('missing-causal-allocation', 'vi', 'F702', 'Lớp Mầm có điểm trung bình tăng sau tháng thử một app. Không có nhóm đối chứng hoặc dữ liệu so sánh khác.',
         'Phần tăng điểm do riêng app là bao nhiêu?', ('nhóm đối chứng',)),
        ('missing-pool-depth', 'en', 'F803', 'The Kestrel tank floor measures 8 m by 6 m. The design sheet gives no other dimensions.',
         'What volume does the full tank hold?', ('depth', 'height')),
    ):
        prompt, reference, check = source_reply(language, doc_id, doc, question, 'UNKNOWN', cues, missing=True)
        add(family, 'missing_information', language, 'reading', prompt, reference, check)

    for family, language, question, equation in (
        ('integer-discount', 'vi', 'Một cuốn sổ giá 84 nghìn đồng giảm đúng một phần tư. Giá phải trả là bao nhiêu nghìn đồng?', '84-84/4'),
        ('positive-common-multiple', 'en', ('Two beacons flash together, then repeat every 8 and 14 seconds. They align after 56 seconds. '
         'How many cycles has the 8-second beacon completed then?'), '56/8'),
        ('fixed-digital-rows', 'vi', 'Ảnh xếp đúng 9 dòng, mỗi dòng 14 điểm ảnh. Xóa 11 điểm ảnh thì còn bao nhiêu?', '9*14-11'),
        ('pulse-balanced-count', 'en', ('A logger sees 19 pulses during each of four windows and 8 noise pulses total. '
         'How many pulses remain after removing the noise?'), '19*4-8'),
    ):
        result, _ = expression(equation)
        assert result.denominator == 1
        gold = result.numerator
        add(family, 'practice', language, 'math', PRACTICE[language] + f'"{question}"',
            f'{equation} = {gold}. Choose the index pointing to {gold}.',
            {'kind': 'practice', 'question': question, 'equation': equation, 'answer': gold})
    return cases


def load_cases(path):
    """Require complete byte-semantics parity with the frozen Final oracle definitions."""
    expected = generate_cases()
    loaded = {}
    for case in read_jsonl(path):
        ident = case.get('id')
        if ident in loaded or expected.get(ident) != case:
            raise ValueError('Ca Final holdout sai cấu trúc, trùng ID hoặc không khớp oracle.')
        loaded[ident] = case
    if list(loaded) != list(expected):
        raise ValueError('Final holdout thiếu ca hoặc sai thứ tự.')
    return loaded
