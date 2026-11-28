"""Small, project-authored Vietnamese tutor set with independently checked golds."""

import csv
import inspect
import json
import unicodedata
from datetime import date
from fractions import Fraction
from io import StringIO
from statistics import median
from textwrap import dedent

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
from dataset import record_error
from train_sft import digest_bytes, json_bytes
from training_repair_eval import score_response

REVISION = 'repair-v2-fixtures-v1'
SOURCE = 'project-repair-v2'
LANGUAGE = 'vi'
RIGHTS = 'Project-original'
PREFIX = 'repair-v2-derived-'
AI_GROUNDED_REPLIES = {
    'indoor-scales-alignment': 'Theo {citation}, trước lượt đo cần chỉnh cân về vạch số 0 để bắt đầu đo từ mốc chuẩn.',
    'language-club-certification': (
        '{citation} chỉ ghi lịch sinh hoạt của các nhóm, không ghi việc cấp chứng nhận tiếng Pháp cho thành viên. '
        'Vì thiếu thông tin xác nhận việc cấp chứng nhận nên không thể kết luận.'
    ),
    'observatory-travel-cost': (
        '{citation} chỉ ghi đặc điểm của hai lượt tham quan, không cung cấp giá vé xe buýt hoặc thông tin tuyến xe '
        'đến đài quan sát. Vì thiếu dữ kiện giá vé, không thể tính số tiền xe buýt.'
    ),
}
AI_REPAIRED_FAMILIES = frozenset((*AI_GROUNDED_REPLIES, 'ratio-parts-versus-total'))


def count_then_stop():
    seen = []

    def usable(size):
        seen.append(size)
        return size >= 4

    result = any(usable(size) for size in (1, -2, 6, 8))
    return [int(result), *seen]


def stable_priority_queue():
    # Mỗi cặp gồm (phiếu, độ khẩn). Mức khẩn cao hơn đứng trước.
    tickets = [(420, 3), (104, 1), (280, 3), (619, 5)]
    return [ticket for ticket, _ in sorted(tickets, key=lambda row: -row[1])]


def enumerate_before_screening():
    seconds = [15, -1, 61, 0, 38]
    return [position for position, seconds_used in enumerate(seconds, start=201) if seconds_used <= 0]


def frozen_function_reference():
    getters = [lambda offset=offset: offset + 16 for offset in (3, -4, 6)]
    offset = 110
    return [fn() for fn in getters] + [offset]


def longest_pair_missing():
    from itertools import zip_longest

    totals = [sum(pair) for pair in zip_longest((17, 0), (8, -3, 40), fillvalue=0)]
    return totals + [len(list(zip_longest((), (), fillvalue=0)))]


def fresh_nested_values():
    levels = {'buồn': [1], 'vui': [2, 3]}
    memo = {key: values.copy() for key, values in levels.items()}
    memo['buồn'].extend([5, 9])
    memo['vui'].clear()
    return [len(levels['buồn']), len(memo['buồn']), len(levels['vui']), len(memo['vui'])]


def code_specs():
    return (
        ('lazy-predicate-trace', count_then_stop, [1, 1, -2, 6], 'lời gọi vị từ nào được chạy',
         'Bộ phát thử lần lượt 1, −2 rồi 6. Hai lượt đầu không đạt ngưỡng. Khi gặp 6, `any` dừng nên không thử 8. Kết quả đúng được đổi thành 1.',
         ('bộ phát', 'dừng')),
        ('stable-queue-ties', stable_priority_queue, [619, 420, 280, 104], 'hai phiếu cùng độ khẩn đứng theo thứ tự nào',
         'Khóa là số đối của độ khẩn nên mức 5 lên trước mức 3. Hai phiếu mức 3 giữ thứ tự nhập 420 rồi 280 vì `sorted` ổn định. Mức 1 đứng cuối.',
         ('độ khẩn', 'ổn định')),
        ('enumeration-before-filter', enumerate_before_screening, [202, 204], 'vị trí được đánh số trước hay sau khi lọc',
         '`enumerate` cấp mã từ 201 cho toàn bộ dãy, rồi điều kiện giữ số âm và số 0. Các lượt đó đã mang mã 202 và 204 nên không đánh lại mã.',
         ('cấp mã', 'số 0')),
        ('default-argument-capture', frozen_function_reference, [19, 12, 22, 110], 'tham số mặc định giữ giá trị ở thời điểm nào',
         'Mỗi lambda lấy giá trị mặc định lúc lambda được tạo. Cộng lần lượt 16 với 3, −4 và 6 cho ba kết quả đầu. Phần tử cuối lấy biến ngoài sau khi gán 110.',
         ('mặc định', 'lúc')),
        ('zip-longest-empty', longest_pair_missing, [25, -3, 40, 0], 'dãy ngắn và trường hợp cả hai dãy rỗng được xử lý ra sao',
         '`zip_longest` ghép (17, 8), (0, −3) rồi (0, 40) vì dãy bên trái đã hết. Hai dãy cùng rỗng không sinh cặp nào, nên số cặp của lần gọi sau là 0.',
         ('ghép', 'rỗng')),
        ('copy-nested-lists', fresh_nested_values, [1, 3, 2, 0], 'điều gì xảy ra khi xóa hết phần tử của một bản sao',
         'Mỗi danh sách bên trong đã được sao chép riêng. Thêm hai giá trị làm bản sao đầu dài 3, trong khi bản gốc vẫn dài 1. Xóa bản sao sau giữ nguyên hai giá trị gốc.',
         ('sao chép', 'bản gốc')),
    )


def grounded_specs(*, ai_reviewed=False):
    # Structured, fictional local facts provide the oracle. No external document is represented here.
    return (
        ('evening-lab-checkout', 'Biên bản mượn bộ đo ở phòng thực hành hư cấu',
         {'Hộp máy đang mượn': 'ngăn Khương', 'Hộp máy đã trả': 'ngăn Vân'},
         'Hộp máy đã trả', 'Bộ đo vừa hoàn lại cần được xếp ở đâu?', False),
        ('caption-retention', 'Quy trình phụ đề của nhóm làm phim hư cấu',
         {'Bản phụ đề trước duyệt': 'giữ bảy ngày', 'Bản phụ đề đã chốt': 'giữ một học kỳ'},
         'Bản phụ đề đã chốt', 'Bản phụ đề chính thức được lưu bao lâu?', False),
        ('paper-reuse-selection', 'Bảng phân loại giấy tại lớp thủ công hư cấu',
         {'Giấy có vết dầu': 'thùng Dừa', 'Giấy chỉ bị gấp mép': 'thùng Trúc'},
         'Giấy chỉ bị gấp mép', 'Tờ giấy không dính dầu, chỉ gấp mép, được bỏ vào thùng nào?', False),
        ('indoor-scales-alignment', 'Mô tả điểm cân trong trò đo khối lượng hư cấu',
         {'Trước lượt đo': 'chỉnh cân về vạch số 0' if ai_reviewed else 'đặt cân về vạch rỗng',
          'Sau lượt đo': 'trả quả cân vào khay'},
         'Trước lượt đo', 'Phải làm gì với chiếc cân trước khi cân vật?', False),
        ('ceramic-crate-capacity', 'Phiếu vận chuyển gốm của xưởng mô phỏng',
         {'Hộp nhỏ': 'dùng cho đĩa', 'Hộp dài': 'dùng cho bình'},
         'Khối lượng tối đa của hộp dài', 'Hộp dài chịu được nhiều nhất bao nhiêu kilôgam?', True),
        ('language-club-certification', 'Bảng giờ sinh hoạt của một câu lạc bộ giả định',
         {'Nhóm đọc kịch': 'tập vào chiều thứ hai', 'Nhóm học từ mới': 'tập vào sáng thứ năm'},
         'việc cấp chứng nhận tiếng Pháp cho thành viên' if ai_reviewed else 'Chứng nhận năng lực tiếng Pháp',
         'Có thể dùng bảng này để khẳng định thành viên đã được cấp chứng nhận tiếng Pháp hay không?', True),
        ('observatory-travel-cost', 'Phiếu lượt vào một đài quan sát mô phỏng',
         {'Lượt tham quan trưa': 'có hướng dẫn viên', 'Lượt tham quan tối': 'có chỗ đặt ống kính'},
         'giá vé xe buýt' if ai_reviewed else 'Chi phí đi đến đài quan sát',
         'Từ phiếu này, tính giúp mình số tiền xe buýt để đến đài quan sát.', True),
        ('greenhouse-water-pump', 'Hướng dẫn kiểm tra một máy tưới mô phỏng',
         {'Trước khi bơm': 'mở van cấp', 'Khi kết thúc': 'ghi tình trạng van vào sổ'},
         'Điện áp định mức', 'Máy tưới cần nguồn có điện áp bao nhiêu vôn?', True),
    )


def checked_arithmetic(spec):
    calculation, gold = spec
    parsed = expression(calculation)
    if parsed is None or parsed[0] != gold:
        raise ValueError(f'Arithmetic disagrees with independent rule: {calculation}.')
    return gold


def arithmetic_specs(*, ai_reviewed=False):
    return (
        ('data-scale-multiplier', 'concept', 'computing',
         'Một ảnh cũ có 12 cột, 5 hàng điểm ảnh. Ảnh mới dài gấp đôi theo chiều cột, giữ nguyên số hàng. Vì sao số điểm ảnh chỉ gấp đôi? Tính số điểm ảnh mới.',
         ('(12*2)*5', sum(12 * 2 for _ in range(5))),
         'Ta chỉ nhân số cột với 2, mỗi hàng mới có 24 điểm ảnh. Có 5 hàng như trước, mỗi điểm thuộc đúng một hàng. Chỉ khi cả hai chiều cùng gấp đôi số điểm mới gấp bốn.',
         ('số cột', 'hàng')),
        ('inventory-net-vs-gross', 'concept', 'economics',
         'Mỗi cuốn vở bán giá 18 nghìn đồng. Chi phí nhập và phí bao gói mỗi cuốn lần lượt là 11 và 2 nghìn đồng. Vì sao doanh thu khác phần lãi? Tính lãi trên mỗi cuốn.',
         ('18-11-2', sum((18, -11, -2))),
         'Doanh thu là khoản thu từ người mua. Phần lãi ở đây là phần còn lại sau khi trừ cả tiền nhập và tiền bao gói, theo các khoản chi mà đề đã nêu.',
         ('doanh thu', 'bao gói')),
        ('mean-of-rates-context', 'concept', 'math',
         'Một người đi 48 km trong giờ đầu và 44 km trong hai giờ tiếp theo. Vì sao không lấy trung bình cộng của vận tốc hai chặng? Tính vận tốc trung bình cả chuyến.',
         ('(48+44)/(1+2)', Fraction(sum((48, 44)), sum((1, 2)))),
         'Hai chặng dài thời gian khác nhau. Lấy trung bình cộng của hai vận tốc sẽ cho mỗi chặng trọng số bằng nhau, dù chặng sau chiếm hai giờ. Tính tổng quãng đường chia tổng thời gian.',
         ('tổng quãng đường', 'thời gian')),
        ('packet-correction-accounting', 'worked_steps', 'math',
         'Em cần đóng 238 tờ vào các tập. Sau khi phát hiện 19 tờ in lỗi, em in bù 7 tờ. Mỗi tập đủ có 11 tờ. Tính số tập đủ và giải thích vì sao không làm tròn lên.',
         ('(238-19+7-6)/11', (238 - 19 + 7) // 11),
         'Sau khi loại tờ lỗi và thêm tờ in bù, có 226 tờ. Chia 226 cho 11 được thương 20, dư 6. Chỉ các tập đủ 11 tờ mới được tính nên phần dư không tạo thêm một tập.',
         ('thương', 'dư')),
        ('set-aside-daily-output', 'worked_steps', 'math',
         'Nhóm chuẩn bị 98 bộ thẻ từ vựng và làm thêm 17 bộ mỗi ngày trong 4 ngày. Cuối tuần lấy riêng 24 bộ để kiểm tra. Tính số bộ còn để phát. Trình bày theo ba bước.',
         ('98+17*4-24', sum((98, *([17] * 4), -24))),
         'Bốn ngày thêm 4 × 17 = 68 bộ. Cộng với 98 bộ ban đầu được 166 bộ. Giữ riêng 24 bộ nên còn 166 − 24 = 142 bộ để phát.',
         ('ban đầu', 'giữ riêng')),
        ('fill-mark-ocean-sample', 'worked_steps', 'science',
         'Một ống mẫu đang có 6 mL dung dịch. Thêm 19 lần, mỗi lần 4 mL. Sau khi trộn lấy ra 15 mL để đo. Giải từng bước để tìm thể tích cuối trong ống.',
         ('6+19*4-15', sum((6, *([4] * 19), -15))),
         'Mỗi lần thêm 4 mL, tất cả thêm 76 mL. Gộp với 6 mL sẵn có là 82 mL trước khi lấy mẫu. Lấy ra 15 mL thì còn 67 mL.',
         ('trước khi lấy mẫu', 'thể tích')),
        ('inverse-percent-denominator', 'misconception', 'math',
         'Áo giảm giá 20% nên còn 72 nghìn đồng. Bạn em tính giá gốc bằng lấy 72 cộng thêm 20% của 72. Chỉ rõ sai ở đâu và tính đúng giá gốc.',
         ('72*100/(100-20)', Fraction(72, Fraction(4, 5))),
         'Tỉ lệ giảm được tính trên giá gốc, nên 72 nghìn bằng 80% của giá gốc. Việc cộng 20% của 72 lấy sai số tiền làm mốc. Chia 72 cho 0,8 để tìm giá gốc.',
         ('giá gốc', 'làm mốc')),
        ('ratio-parts-versus-total', 'misconception', 'math',
         'Có 84 điểm chia cho hai đội theo tỉ lệ 3:4. Một bạn bảo đội thứ nhất nhận 3/4 của 84. Sửa hiểu lầm và tính điểm đội thứ nhất.',
         ('84*3/(3+4)', sum([84 // 7] * 3)),
         ('Tỉ lệ 3:4 nghĩa là đội thứ nhất nhận 3 phần, đội thứ hai nhận 4 phần, tổng cộng 7 phần. '
          'Vì vậy đội thứ nhất nhận 3/7 của 84, không phải 3/4. Tính 84 ÷ 7 × 3 = 36 điểm.' if ai_reviewed
          else 'Số 4 là phần của đội thứ hai. Tổng số phần là 3 + 4 = 7 nên một phần bằng 84 chia 7. Đội thứ nhất nhận ba phần, tức 36 điểm.'),
         ('tổng cộng 7 phần' if ai_reviewed else 'tổng số phần', 'đội thứ hai')),
        ('elapsed-cross-hour', 'misconception', 'math',
         'Bài hát bắt đầu lúc 10 giờ 47 phút và kết thúc lúc 11 giờ 13 phút. Em lấy 47 − 13 được 34 phút. Giải thích lỗi và tính số phút đúng.',
         ('(60-47)+13', len(range(10 * 60 + 47, 11 * 60 + 13))),
         'Hai số phút ở hai giờ khác nhau. Từ 10:47 đến 11:00 là 13 phút và từ 11:00 đến 11:13 thêm 13 phút. Cần cộng hai đoạn thời gian liên tiếp.',
         ('hai giờ', 'cộng')),
        ('frequency-without-offset', 'misconception', 'science',
         'Trong 9 giây đầu, con lắc hoàn tất 27 dao động. Bạn em nói chu kỳ là 27 chia 9 giây. Sửa lỗi bằng đơn vị và tìm thời gian cho một dao động.',
         ('9/27', Fraction(1, Fraction(27, 9))),
         '27 chia 9 cho biết số dao động trong một giây. Chu kỳ hỏi ngược lại, tức số giây cho một dao động, nên lấy thời gian toàn khoảng chia số dao động.',
         ('chu kỳ', 'một dao động')),
        ('weighted-course-work', 'worked_steps', 'education',
         'Điểm bài tập là 72, điểm thuyết trình là 84, điểm báo cáo là 90 trên thang 100. Ba phần lần lượt chiếm 25%, 25%, 50%. Hãy tính từng đóng góp và tổng điểm.',
         ('72/4+84/4+90/2', sum((72 * Fraction(1, 4), 84 * Fraction(1, 4), 90 * Fraction(1, 2)))),
         'Bài tập đóng góp 18 điểm vì chiếm một phần tư. Thuyết trình đóng góp 21 điểm với cùng trọng số. Báo cáo chiếm một nửa nên thêm 45 điểm. Cộng các phần đã quy về cùng thang.',
         ('trọng số', 'đóng góp')),
        ('energy-versus-power', 'concept', 'science',
         'Trong mô hình lý tưởng, thiết bị giữ công suất 180 W và chạy đúng 45 phút. Vì sao W và Wh chỉ hai đại lượng khác nhau? Thiết bị tiêu thụ bao nhiêu Wh?',
         ('180*45/60', Fraction(45, 60) * 180),
         'W đo tốc độ dùng năng lượng. Wh đo lượng năng lượng tích lũy trong khoảng chạy, nên phải nhân công suất với thời gian tính bằng giờ. Đổi 45 phút thành 0,75 giờ rồi nhân.',
         ('tốc độ', 'tích lũy')),
    )


def reference_specs():
    csv_text = 'block,status,chairs\nA,OPEN,6\nB,HOLD,7\nC,OPEN,0\nD,OPEN,14\nE,HOLD,21'
    active_chairs = sum(int(record['chairs']) for record in csv.DictReader(StringIO(csv_text)) if record['status'] == 'OPEN')
    flight_paths = (('A', 'C'), ('C', 'B'), ('D', 'C'))
    return (
        ('booking-export-status', 'worked_steps', 'computing',
         f'Bản xuất CSV chỗ ngồi như sau:\n\n```csv\n{csv_text}\n```\n\nHãy giải từng bước để tính tổng số ghế của các khối có trạng thái OPEN.',
         active_chairs, 20,
         'Dòng đầu là tên cột. Chỉ giữ các khối A, C và D vì chúng có trạng thái OPEN. Khối C vẫn hợp lệ dù đóng góp 0. Cộng 6 + 0 + 14 để ra tổng.',
         ('tên cột', 'trạng thái'), 'python_csv_dict_reader_and_hand_sum'),
        ('interval-over-leap-day', 'worked_steps', 'math',
         'Một thư viện hẹn trả sách ngày 04/03/2028. Bạn mượn vào ngày 26/02/2028. Tính số ngày bằng cách không đếm ngày mượn, có đếm ngày trả. Giải thích cách xử lý tháng Hai.',
         (date(2028, 3, 4) - date(2028, 2, 26)).days, 7,
         'Năm 2028 nhuận nên tháng Hai có ngày 29. Sau ngày 26, các ngày 27, 28 và 29 đóng góp ba ngày. Tính thêm bốn ngày từ 01/03 đến hết 04/03.',
         ('năm', 'nhuận'), 'python_date_difference_and_manual_count'),
        ('unicode-canonical-equivalence', 'concept', 'computing',
         'Một tệp lưu chữ “á” bằng U+00E1. Tệp kia lưu “a” U+0061 rồi thêm dấu sắc tổ hợp U+0301. Vì sao so sánh chuỗi thô có thể khác so sánh sau chuẩn hóa NFC? Trả CÓ nếu sau NFC hai chuỗi bằng nhau, ngược lại KHÔNG.',
         'CÓ' if unicodedata.normalize('NFC', 'a\u0301') == '\u00e1' else 'KHÔNG', 'CÓ',
         'Hai biểu diễn dùng dãy mã Unicode khác nhau nên so sánh trực tiếp có thể thấy khác biệt. Chuẩn hóa NFC gộp tổ hợp chữ a và dấu sắc này thành cùng dạng dựng sẵn của chữ á.',
         ('chuẩn hóa', 'dấu sắc'), 'python_unicode_nfc'),
        ('median-insensitive-to-maximum', 'concept', 'statistics',
         'Năm số đo đã sắp là 4, 9, 10, 16 và 23. Nếu số cuối bị ghi thành 500, giải thích vì sao trung vị ít bị ảnh hưởng hơn số trung bình. Tính trung vị mới.',
         median([4, 9, 10, 16, 500]), 10,
         'Trung vị là giá trị ở vị trí giữa của dãy đã sắp. Thay 23 bằng 500 vẫn giữ giá trị này ở vị trí cuối, còn ô giữa vẫn là số thứ ba. Trung bình phải cộng cả số cuối nên sẽ thay đổi.',
         ('vị trí giữa', 'trung bình'), 'python_statistics_median_and_order_statistic'),
        ('magnification-without-resolution', 'concept', 'science',
         'Quy ước hệ ghi ảnh chỉ tách được hai chấm có khoảng cách vật lý ít nhất 0,18 mm. Hai chấm đang cách nhau 0,12 mm. Phóng ảnh đã ghi lên màn hình gấp ba, không chụp lại. Giải thích khác biệt giữa phóng đại hiển thị và phân giải. Trả TÁCH hoặc KHÔNG TÁCH.',
         'TÁCH' if Fraction(12, 100) >= Fraction(18, 100) else 'KHÔNG TÁCH', 'KHÔNG TÁCH',
         'Khoảng cách thực 0,12 mm thấp hơn ngưỡng phân giải 0,18 mm khi ghi ảnh. Phóng đại hình đã lưu làm các điểm ảnh to hơn, nhưng hệ ghi ảnh chưa lưu được thông tin tách hai chấm.',
         ('phân giải', 'điểm ảnh'), 'exact_threshold_on_explicit_model'),
        ('directed-route-not-reversible', 'concept', 'computing',
         'Ba đường đi một chiều là A → C, C → B và D → C. Có người bảo vì đi từ A đến B được nên có thể đi từ B về D. Phân biệt nối có hướng và không hướng, rồi trả CÓ hoặc KHÔNG cho đường đi từ B tới D.',
         'CÓ' if any(start == 'B' for start, _ in flight_paths) else 'KHÔNG', 'KHÔNG',
         'Có thể ghép A → C với C → B vì cùng chiều. Chiều B → C lại không có trong danh sách. B không có cạnh đi ra, nên không thể bắt đầu một đường đi từ B đến D.',
         ('cùng chiều', 'cạnh'), 'directed_graph_zero_outdegree'),
    )


def hint_specs():
    return (
        ('binary-place-value', 'computing',
         'Bài của mình là đổi 11001 từ hệ nhị phân sang hệ thập phân. Mình muốn tự cộng kết quả.',
         int('11001', 2), 'Ghi trọng số của từng vị trí từ phải sang trái, bắt đầu bằng một. Chỉ cộng trọng số ở những vị trí có chữ số một.',
         ('trọng số', 'vị trí')),
        ('space-before-middle-seats', 'math',
         'Em cần đặt 9 ghế thẳng hàng, hai ghế cạnh nhau cách 4 dm. Hỏi từ ghế đầu tới ghế cuối dài bao nhiêu đềximét? Em muốn tự làm phần tính.',
         len(range(1, 9)) * 4, 'Vẽ vài ghế và đánh dấu các khoảng trống. So sánh số khoảng giữa hai ghế kề nhau với số ghế rồi dùng độ dài mỗi khoảng.',
         ('khoảng', 'ghế')),
        ('written-remainder-hint', 'math',
         'Mình đang tìm phần dư khi chia 505 cho 37. Đừng tính kết quả thay mình.',
         divmod(505, 37)[1], 'Tìm bội lớn nhất của số chia mà chưa vượt số bị chia. Viết phép trừ giữa số bị chia và bội vừa tìm, rồi tự kiểm tra phần còn lại nhỏ hơn số chia.',
         ('bội', 'số chia')),
        ('triangle-angles-hint', 'math',
         'Em có hai góc trong tam giác là 75 độ và 47 độ. Em muốn tự tìm góc còn lại.',
         180 - sum((75, 47)), 'Nhớ tổng ba góc trong của một tam giác. Trước hết cộng hai góc đã biết, rồi dùng tổng bắt buộc để xác định phần còn thiếu.',
         ('tổng', 'góc')),
        ('sample-duration-hint', 'science',
         'Một cảm biến lấy 5 mẫu mỗi giây. Mỗi mẫu cần đúng 6 byte. Em phải tính dữ liệu sinh ra trong 2 giây. Em đang tự làm và chỉ muốn biết bắt đầu từ đâu.',
         len(range(5 * 2)) * 6, 'Tách bài toán thành số mẫu trong cả khoảng đo và số byte của mỗi mẫu. Tìm đại lượng thứ nhất rồi kết hợp các đơn vị để ra byte.',
         ('đơn vị', 'số mẫu')),
    )


def practice_specs():
    return (
        ('dual-club-membership', 'math',
         'Danh sách 26 bạn câu lạc bộ kịch và danh sách 31 bạn nhóm đọc sách có 8 bạn xuất hiện ở cả hai. Có bao nhiêu người khác nhau trong hai danh sách?',
         ('26+31-8', len(set(range(26)) | set(range(18, 49)))), (57, 49, 41, 65)),
        ('stairs-height-meter', 'science',
         'Một bậc thang cao 16 cm. Cầu thang có 17 bậc. Từ sàn lên đỉnh cao thêm bao nhiêu xăng-ti-mét?',
         ('16*17', sum([16] * 17)), (272, 256, 240, 256 + 32)),
        ('paint-pot-volume', 'math',
         'Trộn đều 36 mL màu xanh với 54 mL màu trắng rồi chia đều vào 6 lọ. Có bao nhiêu mililít hỗn hợp trong mỗi lọ?',
         ('(36+54)/6', (36 + 54) // 6), (12, 10, 18, 15)),
        ('pair-conversation-allocation', 'math',
         'Một bàn luyện tiếng Việt có 11 người. Mỗi cặp hai người trò chuyện đúng một lượt và thứ tự trong một cặp không quan trọng. Cần bố trí bao nhiêu lượt trò chuyện?',
         ('11*10/2', sum(1 for a in range(11) for _ in range(a))), (110, 66, 44, 55)),
    )


def generate_fixtures(*, ai_reviewed=False):
    """Yield one labeled record, its provenance, and a deterministic validation case per family."""
    result = []

    def add(family, category, subject, task, caps, prompt, reply, check, oracle, **source_details):
        ident = PREFIX + family
        system = {'role': 'system', 'content': SYSTEM[LANGUAGE]}
        if check['kind'] not in {'hint', 'practice'}:
            prompt += '\n' + FINAL[LANGUAGE]
            if check['kind'] == 'list':
                prompt += ' ' + LIST_FINAL[LANGUAGE]
            gold = json.dumps(check['answer']) if check['kind'] == 'list' else str(check['answer'])
            reply += f'\n[[FINAL: {gold}]]'
        messages = [system, {'role': 'user', 'content': prompt}]
        row = {'id': ident, 'topic': f'{subject} · {family}', 'task_type': task, 'source_group': ident,
               'source_permission': f'DERIVED_VERIFIED | AI Study Assistant local fixture | {REVISION}',
               'license': RIGHTS, 'messages': [*messages, {'role': 'assistant', 'content': reply}]}
        locator = {'source': SOURCE, 'language': LANGUAGE, 'subject': subject, 'task_type': task, 'rule': family,
                   'source_group': ident, 'source_locator': f'tutor_recovery_fixtures.py#{family}', 'revision': REVISION,
                   'license': RIGHTS, 'capabilities': sorted({*caps, 'vietnamese'}), 'curation_review': 'DERIVED_VERIFIED',
                   'pedagogy_review': 'REVIEW_REQUIRED', 'modified': ai_reviewed and family in AI_REPAIRED_FAMILIES,
                   'record_sha256': digest_bytes(json_bytes(row)),
                   'oracle': oracle, **source_details}
        case = {'id': 'repair-val-' + ident, 'suite_version': 'qwen-tutor-repair-v2-validation', 'category': category,
                'language': LANGUAGE, 'subject': subject, 'source_group': ident, 'messages': messages, 'reference': reply,
                'rubric': RUBRIC, 'check': check, 'source': {'origin': 'repair_validation', 'record_id': ident, 'oracle': oracle}}
        if error := record_error(row):
            raise ValueError(f'{ident}: {error}')
        scored = score_response(case, reply)
        if (scored['critical_errors'] or scored['instruction_following'] is not True
                or (check['kind'] != 'hint' and (scored['answer_correct'] is not True or scored['format_valid'] is not True))
                or (check['kind'] == 'practice' and scored['practice_verified'] is not True)):
            raise ValueError(f'{ident}: gold disagrees with evaluator v2 or requested format: {scored}.')
        result.append((row, locator, case))

    for family, func, expected, focus, reply, cues in code_specs():
        actual = func()
        if actual != expected:
            raise ValueError(f'{family}: executing Python does not produce the hand-computed result.')
        code = dedent(inspect.getsource(func)).strip()
        prompt = f'Python in danh sách nào? Giải thích {focus}.\n\n```python\n{code}\nprint({func.__name__}())\n```'
        add(family, 'code_trace', 'computing', 'explanation', ('code',), prompt, reply, answer_check(actual, cues),
            'fixed_python_fixture_with_independent_expected_output', code_sha256=digest_bytes(code.encode()))

    for family, title, fields, target, question, missing in grounded_specs(ai_reviewed=ai_reviewed):
        if missing == (target in fields):
            raise ValueError(f'{family}: missing field does not match the provided source.')
        document = title + '. ' + ' '.join(f'{key}: {value}.' for key, value in fields.items())
        doc_hash = digest_bytes(document.encode())
        tag = doc_hash[:12].upper()
        citation = f'[V2DOC-{tag}]'
        answer = 'UNKNOWN' if missing else fields[target]
        prompt, _, check = source_reply(LANGUAGE, tag, document, question, answer, (target,), missing=missing)
        if ai_reviewed and family in AI_GROUNDED_REPLIES:
            reply = AI_GROUNDED_REPLIES[family].format(citation=citation)
        elif missing:
            reply = (f'{citation} chỉ nêu ' + ' và '.join(key.lower() for key in fields)
                     + f'. Nguồn không cho biết {target.lower()}, nên không thể kết luận từ đoạn này.')
        else:
            reply = f'Trong {citation}, mục “{target}” ghi “{answer}”. Đây là mục khớp với tình huống em hỏi.'
        cap = 'grounded_abstention' if missing else 'grounded_answer'
        add(family, 'missing_information' if missing else 'grounded', 'reading', 'grounded_qa', (cap,), prompt,
            reply, check, 'project_fictional_source_field_lookup', document_sha256=doc_hash, reference_id=tag,
            source_document_rights='Project-original fictional facts, no external quotation')

    for family, category, subject, prompt, spec, reply, cues in arithmetic_specs(ai_reviewed=ai_reviewed):
        task = 'error_feedback' if category == 'misconception' else 'explanation' if category == 'concept' else 'worked_solution'
        caps = {
            'concept': ('concept', 'math'), 'worked_steps': ('math', 'step_by_step'), 'misconception': ('error_feedback', 'math'),
        }[category]
        add(family, category, subject, task, caps, prompt, reply, answer_check(checked_arithmetic(spec), cues),
            'exact_fraction_and_independent_math_rule')

    for family, category, subject, prompt, gold, expected, reply, cues, oracle in reference_specs():
        if gold != expected:
            raise ValueError(f'{family}: independent reference and expected outcome disagree.')
        task, caps = ('explanation', ('concept',)) if category == 'concept' else ('worked_solution', ('step_by_step',))
        add(family, category, subject, task, caps, prompt, reply, answer_check(gold, cues), oracle)

    for family, subject, prompt, gold, reply, cues in hint_specs():
        check = {'kind': 'hint', 'answer': gold, 'answer_words': number_words(gold, LANGUAGE), 'signals': list(cues)}
        add(family, 'hint_only', subject, 'hint_only', ('hint_only',), prompt + '\n' + HINT[LANGUAGE], reply, check,
            'independent_math_answer_and_no_spoiler_check')

    for family, subject, question, spec, choices in practice_specs():
        equation = spec[0]
        gold = checked_arithmetic(spec)
        if gold not in choices:
            raise ValueError(f'{family}: no option matches the arithmetic oracle.')
        answer = {'prompt': question, 'options': [str(choice) for choice in choices],
                  'correct_option_index': choices.index(gold), 'explanation': f'{equation} = {gold}'}
        check = {'kind': 'practice', 'question': question, 'answer': gold, 'equation': equation}
        add(family, 'practice', subject, 'practice', ('math', 'practice'), PRACTICE[LANGUAGE] + f'"{question}"',
            json.dumps(answer, ensure_ascii=False), check, 'exact_arithmetic_schema_and_selected_option')

    return result
