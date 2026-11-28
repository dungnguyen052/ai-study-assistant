"""Đánh giá Base và adapter đã fine-tune theo đúng định dạng tutor_engine dùng lúc chạy thật.

Mỗi mẫu test gửi đúng [system, user] như runtime, rồi chấm câu trả lời theo cách ứng dụng xử lý:
- practice_mcq: JSON QuestionWrite hợp lệ, giữ nguyên đề và lời giải, đúng một phương án trùng đáp án;
- grounded_qa: trích dẫn nguyên văn hợp lệ và trùng câu nguồn chứa đáp án;
- grounded_refusal: không có trích dẫn hợp lệ, nên ứng dụng trả "không đủ dữ kiện";
- explanation: đáp số cuối khớp đáp số đúng;
- error_correction: chỉ đúng số thứ tự bước sai đầu tiên và đáp số đúng.

Phần chấm chạy được trên CPU (có test). Phần sinh câu trả lời cần GPU, dùng trong notebook Kaggle:
python -B ai-training/vi_runtime_eval.py --split-dir <split> --adapter-dir <adapter> --output-dir <thư mục mới>
"""

import argparse
import json
import re
import sys
import time
from pathlib import Path

import vi_tutor_synth as synth

ADOPT_MIN_GAIN = 0.02        # adapter phải hơn Base ít nhất 2 điểm phần trăm tổng thể
ADOPT_MAX_TYPE_DROP = 0.05   # và không loại mẫu nào giảm quá 5 điểm phần trăm


def _final_numbers(text, markers):
    for marker in markers:
        if marker in text:
            return synth.last_number_readings(text.rsplit(marker, 1)[1])
    return synth.last_number_readings(text)


def _json_object(text):
    text = re.sub(r'<think>.*?</think>', '', text or '', flags=re.DOTALL).strip()
    try:
        value = json.loads(text)
    except ValueError:
        start, end = text.find('{'), text.rfind('}')
        if start < 0 or end <= start:
            return None
        try:
            value = json.loads(text[start:end + 1])
        except ValueError:
            return None
    return value if isinstance(value, dict) else None


def score(record, reply):
    """Trả {'format_ok': bool, 'correct': bool} cho một câu trả lời của mô hình."""
    payload = json.loads(record['messages'][1]['content'])
    reference = record['messages'][2]['content']
    kind = record['task_type']
    reply = reply or ''
    if kind == 'practice_mcq':
        value = _json_object(reply)
        ok = value is not None and synth.check_practice(payload, json.dumps(value, ensure_ascii=False)) is None
        return {'format_ok': value is not None, 'correct': ok}
    if kind in ('grounded_qa', 'grounded_refusal'):
        value = _json_object(reply)
        quotes = value.get('quotes') if value is not None else None
        valid = (isinstance(quotes, list) and bool(quotes)
                 and synth.check_grounded(payload, json.dumps(value, ensure_ascii=False)) is None)
        if kind == 'grounded_refusal':
            return {'format_ok': isinstance(quotes, list), 'correct': not valid}
        expected = [item['quote'] for item in json.loads(reference)['quotes']]
        hit = valid and any(q['quote'] in e or e in q['quote'] for q in quotes for e in expected)
        return {'format_ok': isinstance(quotes, list), 'correct': bool(hit)}
    format_ok = bool(reply.strip()) and len(reply) <= synth.MAX_OUTPUT and synth.has_vietnamese(reply)
    if kind == 'explanation':
        expected = _final_numbers(reference, ('Đáp số:',))
        got = _final_numbers(reply, ('Đáp số đúng:', 'Đáp số:'))
        return {'format_ok': format_ok, 'correct': format_ok and bool(expected & got)}
    if kind == 'error_correction':
        step = re.search(r'bước (\d+)', reference.splitlines()[0], re.IGNORECASE)
        mentioned = re.search(r'bước (\d+)', reply, re.IGNORECASE)
        expected = _final_numbers(reference, ('Đáp số đúng:',))
        got = _final_numbers(reply, ('Đáp số đúng:', 'Đáp số:'))
        right_step = bool(step and mentioned and step.group(1) == mentioned.group(1))
        return {'format_ok': format_ok, 'correct': format_ok and right_step and bool(expected & got)}
    raise ValueError(f'Loại mẫu chưa hỗ trợ: {kind}')


def summarize(records, replies):
    """replies: {'base': [...], 'fine_tuned': [...]} cùng thứ tự với records."""
    report = {'cases': len(records), 'variants': {}, 'paired': {}}
    scored = {}
    for variant, texts in replies.items():
        if len(texts) != len(records):
            raise ValueError(f'Số câu trả lời của {variant} không khớp số mẫu.')
        scored[variant] = [score(record, text) for record, text in zip(records, texts)]
        by_type = {}
        for record, result in zip(records, scored[variant]):
            bucket = by_type.setdefault(record['task_type'], {'n': 0, 'correct': 0, 'format_ok': 0})
            bucket['n'] += 1
            bucket['correct'] += result['correct']
            bucket['format_ok'] += result['format_ok']
        for bucket in by_type.values():
            bucket['accuracy'] = round(bucket['correct'] / bucket['n'], 4)
        total = sum(result['correct'] for result in scored[variant])
        report['variants'][variant] = {'accuracy': round(total / len(records), 4), 'correct': total, 'by_type': by_type}
    if {'base', 'fine_tuned'} <= set(scored):
        pairs = list(zip(scored['base'], scored['fine_tuned']))
        report['paired'] = {
            'both_correct': sum(b['correct'] and t['correct'] for b, t in pairs),
            'only_fine_tuned': sum(t['correct'] and not b['correct'] for b, t in pairs),
            'only_base': sum(b['correct'] and not t['correct'] for b, t in pairs),
            'both_wrong': sum(not b['correct'] and not t['correct'] for b, t in pairs),
        }
        report['decision'] = decision(report)
    return report


def decision(report):
    base, tuned = report['variants']['base'], report['variants']['fine_tuned']
    gain = tuned['accuracy'] - base['accuracy']
    drops = {kind: round(base['by_type'][kind]['accuracy'] - tuned['by_type'][kind]['accuracy'], 4)
             for kind in base['by_type'] if base['by_type'][kind]['accuracy'] - tuned['by_type'][kind]['accuracy'] > ADOPT_MAX_TYPE_DROP}
    adopt = gain >= ADOPT_MIN_GAIN and not drops
    reason = (f'Adapter hơn Base {gain * 100:+.1f} điểm phần trăm tổng thể'
              + (f'; giảm mạnh ở {drops}' if drops else '; không loại mẫu nào giảm quá 5 điểm'))
    return {'adopt_adapter': adopt, 'overall_gain': round(gain, 4), 'type_drops': drops, 'reason': reason}


def markdown(report):
    lines = ['# Đánh giá theo định dạng runtime', '', f'Số mẫu test: {report["cases"]}', '',
             '| Loại mẫu | Base | Fine-tuned |', '|---|---|---|']
    base, tuned = report['variants'].get('base'), report['variants'].get('fine_tuned')
    for kind in sorted((base or tuned)['by_type']):
        cells = [f'{v["by_type"][kind]["accuracy"] * 100:.1f}% ({v["by_type"][kind]["correct"]}/{v["by_type"][kind]["n"]})'
                 if v else '—' for v in (base, tuned)]
        lines.append(f'| {kind} | {cells[0]} | {cells[1]} |')
    lines.append(f'| **Tổng** | {base["accuracy"] * 100:.1f}% | {tuned["accuracy"] * 100:.1f}% |' if base and tuned else '')
    if 'decision' in report:
        verdict = 'NÊN DÙNG adapter' if report['decision']['adopt_adapter'] else 'KHÔNG dùng adapter, giữ Base'
        lines += ['', f'**Kết luận: {verdict}.** {report["decision"]["reason"]}.', '',
                  f'Cặp so sánh: {json.dumps(report["paired"], ensure_ascii=False)}']
    return '\n'.join(lines) + '\n'


def generate_replies(model, tokenizer, records, *, max_new_tokens, label):
    import torch

    replies, seconds = [], []
    for index, record in enumerate(records, 1):
        messages = record['messages'][:2]
        inputs = tokenizer.apply_chat_template(messages, add_generation_prompt=True, return_tensors='pt',
                                               return_dict=True).to('cuda:0')
        started = time.perf_counter()
        with torch.inference_mode():
            output = model.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=False,
                                    pad_token_id=tokenizer.pad_token_id)
        seconds.append(time.perf_counter() - started)
        replies.append(tokenizer.decode(output[0, inputs['input_ids'].shape[1]:], skip_special_tokens=True).strip())
        if index % 10 == 0 or index == len(records):
            print(f'{label}: {index}/{len(records)} mẫu · {sum(seconds) / len(seconds):.1f} giây/mẫu', flush=True)
    return replies, seconds


ADOPT_MIN_ADAPTER_ACCURACY = 0.90  # ngưỡng ghi tệp chọn adapter cho ứng dụng


def load_test_records(split_dir, limit):
    records = [json.loads(line) for line in (Path(split_dir) / 'test.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
    records = records[:limit] if limit else records
    if not records:
        raise ValueError('Tập test trống.')
    for record in records:
        if synth.runtime_issues(record):
            raise ValueError(f'Mẫu {record["id"]} không đúng định dạng runtime.')
    return records


def prepare_output(output_dir):
    output = Path(output_dir)
    if output.exists() and any(output.iterdir()):
        raise ValueError('Thư mục kết quả đánh giá đã có dữ liệu. Chọn thư mục mới.')
    return output


def write_results(output, records, replies, seconds, max_new_tokens, extra=None):
    report = summarize(records, replies)
    report['latency_seconds_mean'] = {name: round(sum(values) / len(values), 2) for name, values in seconds.items()}
    report['max_new_tokens'] = max_new_tokens
    report.update(extra or {})
    output.mkdir(parents=True, exist_ok=True)
    for variant, texts in replies.items():
        with (output / f'{variant}.jsonl').open('x', encoding='utf-8') as stream:
            for record, text in zip(records, texts):
                stream.write(json.dumps({'id': record['id'], 'task_type': record['task_type'], 'reply': text,
                                         **score(record, text)}, ensure_ascii=False) + '\n')
    (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    (output / 'REPORT.md').write_text(markdown(report), encoding='utf-8')
    print(markdown(report), flush=True)
    return report


def run(split_dir, adapter_dir, output_dir, *, limit=None, max_new_tokens=512, cache_dir=None):
    """Đánh giá trên GPU bằng transformers + PEFT (notebook Kaggle)."""
    import torch
    from peft import PeftModel

    import train_sft

    output = prepare_output(output_dir)
    records = load_test_records(split_dir, limit)
    # Trên Kaggle dùng chung bộ nhớ đệm model với lúc train (/kaggle/temp), không ghi vào /kaggle/working.
    cache = Path(cache_dir) if cache_dir else Path(output_dir).parent / 'hf-cache'
    cache.mkdir(parents=True, exist_ok=True)
    tokenizer, options = train_sft.load_tokenizer(cache)
    base = train_sft.quantized_base(torch, options)
    base.eval()
    base_replies, base_seconds = generate_replies(base, tokenizer, records, max_new_tokens=max_new_tokens, label='Base')
    tuned = PeftModel.from_pretrained(base, str(adapter_dir), is_trainable=False, token=False)
    tuned.eval()
    tuned_replies, tuned_seconds = generate_replies(tuned, tokenizer, records, max_new_tokens=max_new_tokens, label='Fine-tuned')
    return write_results(output, records, {'base': base_replies, 'fine_tuned': tuned_replies},
                         {'base': base_seconds, 'fine_tuned': tuned_seconds}, max_new_tokens)


def server_complete(url, messages, *, scale, lora_id, api_key, max_new_tokens, timeout):
    """Gọi llama.cpp (API kiểu OpenAI) với cùng cách bật/tắt LoRA mà backend dùng."""
    from urllib.request import ProxyHandler, Request, build_opener

    body = {'messages': messages, 'temperature': 0, 'top_p': 1, 'max_tokens': max_new_tokens, 'stream': False,
            'lora': [{'id': lora_id, 'scale': scale}]}
    headers = {'Content-Type': 'application/json'}
    if api_key:
        headers['Authorization'] = f'Bearer {api_key}'
    request = Request(f'{url.rstrip("/")}/v1/chat/completions', data=json.dumps(body, ensure_ascii=False).encode('utf-8'),
                      headers=headers, method='POST')
    with build_opener(ProxyHandler({})).open(request, timeout=timeout) as response:
        data = json.loads(response.read())
    return data['choices'][0]['message']['content'] or ''


def run_server(split_dir, server_url, output_dir, *, api_key=None, lora_id=0, limit=None, max_new_tokens=512,
               timeout=180, complete=server_complete):
    """Đánh giá Base (LoRA scale 0) và adapter (scale 1) qua server llama.cpp đang chạy trên máy."""
    output = prepare_output(output_dir)
    records = load_test_records(split_dir, limit)
    replies, seconds = {}, {}
    for variant, scale in (('base', 0.0), ('fine_tuned', 1.0)):
        replies[variant], seconds[variant] = [], []
        for index, record in enumerate(records, 1):
            started = time.perf_counter()
            replies[variant].append(complete(server_url, record['messages'][:2], scale=scale, lora_id=lora_id,
                                             api_key=api_key, max_new_tokens=max_new_tokens, timeout=timeout).strip())
            seconds[variant].append(time.perf_counter() - started)
            if index % 10 == 0 or index == len(records):
                print(f'{variant}: {index}/{len(records)} mẫu · {sum(seconds[variant]) / index:.1f} giây/mẫu', flush=True)
    return write_results(output, records, replies, seconds, max_new_tokens, {'runtime': 'llama.cpp server'})


def write_selection(report, path, training_manifest, artifacts=()):
    """Ghi tệp chọn adapter cho backend (TUTOR_SELECTION_PATH) chỉ khi đạt ngưỡng. Trả True nếu đã ghi."""
    import hashlib

    import train_sft

    tuned = report['variants']['fine_tuned']['accuracy']
    if not report.get('decision', {}).get('adopt_adapter') or tuned < ADOPT_MIN_ADAPTER_ACCURACY:
        print(f'Không ghi tệp chọn adapter: độ chính xác {tuned * 100:.1f}% hoặc kết luận chưa đạt ngưỡng.', flush=True)
        return False
    manifest = Path(training_manifest).resolve(strict=True)
    path = Path(path)
    if path.exists():
        raise ValueError('Tệp chọn adapter đã tồn tại. Xóa hoặc chọn đường dẫn khác.')
    selection = {
        'selected_model': 'final', 'fallback_model': 'base', 'model_id': train_sft.MODEL_ID,
        'model_revision': train_sft.MODEL_REVISION, 'acceptance_status': 'AUTO_CHECKS_PASSED',
        'accepted_adapter': {'path': 'adapter', 'training_manifest_sha256': hashlib.sha256(manifest.read_bytes()).hexdigest()},
        'training_manifest_path': str(manifest),
        'runtime_artifacts': {Path(item).name: hashlib.sha256(Path(item).read_bytes()).hexdigest() for item in artifacts},
        'evaluation': {'cases': report['cases'], 'base_accuracy': report['variants']['base']['accuracy'],
                       'adapter_accuracy': tuned, 'runtime': report.get('runtime', 'transformers')},
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(selection, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'Đã ghi tệp chọn adapter: {path}', flush=True)
    return True


def main(argv=None):
    import os

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--split-dir', type=Path, required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--adapter-dir', type=Path, help='Đánh giá trên GPU bằng transformers + PEFT.')
    source.add_argument('--server-url', help='Đánh giá qua server llama.cpp, ví dụ http://127.0.0.1:8085')
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--limit', type=int)
    parser.add_argument('--max-new-tokens', type=int, default=512)
    parser.add_argument('--cache-dir', type=Path)
    parser.add_argument('--api-key-env', default='TUTOR_LLM_API_KEY', help='Tên biến môi trường chứa API key của server.')
    parser.add_argument('--lora-id', type=int, default=0)
    parser.add_argument('--timeout', type=float, default=180)
    parser.add_argument('--selection-out', type=Path, help='Ghi tệp chọn adapter cho backend nếu đạt ngưỡng.')
    parser.add_argument('--training-manifest', type=Path, help='training-manifest.json của adapter (cần với --selection-out).')
    parser.add_argument('--artifact', type=Path, action='append', default=[], help='Tệp GGUF đã dùng, ghi SHA-256 vào tệp chọn.')
    options = parser.parse_args(argv)
    if options.selection_out and not options.training_manifest:
        parser.error('--selection-out cần --training-manifest.')
    try:
        if options.server_url:
            report = run_server(options.split_dir, options.server_url, options.output_dir,
                                api_key=os.environ.get(options.api_key_env), lora_id=options.lora_id, limit=options.limit,
                                max_new_tokens=options.max_new_tokens, timeout=options.timeout)
        else:
            report = run(options.split_dir, options.adapter_dir, options.output_dir, limit=options.limit,
                         max_new_tokens=options.max_new_tokens, cache_dir=options.cache_dir)
        if options.selection_out:
            write_selection(report, options.selection_out, options.training_manifest, options.artifact)
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        print(f'Dừng: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
