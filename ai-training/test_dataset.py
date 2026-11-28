import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import dataset

EXAMPLES = (
    ('Vì sao nên đọc tên biến trước khi xem vòng lặp?', 'Tên biến cho biết vai trò dữ liệu và giúp đoán mục đích của phép lặp.'),
    ('Em nhầm lực ma sát với trọng lực, phân biệt giúp em.', 'Trọng lực hướng xuống, còn ma sát nằm theo bề mặt và chống lại trượt.'),
    ('Tách cát khỏi nước bằng cách nào?', 'Đổ hỗn hợp qua giấy lọc. Cát nằm lại vì hạt lớn hơn lỗ lọc.'),
    ('Vì sao tiền lãi cộng dồn thay đổi qua từng kỳ?', 'Kỳ sau tính tiền lãi trên cả phần gốc lẫn tiền lãi cũ tùy quy ước.'),
    ('Học cách đặt dấu câu trong lời thoại.', 'Đặt lời thoại trong ngoặc kép rồi chọn dấu câu thích hợp theo kiểu câu.'),
    ('Sự khác nhau giữa ảnh raster và ảnh vector là gì?', 'Raster dùng ô điểm ảnh. Vector mô tả hình bằng đường và tọa độ.'),
)


def example(index=0, **changes):
    prompt, response = EXAMPLES[index % len(EXAMPLES)]
    return {
        'id': f'record-{index}',
        'topic': 'kiến thức tổng hợp',
        'task_type': 'giải thích',
        'source_group': f'nhóm-{index}',
        'source_permission': 'tự viết',
        'license': 'CC0-1.0',
        'messages': [
            {'role': 'system', 'content': 'Hỗ trợ người học bằng tiếng Việt.'},
            {'role': 'user', 'content': prompt},
            {'role': 'assistant', 'content': response},
        ],
        **changes,
    }


def write_jsonl(path, records):
    path.write_text(''.join(json.dumps(record, ensure_ascii=False) + '\n' for record in records), encoding='utf-8')


class DatasetTests(unittest.TestCase):
    def setUp(self):
        self.fixture = tempfile.TemporaryDirectory()
        self.addCleanup(self.fixture.cleanup)
        self.directory = Path(self.fixture.name)
        self.source = self.directory / 'sample.jsonl'

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, str(Path(dataset.__file__).resolve()), *map(str, args)],
            capture_output=True, text=True, encoding='utf-8', check=False,
        )

    def test_vietnamese_and_alternating_followup_turns(self):
        record = example()
        record['messages'] += [
            {'role': 'user', 'content': 'Nếu tên chưa rõ thì em kiểm tra điều gì?'},
            {'role': 'assistant', 'content': 'Theo dõi các dòng gán và đọc điều kiện dừng của vòng lặp.'},
        ]
        write_jsonl(self.source, [record, example(1)])
        records, issues = dataset.read_records([self.source])
        self.assertEqual(issues, [])
        self.assertEqual(dataset.dataset_issues(records), [])
        self.assertEqual(records[0].data, record)

    def test_reports_bad_schema_fields_and_turns(self):
        missing = example()
        del missing['source_permission']
        invalid_turn = example()
        invalid_turn['messages'][2]['role'] = 'user'
        missing_system = example()
        missing_system['messages'].pop(0)
        blank = example()
        blank['messages'][0]['content'] = ' \t '
        for candidate in (missing, example(topic='  '), example(id=2), invalid_turn, missing_system, blank):
            with self.subTest(case=candidate.get('id')):
                self.assertIsNotNone(dataset.record_error(candidate))

    def test_rejects_invalid_encoding_object_and_lines(self):
        self.source.write_bytes(b'{"id":"one","id":"two"}\n\xff\n\n{"id":NaN}\n')
        records, issues = dataset.read_records([self.source])
        self.assertEqual(records, [])
        self.assertEqual(len(issues), 4)
        self.assertIn('UTF-8', issues[1])
        self.assertIn('dòng 3', issues[2])
        self.assertIsNotNone(dataset.record_error(example(topic='\ud800')))

    def test_privacy_diagnostics_do_not_echo_detected_text(self):
        candidates = (
            'fixture-user' + '@' + 'example.test',
            '+84 ' + '912 345 678',
            'Mã sinh viên: ' + 'SV1259',
            'Bearer ' + 'pseudo-fixture-credential-123456',
        )
        data = []
        for index, candidate in enumerate(candidates):
            record = example(index)
            record['messages'][1]['content'] = candidate
            data.append(record)
        write_jsonl(self.source, data)
        result = self.cli('validate', self.source)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.count('Phát hiện mẫu'), len(candidates))
        self.assertTrue(all(candidate not in result.stderr for candidate in candidates))
        self.assertNotIn(str(self.source), result.stderr)
        identifier = example()
        identifier['messages'][1]['content'] = 'Mã ví dụ AB0912345678Z nằm trong biểu thức chuỗi.'
        self.assertIsNone(dataset.record_error(identifier))

    def test_exact_duplicate_content_and_id_are_detected(self):
        first = dataset.Record(1, 1, example())
        repeated_id = dataset.Record(1, 2, example(1, id=' RECORD-0 '))
        repeated_content = example(id='distinct-id')
        repeated_content['messages'][0]['content'] = 'Hãy trả lời rõ ràng.'
        repeated_content['messages'][2]['content'] = repeated_content['messages'][2]['content'].upper()
        issues = dataset.dataset_issues([first, repeated_id, dataset.Record(1, 3, repeated_content)])
        self.assertEqual(len(issues), 2)
        self.assertIn('trùng ID', issues[0])
        self.assertIn('trùng nội dung', issues[1])

    def test_near_duplicate_content_is_detected_across_files(self):
        first = dataset.Record(1, 1, example())
        candidate = example(id='near-copy', source_group='khác nhóm')
        candidate['messages'][1]['content'] = candidate['messages'][1]['content'].replace('xem', 'đọc')
        candidate['messages'][2]['content'] = candidate['messages'][2]['content'].replace('đoán', 'hiểu')
        issues = dataset.dataset_issues([first, dataset.Record(2, 1, candidate)], cross_splits=True)
        self.assertEqual(len(issues), 1)
        self.assertIn('gần trùng nội dung', issues[0])

    def test_rewording_the_answer_cannot_hide_the_same_prompt(self):
        first = dataset.Record(1, 1, example())
        repeated = example(1)
        repeated['messages'][1]['content'] = first.data['messages'][1]['content'].upper()
        repeated['messages'][2]['content'] = 'Xem biến đếm có thay đổi ra sao và dữ liệu nào được lưu lại.'
        issues = dataset.dataset_issues([first, dataset.Record(2, 1, repeated)], cross_splits=True)
        self.assertEqual(len(issues), 1)
        self.assertIn('trùng chuỗi câu hỏi', issues[0])

    def test_cross_split_flags_normalized_source_group(self):
        records = [dataset.Record(1, 1, example(source_group='Bài tập tự soạn')),
                   dataset.Record(2, 1, example(1, source_group='  BÀI   TẬP TỰ SOẠN '))]
        self.assertEqual(dataset.dataset_issues(records), [])
        issues = dataset.dataset_issues(records, cross_splits=True)
        self.assertEqual(len(issues), 1)
        self.assertIn('dùng chung nhóm nguồn', issues[0])

    def test_group_assignment_is_repeatable_and_keeps_all_partitions_nonempty(self):
        records = [dataset.Record(1, index + 1, example(index, source_group=f'Nhóm {index // 2}')) for index in range(12)]
        outputs = dataset.split_records(records, (0.8, 0.1, 0.1), 42)
        repeated = dataset.split_records(list(reversed(records)), (0.8, 0.1, 0.1), 42)
        self.assertEqual(outputs, repeated)
        self.assertEqual(sum(map(len, outputs)), len(records))
        self.assertTrue(all(outputs))
        assigned = [{record.group for record in output} for output in outputs]
        self.assertEqual(sum(map(len, assigned)), len(set.union(*assigned)))

    def test_cli_outputs_valid_utf8_and_refuses_overwrite(self):
        records = [example(index, source_group=f'nhóm-{index // 2}') for index in range(len(EXAMPLES))]
        write_jsonl(self.source, records)
        destination = self.directory / 'output'
        first = self.cli('split', self.source, '--seed', '123', '--output-dir', destination)
        self.assertEqual(first.returncode, 0, first.stderr)
        paths = [destination / f'{name}.jsonl' for name in dataset.SPLITS]
        once = [path.read_bytes() for path in paths]
        self.assertTrue(all(once))
        self.assertIn('Hỗ trợ người học'.encode(), once[0])
        verified = self.cli('validate', '--cross-splits', *paths)
        self.assertEqual(verified.returncode, 0, verified.stderr)
        second = self.cli('split', self.source, '--seed', '123', '--output-dir', destination)
        self.assertEqual(second.returncode, 1)
        self.assertEqual([path.read_bytes() for path in paths], once)

    def test_split_refuses_repository_destination_and_fewer_than_three_groups(self):
        with self.assertRaisesRegex(ValueError, 'ngoài repository'):
            dataset.write_splits(Path(dataset.__file__).parent / 'would-be-output', [[], [], []])
        write_jsonl(self.source, [example(), example(1)])
        destination = self.directory / 'not-created'
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            result = dataset.main(['split', str(self.source), '--output-dir', str(destination)])
        self.assertEqual(result, 1)
        self.assertIn('ba nhóm', errors.getvalue())
        self.assertFalse(destination.exists())


if __name__ == '__main__':
    unittest.main()
