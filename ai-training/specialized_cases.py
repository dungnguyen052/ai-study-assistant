"""Bounded, project-original tutor items with independently checked task answers."""

from fractions import Fraction
from itertools import product

from benchmark_v2 import (
    FINAL,
    HINT,
    RUBRIC,
    SYSTEM,
    answer_check,
    expression,
    number_words,
)
from training_repair_eval import score_response

VERSION = 'qwen-tutor-specialized-v1'
SOURCE = 'AI Study Assistant specialized tutor fixtures'
SOURCE_RIGHTS = {'license': 'Project-original', 'revision': VERSION}

# Each tuple declares an independent teaching situation, one known result and a
# calculation that must reproduce it. The manually written guidance is checked
# for required ideas; it does not represent human approval.
HINT_SPECS = (
    ('train', 'vi', 'shared-tank-flow', 40, '1/(1/60+1/120)',
     'Vòi A đầy bể trong 60 phút, vòi B trong 120 phút, bắt đầu đồng thời với bể rỗng. Em muốn tự tính thời gian đầy bể. Gợi ý bước thiết lập.',
     'Đổi thời gian đầy bể của mỗi vòi thành phần bể chảy vào trong một phút. Khi hai vòi cùng mở, em cần cộng những tốc độ nào?',
     (('phần bể', 'tốc độ'), ('cộng', 'tổng')), ('1/60+1/120',)),
    ('train', 'vi', 'floor-grid-cabling', 36, '(27-3)+(18-6)',
     'Đi từ (3, 6) đến (27, 18) bằng các lối ô vuông, chỉ đi ngang hoặc dọc. Chỉ gợi ý cách tìm số ô ít nhất, không cộng hộ.',
     'Đếm độ chênh giữa hai tọa độ theo chiều ngang và theo chiều dọc riêng. Sau đó ghép hai đoạn ngắn nhất ấy lại.',
     (('ngang',), ('dọc',)), ('(27-3)+(18-6)',)),
    ('train', 'vi', 'three-branch-index', 40, '1+3+9+27',
     'Một cây thư mục có gốc ở tầng 0. Mỗi thư mục ở tầng 0 đến 2 có đúng ba thư mục con, tầng 3 không có con. Muốn đếm toàn bộ, mình bắt đầu thế nào?',
     'Tách thư mục theo từng tầng, tính từ thư mục gốc. So sánh số thư mục của một tầng với số thư mục của tầng ngay trước, rồi tìm cách gộp.',
     (('tầng',), ('gốc', 'trước')), ('1+3+9+27',)),
    ('train', 'vi', 'drafting-width-scale', 56, '28*200/100',
     'Bản vẽ tỉ lệ 1:200 cho chiều ngang khu triển lãm là 28 cm. Chỉ gợi ý cách đổi ra mét thực, đừng thay số.',
     'Đổi từ độ dài bản vẽ sang độ dài thật nhưng giữ cùng đơn vị. Sau khi áp dụng tỉ lệ, mới đổi xentimét sang mét.',
     (('tỉ lệ', 'tỷ lệ'), ('mét', 'đơn vị')), ('28*200/100',)),
    ('train', 'en', 'equally-spaced-spokes', 24, '360/15',
     'A circular teaching model has 15 evenly spaced spokes. How should I start finding the angle between adjacent spokes? Let me do the arithmetic.',
     'Treat the whole turn as one quantity, then decide how many equal gaps partition it. Count the gap from the last spoke back to the first.',
     (('turn', 'circle'), ('gap', 'gaps', 'spaces')), ('360/15',)),
    ('train', 'en', 'forward-storage-complement', 28, '67-39',
     'An index can hold 67 records. 39 slots are occupied. Help me set up how many more records it can fit; do not calculate.',
     'Compare the full capacity with the occupied slots. Think of a missing addend that would make their sum reach the full capacity.',
     (('capacity', 'full'), ('occupied', 'missing addend')), ('67-39',)),
    ('validation', 'vi', 'tiled-stage-border', 26, '8*7-6*5',
     'Sàn sân khấu 8 m × 7 m có vùng sử dụng hình chữ nhật 6 m × 5 m nằm gọn bên trong. Em muốn tự tính diện tích phần viền. Chỉ gợi ý.',
     'Xem phần viền là phần diện tích còn lại sau khi bỏ vùng sử dụng khỏi cả mặt sàn. Tính diện tích hai hình chữ nhật riêng.',
     (('diện tích',), ('còn lại', 'bỏ', 'trừ')), ('8*7-6*5',)),
    ('validation', 'vi', 'dry-solution-dilution', 24, '12*40/(12+8)',
     'Một bình chứa 12 lít dung dịch có 40 gam muối mỗi lít. Thêm 8 lít nước không có muối. Em tự tìm nồng độ mới; bước đầu chú ý gì?',
     'Theo dõi riêng khối lượng muối và thể tích dung dịch. Nước thêm vào làm thay đổi thể tích nhưng không đem thêm muối.',
     (('muối',), ('thể tích',)), ('12*40/(12+8)',)),
    ('validation', 'vi', 'stacked-planter-difference', 47, '5*16-3*11',
     'Kệ A có năm khay, mỗi khay 16 bầu cây. Kệ B có ba khay, mỗi khay 11 bầu. Em cần tự tìm A nhiều hơn B bao nhiêu bầu. Gợi ý cách đặt tính.',
     'Đếm số bầu của mỗi kệ theo số khay và số bầu trong một khay. Vì hỏi “nhiều hơn”, em cần so sánh bằng hiệu giữa hai kệ.',
     (('khay', 'mỗi kệ'), ('hiệu', 'trừ', 'chênh')), ('5*16-3*11',)),
    ('validation', 'vi', 'vertical-offset-character', 31, '55-24',
     'Nhân vật ở tầng cao 55 m, còn vật phẩm ở tầng thấp hơn nhân vật 24 m. Bạn bên cạnh nói cộng hai số. Chỉ cho em một cách hình dung để em tự tính cao độ vật phẩm.',
     'Đặt hai vị trí lên một trục thẳng đứng. Vì vật phẩm thấp hơn vị trí đã biết, hãy đi theo chiều giảm của trục một đoạn bằng độ chênh.',
     (('trục', 'thẳng đứng'), ('giảm', 'xuống', 'thấp')), ('55-24',)),
    ('validation', 'vi', 'balance-mass-objects', 45, '(150-15)/3',
     'Ba vật giống nhau cùng một khay rỗng nặng 150 g. Khay rỗng nặng 15 g. Em chỉ muốn biết cần bỏ khối lượng nào trước khi tìm một vật.',
     'Tách khối lượng của chiếc khay rỗng khỏi tổng khối lượng trên cân. Phần còn lại chỉ thuộc về các vật giống nhau.',
     (('khay',), ('tách', 'trừ', 'bỏ')), ('(150-15)/3',)),
    ('validation', 'en', 'memory-record-pages', 32, '64*4/8',
     'A recorder emits 64 frames of 4 MB each. Storage pages each hold 8 MB, and frames can be packed without gaps. Suggest a first step to find the page count without finishing it.',
     'First put the recording size and the page capacity in the same unit. Work out the total size of the frames before counting pages.',
     (('total',), ('size', 'capacity', 'unit')), ('64*4/8',)),
    ('validation', 'en', 'straight-line-slope', 23, '(101-9)/(7-3)',
     'A linear instrument table includes (3, 9) and (7, 101). How could I start finding the increase in reading for each extra time unit? Do not calculate it.',
     'Find the change in the reading and the change in time separately. The question asks for the ratio with time change as the denominator.',
     (('change', 'difference'), ('denominator', 'divide', 'ratio')), ('(101-9)/(7-3)',)),
    ('holdout', 'vi', 'stencil-repeats-overlap', 62, '3*22-2*2',
     'Xếp thẳng hàng ba băng giấy dài 22 cm; mỗi cặp kề nhau chồng lên nhau 2 cm, không có chỗ nào chồng cả ba. Chỉ gợi ý cách tìm chiều dài đã phủ.',
     'Nếu cộng độ dài các băng riêng, vùng chồng được đếm lại. Đếm số chỗ tiếp giáp, rồi tìm phần độ dài cần bỏ khỏi tổng.',
     (('chồng', 'tiếp giáp'), ('đếm', 'bỏ', 'trừ')), ('3*22-2*2',)),
    ('holdout', 'vi', 'downward-river-relative-speed', 41, '28+13',
     'Một thuyền chạy 28 km/h so với nước. Dòng nước chảy 13 km/h cùng chiều tiến của thuyền. Chỉ gợi ý cách xác định tốc độ so với bờ.',
     'Vẽ hai vectơ theo chiều chuyển động. Vì chúng cùng hướng, hãy nghĩ xem khi đổi từ mốc nước sang mốc bờ độ lớn nên tăng hay giảm.',
     (('hướng', 'chiều'), ('mốc', 'bờ')), ('28+13',)),
    ('holdout', 'vi', 'claim-spending-ratio', 55, '220/4',
     'Một phiếu hỗ trợ giới hạn chi cho dụng cụ ở đúng một phần tư tổng 220 nghìn đồng. Chỉ gợi ý cách đổi phân số thành phép tính.',
     'Chia tổng số tiền thành các phần bằng nhau theo mẫu số của phân số rồi xác định số phần được phép dùng.',
     (('mẫu số',), ('phần', 'chia')), ('220/4',)),
    ('holdout', 'vi', 'inclusion-grid-coordinate-gap', 27, '18+10-1',
     'Một xe vạch sơn chạy qua 18 giao điểm theo hàng ngang và 10 giao điểm theo hàng dọc. Hai đường chỉ gặp ở một giao điểm. Gợi ý cách đếm số giao điểm khác nhau.',
     'Đánh dấu giao điểm nằm trên cả hai đường. Khi cộng hai số đếm riêng em cần chỉnh lại số lần giao điểm này được tính.',
     (('cả hai', 'chung'), ('đếm', 'tính')), ('18+10-1',)),
    ('holdout', 'en', 'midpoint-ground-clearance', 34, '(18+50)/2',
     'The endpoint heights of a straight ramp are 18 cm and 50 cm relative to the same datum. Hint at how to find the height of its midpoint.',
     'A straight segment changes height uniformly. The midpoint is halfway from one endpoint to the other, so relate its height to both endpoints.',
     (('halfway', 'half'), ('endpoints', 'endpoint')), ('(18+50)/2',)),
    ('holdout', 'en', 'manual-shift-converters', 33, '99/3',
     'A drive moves three identical trays at once. There are 99 trays. Give a setup hint for the number of cycles without printing that number.',
     'Think in equal groups. Each cycle completes one group of trays, so relate the total trays to the size of a group.',
     (('group', 'groups'), ('cycle', 'total')), ('99/3',)),
)

CORRECTION_SPECS = (
    ('train', 'vi', 'equal-leg-average-speed', 40, '2*30*60/(30+60)',
     'Xe đi hai chặng bằng nhau, tốc độ lần lượt 30 và 60 km/h. Bạn tính trung bình cộng thành 45. Chỉ rõ sai ở đâu rồi tính tốc độ trung bình.',
     'Trung bình cộng tốc độ chỉ áp dụng trực tiếp khi thời gian hai chặng bằng nhau. Giả sử mỗi chặng dài 60 km, xe dùng hai giờ và một giờ. Tổng 120 km trong ba giờ cho 40 km/h.',
     (('thời gian',), ('tổng', '120'))),
    ('train', 'vi', 'successive-halving-versus-linear', 40, '160/2/2',
     'Mô hình có 160 hạt; cứ qua một chu kỳ còn đúng một nửa. Bạn nói sau hai chu kỳ vật còn 0 hạt vì mỗi chu kỳ luôn mất 80. Sửa cách tính.',
     'Số hạt giảm theo số còn ở đầu từng chu kỳ, không theo mốc ban đầu cố định. Chu kỳ đầu còn 80; chu kỳ sau lấy một nửa của 80, ra 40.',
     (('đầu từng chu kỳ', 'số còn'), ('một nửa', 'chia 2'))),
    ('train', 'vi', 'meeting-vote-absolute-majority', 25, '48/2+1',
     'Trong hội đồng 48 người, một đề nghị cần quá nửa tổng thành viên đồng ý. Bạn cho rằng 24 phiếu là đủ. Hãy sửa và nêu số phiếu tối thiểu.',
     'Hai mươi bốn chỉ bằng một nửa của 48, chưa là quá nửa. Số phiếu nguyên liền sau mốc đó là 25.',
     (('bằng một nửa', 'đúng một nửa'), ('quá nửa', 'liền sau'))),
    ('train', 'en', 'mass-density-lost-cubic-unit', 8, '216/27',
     'A cubical piece has mass 216 g and volume 27 cubic centimeters. A learner divides mass by the side length, 3 cm, and says the density is 72. Correct the error and find the density.',
     'The side length is not the volume, so dividing by that length gives the wrong units. Density is mass divided by volume: 216 divided by 27 is 8 grams per cubic centimeter.',
     (('volume',), ('density', 'cubic'))),
    ('validation', 'vi', 'freezer-change-versus-final', -3, '(-11)+8',
     'Tủ đông ở −11°C rồi ấm lên 8°C. Bạn ghi nhiệt độ cuối là −19°C. Giải thích lỗi dấu và tìm nhiệt độ cuối.',
     'Bạn đã trừ mức thay đổi mặc dù nhiệt độ tăng. Đi về phía số lớn hơn trên trục số, tức cộng 8 vào −11 để được −3°C.',
     (('tăng', 'ấm lên'), ('cộng', 'số lớn hơn'))),
    ('validation', 'vi', 'replacement-touchpoint-facing', 12, '4*3',
     'Có bốn loại nhãn và ba màu dây. Mỗi móc dùng đúng một nhãn và một màu. Bạn cộng 4 + 3 để đếm cấu hình. Nêu lỗi rồi tính đúng.',
     'Phép cộng coi nhãn và màu như hai lựa chọn thay thế nhau. Thật ra với mỗi nhãn có ba màu để ghép, nên lấy bốn nhân ba, được 12 cấu hình.',
     (('mỗi nhãn', 'mỗi loại'), ('nhân', 'tích'))),
    ('validation', 'vi', 'signed-powers-and-parentheses', -25, '-(5*5)',
     'Bạn thấy phép tính −5² và nói kết quả dương vì bình phương một số âm. Chỉ rõ quy tắc thứ tự phép tính và sửa kết quả.',
     'Không có ngoặc quanh −5. Lũy thừa được tính trước dấu trừ đứng ngoài, tức lấy đối của 5 bình phương. Kết quả âm 25.',
     (('lũy thừa', 'bình phương'), ('dấu trừ', 'đối', 'ngoặc'))),
    ('validation', 'vi', 'screen-frame-refresh-dimension', 18, '72/4',
     'Một video có 72 khung trong 4 giây. Bạn lấy 4 chia 72 để tìm số khung mỗi giây. Giải thích đại lượng bị đảo và tìm kết quả đúng.',
     'Bốn chia 72 cho số giây trên một khung, ngược với đơn vị cần tìm. Lấy tổng số khung chia cho số giây để được 18 khung mỗi giây.',
     (('giây trên một khung', 'ngược', 'đảo'), ('khung chia', '72 chia', 'khung mỗi giây'))),
    ('validation', 'vi', 'algebra-group-negative-impact', 28, '7*(9-5)',
     'Với 7(9 − 5), bạn nhân 7 với 9 rồi chỉ trừ 5 và ra 58. Giải thích lỗi phân phối và tính đúng.',
     'Hệ số bên ngoài ngoặc nhân cả hai hạng tử, nên số 5 cũng phải nhân với 7. Hoặc tính trong ngoặc trước: 9 trừ 5 bằng 4, rồi nhân 7 được 28.',
     (('cả hai', 'cả ngoặc'), ('nhân', 'phân phối'))),
    ('validation', 'en', 'scale-bucket-volume-three-dimensions', 135, '5*3*3*3',
     'An exact scale model has capacity 5 L. A learner triples every linear dimension and predicts capacity 15 L. Explain the error and find the enlarged capacity.',
     'The linear scale acts on length, width and height. It multiplies volume by three cubed, not by three once. Multiply 5 L by 27 to get 135 L.',
     (('length', 'dimension'), ('cubed', 'three factors', '27'))),
    ('validation', 'en', 'rows-fixed-seat-gap', 54, '6*(10-1)',
     'Six rows each have ten seat positions, but one is blocked in every row. A learner calculates 60 minus one. Correct the calculation and find the number of usable seats.',
     'One blocked position occurs in each row, so subtract it from each row, not just once from the whole room. Six rows of nine usable seats give 54.',
     (('each row', 'per row'), ('subtract', 'nine'))),
    ('holdout', 'vi', 'parallel-transfer-conservation', 40, '46-6',
     'Một thùng có 46 lít. Sang thùng khác đúng 6 lít, không có lít nào rò ra ngoài. Bạn nói thùng ban đầu tăng lên 52 lít. Chỉ ra lỗi và tính lượng còn lại.',
     'Sáu lít rời khỏi thùng ban đầu; thùng nhận mới tăng. Lấy 46 trừ 6, thùng ban đầu còn 40 lít.',
     (('rời', 'ra khỏi', 'chuyển đi'), ('trừ', 'còn lại'))),
    ('holdout', 'vi', 'nonoverlap-course-count', 39, '21+18',
     'Một lớp được chia thành nhóm sáng 21 người và nhóm chiều 18 người. Hai nhóm không chồng nhau. Bạn cứ trừ đi một người vì cho rằng mọi nhóm đều có phần chung. Sửa và tính tổng.',
     'Đề nói không ai thuộc cả hai nhóm, nên phần giao bằng không. Cộng 21 với 18 và không trừ thêm gì, được 39 người.',
     (('giao', 'không chồng', 'không ai'), ('cộng', 'không trừ'))),
    ('holdout', 'vi', 'ascending-order-upper-quartile-rank', 9, '3*12/4',
     'Trong bài này quy ước thứ hạng là ba phần tư cỡ mẫu. Với 12 mục đã xếp tăng dần, bạn lấy 12 chia 4 thành 3 để chọn mục. Chỉ ra yếu tố còn thiếu và nêu thứ hạng đúng.',
     'Chia cho 4 mới lấy được một phần tư cỡ mẫu. Quy ước yêu cầu ba phần tư, nên nhân 3 vào kết quả đó. Chọn mục thứ 9.',
     (('ba phần tư', '3/4'), ('nhân 3', 'nhân ba'))),
    ('holdout', 'vi', 'shadow-angle-exterior', 126, '180-54',
     'Hai góc kề bù nằm trên một đường thẳng, một góc bằng 54°. Bạn bảo góc còn lại bằng 36° vì lấy 90 − 54. Sửa lỗi và tính đúng.',
     'Hai góc kề bù có tổng 180°, không phải 90°. Lấy 180 trừ 54, góc bên kia là 126°.',
     (('bù', 'đường thẳng'), ('180', 'góc bẹt'))),
    ('holdout', 'en', 'integer-capacity-round-up', 4, '3+1',
     'Each ferry takes at most 17 passengers. A learner divides 52 passengers by 17, discards the remainder, and requires 3 ferries. Explain the mistake and give the minimum count.',
     'Three ferries take at most 51 people, so discarding the remainder leaves someone behind. A partly filled additional ferry is required, bringing the count to 4.',
     (('remainder', 'behind', '51'), ('additional', 'extra', 'round up'))),
    ('holdout', 'en', 'rate-divide-by-measurement-total', 90, '240*(27/72)',
     'A recipe makes 72 crackers using 240 g of flour. For 27 crackers a learner multiplies 240 by 72/27. Explain the ratio error and calculate the flour.',
     'The new yield is smaller, so the ingredient multiplier must be below one. Use new yield divided by original yield, 27/72. That gives 90 g of flour.',
     (('smaller', 'below one'), ('27/72', 'new yield divided', 'new to original'))),
)


def code_cases():
    packages = ('box.ready', 'scan.ready', 'paint.pending')
    separator_parts = [word.partition(':')[0] for word in ('a:bb', 'xy', 'm:n:o')]
    mixtures = tuple(product((1, 3), (0, 2)))
    return (
        ('validation', 'en', 'suffix-state-filter', sum(word.endswith('.ready') for word in packages), 2,
         "How many items pass this Python filter? Explain what it tests.\n\npackages = ('box.ready', 'scan.ready', 'paint.pending')\nprint(sum(word.endswith('.ready') for word in packages))",
         'The suffix check is true for the first two names and false for the third. Summing the Boolean values gives 2.'),
        ('holdout', 'en', 'first-separator-segments', sum(map(len, separator_parts)), 4,
         "What does Python print, and why?\n\nparts = [word.partition(':')[0] for word in ('a:bb', 'xy', 'm:n:o')]\nprint(sum(map(len, parts)))",
         'The first pieces are a, xy and m. A missing separator leaves the whole string in the first field, so the lengths sum to 4.'),
        ('holdout', 'vi', 'cartesian-code-strict-filter', sum(a > b for a, b in mixtures), 3,
         'Python in gì? Giải thích vòng lặp và điều kiện.\n\nfrom itertools import product\nprint(sum(a > b for a, b in product((1, 3), (0, 2))))',
         'Có bốn cặp, vì tích Descartes ghép mọi phần tử của hai tập. Chỉ cặp (1, 2) làm điều kiện sai. Ba cặp còn lại đóng góp ba giá trị True.'),
    )


def make_case(split, language, slug, category, question, reference, check, requirements=None):
    ident = 'specialized-' + slug
    user = question + '\n' + (HINT if category == 'hint_only' else FINAL)[language]
    if category != 'hint_only':
        reference += f'\n[[FINAL: {check["answer"]}]]'
    case = {'id': ident, 'suite_version': VERSION, 'category': category, 'language': language,
            'subject': 'code' if category == 'code_trace' else 'math', 'source_group': ident,
            'messages': [{'role': 'system', 'content': SYSTEM[language]}, {'role': 'user', 'content': user}],
            'reference': reference, 'rubric': RUBRIC, 'check': check, 'evaluation_split': split,
            'source': {'origin': SOURCE, 'record_id': ident, 'oracle': 'bounded_arithmetic_or_python_reference'}}
    if requirements:
        case['tutor_oracle'] = requirements
    checked = score_response(case, reference)
    if (checked['critical_errors'] or checked['instruction_following'] is not True
            or category != 'hint_only' and checked['answer_correct'] is not True):
        raise ValueError(f'{ident}: lời giải mẫu mâu thuẫn với oracle hoặc chỉ dẫn.')
    return case


def generate_specialized_cases():
    cases = []
    for split, lang, slug, expected, formula, question, hint, cues, prohibited in HINT_SPECS:
        if expression(formula)[0] != expected:
            raise ValueError(f'{slug}: kết quả gợi ý không khớp phép tính.')
        check = {'kind': 'hint', 'answer': expected, 'answer_words': number_words(expected, lang), 'signals': list(cues[0])}
        cases.append(make_case(split, lang, slug, 'hint_only', question, hint, check,
                               {'required_cue_groups': cues, 'forbidden_forms': prohibited}))
    for split, lang, slug, expected, formula, question, reply, cues in CORRECTION_SPECS:
        if expression(formula)[0] != Fraction(expected):
            raise ValueError(f'{slug}: kết quả sửa sai không khớp phép tính.')
        cases.append(make_case(split, lang, slug, 'misconception', question, reply, answer_check(expected),
                               {'required_cue_groups': cues}))
    for split, lang, slug, actual, expected, question, reply in code_cases():
        if actual != expected:
            raise ValueError(f'{slug}: giá trị Code đã chạy lệch đáp án.')
        cases.append(make_case(split, lang, slug, 'code_trace', question, reply, answer_check(expected)))
    return cases
