"""Build the V2.1 academic pilot from the pinned V2 archive and checked new examples."""

import argparse
import hashlib
import json
import re
import zipfile
from collections import Counter, defaultdict
from collections.abc import Iterable
from fractions import Fraction
from pathlib import Path
from urllib.parse import quote

import dataset
from curate_pilot import plain, sha, words
from curate_v2 import (
    DIAL,
    GSM,
    MODE,
    SEED,
    SOURCES,
    Candidate,
    checked_expression,
    clean_source,
    create,
    dial_examples,
    digest,
    gives_answer,
    gsm_examples,
    payload_jsonl,
    read_jsonl,
    sample_gsm,
    screen,
)

V2_SHA = "d27de7c6ac71f0dd2f18937494a40341e28e94999497e0a0133db56e8a365028"
QUAC = "QuAC"
QASC = "allenai/qasc"
SQUAD = "Stanford SQuAD 2.0"
VI = "AI Study Assistant V2.1 original exercises"
NEW_SOURCES = {
    QUAC: {
        "revision": "train_v0.2.json",
        "data_url": "https://s3.amazonaws.com/my89public/quac/train_v0.2.json",
        "data_sha256": "ff5cca5a2e4b4d1cb5b5ced68b9fce88394ef6d93117426d6d4baafbcc05c56a",
        "license": "CC-BY-SA-4.0",
        "license_url": "https://quac.ai/",
        "license_name": "LICENSE-CC-BY-SA-4.0.html",
        "license_sha256": "d1cd63655436c42fe085a144e682e3f5431e006fb46125a5c2163ce02eba8a97",
        "attribution": "Choi et al. (2018), QuAC, and the linked Wikipedia article contributors.",
    },
    QASC: {
        "revision": "a34ba204eb9a33b919c10cc08f4f1c8dae5ec070",
        "data_url": "https://huggingface.co/datasets/allenai/qasc/resolve/"
                    "a34ba204eb9a33b919c10cc08f4f1c8dae5ec070/default/train-00000-of-00001.parquet",
        "data_sha256": "b9a297b5ab55f1605c7682ffbb7042c26d7ecb9ff1e1aa5a820d4e791c8302d1",
        "license": "CC-BY-4.0",
        "license_url": "https://github.com/allenai/qasc#downloading-data",
        "license_name": "LICENSE-CC-BY-4.0.html",
        "attribution": "Khot, Clark, Guerquin, Jansen and Sabharwal (2020), QASC, Allen Institute for AI.",
    },
    SQUAD: {
        "revision": "train-v2.0.json",
        "data_url": "https://rajpurkar.github.io/SQuAD-explorer/dataset/train-v2.0.json",
        "data_sha256": "68dcfbb971bd3e96d5b46c7177b16c1a4e7d4bdef19fb204502738552dede002",
        "license": "CC-BY-SA-4.0",
        "license_url": "https://rajpurkar.github.io/SQuAD-explorer/",
        "license_name": "LICENSE-CC-BY-SA-4.0.html",
        "attribution": "Rajpurkar, Jia and Liang (2018), SQuAD 2.0, and the linked Wikipedia article contributors.",
    },
}
OLD_HOLDS = {
    "v2-dial-544": "ambiguous stopping condition and no useful diagnosis after the learner asks for clarification",
    "v2-dial-428": "non-instructional greeting inside a tutoring exchange",
    "v2-dial-481": "malformed and uncertain hint",
    "v2-dial-1273": "unsupported claim about a company keeping all sale proceeds",
    "v2-dial-1494": "non-actionable feedback",
    "v2-dial-1841": "ambiguous remainder versus savings wording",
    "v2-dial-2125": "inconsistent age difference",
    "v2-rule-modifier-role-vi-01": "unnatural target phrasing",
}
IRRELEVANT = re.compile(r"\b(?:songs?|singers?|albums?|singles?|episodes?|cast members?|box office|"
                        r"comic book|football|wrestl\w+|cricket|rapper|celebrity|championship|battles?|"
                        r"wars?|atomic bombs?|ammunition|pesticides?|bacteria|infections?|human disease)\b", re.IGNORECASE)
AMBIGUOUS_OPTIONS = re.compile(r"\b(?:all|none|some|both) of (?:the above|these|them)\b", re.IGNORECASE)
NOTE = re.compile(r"\[[0-9]+\]|\{\{| \(edit\)|\[citation needed\]|\[who\?\]|\bANS\b", re.IGNORECASE)
NUMERIC_ANSWER = re.compile(r"(?<![\d./])(-?\d+(?:\.\d+)?(?:\s*[/×÷*+-]\s*-?\d+(?:\.\d+)?){1,4})"
                            r"\s*=\s*(-?\d+(?:\.\d+)?)(?![\d/]|[.,]\d)")
STOP = {
    "what", "which", "who", "where", "when", "how", "why", "did", "does", "the", "with", "from",
    "and", "have", "that", "this", "name", "were", "some", "there", "any", "about", "because",
    "can", "could", "would", "should", "says", "been", "much", "more", "will", "their", "they", "such",
}
TOPICS = {
    "technology": r"engineering|computers?|computing|software|telegraph|printing|invention|technology",
    "economics": r"econom\w+|finance|currency|capitalis\w*|trade|industr\w+|commerce|agricultur\w+",
    "science": r"astronom\w+|geolog\w+|weather|climate|chemistr\w+|physical science|electric\w+|"
               r"physics|chemical|energy|magnet\w+|science|fossil|solar|planet",
    "natural_science": r"animal\w*|plants?|forest\w*|oceans?|marine|species|ecolog\w+|habitat|flora|"
                       r"erosion|reptile\w*|botan\w+|evolution|bird\w*|mammal\w*",
    "humanities": r"architectur\w+|literatur\w+|philosoph\w+|histor\w+|linguist\w+|language|"
                  r"writing|education|museum|script|religion|cultur\w+|alphabet",
    "earth_science": r"geograph\w+|continent|historic sites|countries|territor\w+|city|"
                     r"cities|migration|landscap\w+|countries|population|mountain",
}


def load_v2(path):
    if sha(path) != V2_SHA:
        raise ValueError("V2 archive checksum mismatch.")
    with zipfile.ZipFile(path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        payload = {name: archive.read(name) for name in manifest["sha256"]}
    if any(hashlib.sha256(value).hexdigest() != manifest["sha256"][name] for name, value in payload.items()):
        raise ValueError("V2 member checksum mismatch.")
    candidates = []
    for split in dataset.SPLITS:
        for raw in payload[f"{split}.jsonl"].splitlines():
            row = json.loads(raw)
            meta = manifest["records"][row["id"]]
            if meta["source_group"] != row["source_group"] or meta["split"] != split:
                raise ValueError("V2 provenance mismatch.")
            locator = {k: v for k, v in meta.items() if k not in {"source", "language", "subject", "split", "source_group"}}
            locator["v2_split"] = split
            candidates.append(Candidate(row, meta["source"], meta["language"], meta["subject"], locator))
    if len(candidates) != 844 or len({row.data["id"] for row in candidates}) != 844:
        raise ValueError("Expected the 844 distinct historical V2 rows.")
    return manifest, payload, candidates


def equation_issue(text):
    for match in NUMERIC_ANSWER.finditer(text):
        try:
            if checked_expression(match[1]) != Fraction(match[2]):
                return True
        except (ValueError, SyntaxError, ZeroDivisionError, OverflowError):
            return True
    return False


def tutor_issue(candidate):
    turns = candidate.data["messages"][1:]
    if not all(clean_source(turn["content"]) for turn in turns):
        return "scope_or_privacy"
    final_hint = candidate.locator.get("verified_final")
    for turn in turns[1::2]:
        text = turn["content"]
        if len(words(text)) < 4 or re.fullmatch(r"\W*(?:hello|hi|yes|correct|not quite|good job)\W*", text, re.IGNORECASE):
            return "insufficient_response"
        if equation_issue(text):
            return "arithmetic"
        if candidate.source == DIAL and final_hint is not None and gives_answer(text, Fraction(final_hint)):
            return "hint_reveals_target"
    return None


def ranked_topic(title, text, default=None):
    ranked = [(2 * len(re.findall(pattern, title, re.IGNORECASE)) + len(re.findall(pattern, text, re.IGNORECASE)), tag)
              for tag, pattern in TOPICS.items()]
    count, tag = max(ranked)
    return tag if count else default


def external(ident, source, subject, family, task, turns, locator):
    row = create(ident, source, "en", subject, family, task, turns, {**locator, "rule": "source-adaptation"})
    info = NEW_SOURCES[source]
    attribution = f"{source} @{info['revision']} | Published license: {info['license']}"
    row.data["source_permission"] = f"{MODE} | {attribution}"
    row.data["license"] = info["license"]
    return row


def extract_quac_turn(context, entry):
    question = entry["question"].strip()
    answer = entry["orig_answer"]["text"].strip()
    if (not 5 <= len(words(question)) <= 26 or not question.endswith("?") or not clean_source(question)
            or NOTE.search(question) or entry["yesno"] != "x"):
        return None
    if answer == "CANNOTANSWER":
        return question, "The supplied excerpt does not establish the answer to that question.", True
    start = entry["orig_answer"]["answer_start"]
    if (not 4 <= len(words(answer)) <= 35 or start < 0 or context[start:start + len(answer)] != answer
            or not clean_source(answer) or NOTE.search(answer)
            or len(answer) >= len(context) * 0.6):
        return None
    # Avoid unsupported assertions outside the exact source span.
    return question, f'The excerpt states: “{answer}”', False


def article_source(title):
    title = title.replace("_", " ")
    return f"wikipedia-article-{digest(plain(title))[:16]}", f"https://en.wikipedia.org/wiki/{quote(title.replace(' ', '_'), safe='_')}"


def quac_examples(path, counters):
    for article in json.loads(path.read_text(encoding="utf-8"))["data"]:
        title = article["title"].strip()
        family, article_url = article_source(title)
        for paragraph in article["paragraphs"]:
            counters["quac_sections_scanned"] += 1
            context = paragraph["context"].removesuffix("CANNOTANSWER").rstrip()
            subject = ranked_topic(f"{title} {article['section_title']}", context)
            if (not subject or not 380 <= len(context) <= 2000 or NOTE.search(context)
                    or IRRELEVANT.search(title + " " + context) or not clean_source(title + " " + context)):
                continue
            pairs = []
            locators = []
            leading_bad_context = re.compile(r"\b(?:he|she|they|his|her|their|it)\b", re.IGNORECASE)
            for entry in paragraph["qas"]:
                turn = extract_quac_turn(context, entry)
                if turn is None:
                    break
                question, response, missing = turn
                if not pairs and (missing or leading_bad_context.search(question)):
                    # Preserve the original prefix, without stitching across discarded turns.
                    break
                if any(plain(question) == plain(previous[0]) for previous in pairs):
                    break
                locators.append(entry["id"])
                pairs.append((question, response, missing))
                if len(pairs) == 3 or missing:
                    break
            if len(pairs) < 2:
                continue
            first = (f"Use only the reference excerpt from \"{title}\". If the excerpt does not establish an answer, say so.\n\n"
                     f"Reference excerpt:\n{context}\n\nQuestion: {pairs[0][0]}")
            turns = [first, pairs[0][1], *(text for q, a, _ in pairs[1:] for text in (q, a))]
            yield external(f"v21-quac-{digest(paragraph['id'])[:16]}", QUAC, subject, family, "source_grounding",
                           turns, {"paragraph": paragraph["id"], "qa_ids": locators, "source_article": title,
                                   "source_article_url": article_url, "section": article["section_title"],
                                   "turns": len(pairs), "includes_abstention": pairs[-1][2], "question": pairs[0][0],
                                   "split_at_source": "train", "check": "contiguous turns and literal answer offsets"})


def squad_examples(path, counters):
    for article in json.loads(path.read_text(encoding="utf-8"))["data"]:
        title = article["title"].replace("_", " ").strip()
        family, article_url = article_source(title)
        for paragraph in article["paragraphs"]:
            counters["squad_sections_scanned"] += 1
            context = paragraph["context"].strip()
            subject = ranked_topic(title, context)
            if (not subject or not 380 <= len(context) <= 1850 or NOTE.search(context)
                    or IRRELEVANT.search(title + " " + context) or not clean_source(title + " " + context)):
                continue
            questions = sorted(paragraph["qas"], key=lambda row: digest(f"{SEED}:{row['id']}"))
            for entry in questions:
                question = entry["question"].strip()
                if (not 7 <= len(words(question)) <= 25 or not question.endswith("?") or not clean_source(question)
                        or NOTE.search(question) or IRRELEVANT.search(question)):
                    continue
                subject_words = {word for word in words(question) if len(word) > 3 and word not in STOP}
                context_words = set(words(context))
                if len(subject_words & context_words) < 2:
                    continue
                missing = entry["is_impossible"]
                if missing:
                    if entry["answers"] or not entry["plausible_answers"] or digest(entry["id"])[0] not in "0123":
                        continue
                    response = "The supplied excerpt does not establish the answer to that question."
                    evidence = "official impossible label; plausible span withheld"
                else:
                    spans = entry["answers"]
                    if len(spans) != 1:
                        continue
                    answer = spans[0]["text"].strip()
                    start = spans[0]["answer_start"]
                    if (not 3 <= len(words(answer)) <= 28 or start < 0 or context[start:start + len(answer)] != answer
                            or not clean_source(answer) or NOTE.search(answer) or IRRELEVANT.search(answer)):
                        continue
                    response = f'The excerpt states: “{answer}”'
                    evidence = "exact labelled answer span in excerpt"
                prompt = (f"Use only the reference excerpt from \"{title}\". If the excerpt does not establish an answer, say so.\n\n"
                          f"Reference excerpt:\n{context}\n\nQuestion: {question}")
                yield external(f"v21-squad-{entry['id']}", SQUAD, subject, family, "source_grounding", [prompt, response],
                               {"source_id": entry["id"], "source_article": title, "source_article_url": article_url,
                                "includes_abstention": missing, "question": question, "split_at_source": "train", "check": evidence})
                break


def qasc_examples(path, counters):
    import duckdb

    rows = duckdb.read_parquet(str(path)).project('id, question, choices, "answerKey", fact1, fact2, combinedfact')
    for ident, question, choices, key, first, second, combined in rows.fetchall():
        counters["qasc_rows_scanned"] += 1
        labels = dict(zip(choices["label"], choices["text"], strict=True))
        if key not in labels or not question.endswith("?") or not 5 <= len(words(question)) <= 28:
            continue
        answer = labels[key]
        normal_answer = tuple(words(answer))
        if not 1 <= len(normal_answer) <= 4 or min(map(len, (first, second, combined))) < 17:
            continue
        if any(NOTE.search(part) or not clean_source(part) or IRRELEVANT.search(part)
               for part in (question, first, second, combined, answer)):
            continue
        if any(re.search(r"\bclouds? (?:is|are) made (?:of|up of) water vapor\b", text, re.IGNORECASE)
               for text in (first, second, combined)):
            continue
        padded_facts = [" " + " ".join(words(fact)) + " " for fact in (first, second)]
        phrase = " " + " ".join(normal_answer) + " "
        if not any(phrase in fact for fact in padded_facts) or phrase not in " " + " ".join(words(combined)) + " ":
            continue
        essentials = {token for token in words(combined) if len(token) > 3 and token not in STOP}
        support = set(words(first + " " + second))
        if not essentials or len(essentials & support) / len(essentials) < 0.75:
            continue
        question_terms = set(words(question)) - STOP
        connector = set(words(first)) & set(words(second)) - STOP
        if (len(question_terms & support) < 2 or not any(len(term) > 3 for term in connector)
                or phrase in f" {' '.join(words(question))} "):
            continue
        distractors = []
        seen = {normal_answer}
        for label, option in labels.items():
            norm = tuple(words(option))
            option_phrase = " " + " ".join(norm) + " "
            if (label == key or norm in seen or not 1 <= len(norm) <= 6
                    or AMBIGUOUS_OPTIONS.search(option) or not clean_source(option) or IRRELEVANT.search(option)
                    or any(option_phrase in text for text in [phrase, *padded_facts])
                    or phrase in option_phrase):
                continue
            distractors.append(option)
            seen.add(norm)
        if len(distractors) < 3:
            continue
        seed = digest(ident)
        options = sorted([answer, *sorted(distractors, key=lambda value: digest(seed + value))[:3]],
                         key=lambda value: digest(value + seed))
        correct_index = options.index(answer)
        subject = ranked_topic("", first + " " + second, "science")
        family = f"qasc-facts-{digest(plain(first))[:16]}"
        prompt = (
            "Using only the two supplied facts, choose one option. Give JSON with correct_option_index "
            "(zero-based) and explanation.\n\n"
            f"Fact 1: {first}\nFact 2: {second}\n\n{question}\n"
            + "\n".join(f"{i}. {option}" for i, option in enumerate(options))
        )
        response = json.dumps({"correct_option_index": correct_index,
                               "explanation": f"{first} {second} Therefore, {combined.rstrip('.')}. "
                                              f"The supported option is {answer}."}, ensure_ascii=False)
        yield external(f"v21-qasc-{ident.lower()}", QASC, subject, family, "practice", [prompt, response],
                       {"source_id": ident, "source_answer_key": key, "correct_option_index": correct_index,
                        "question": question, "source_facts": [digest(plain(fact)) for fact in (first, second)],
                        "split_at_source": "train", "check": "source answer key, literal correct choice and fact overlap"})


def choose_by_diversity(rows: Iterable[Candidate], target, group_limit, *, prioritize_missing=False):
    queues = defaultdict(list)
    for row in rows:
        queues[row.subject].append(row)
    for subject in queues:
        queues[subject].sort(key=lambda row: (prioritize_missing and not row.locator.get("includes_abstention", False),
                                             digest(f"{SEED}:{row.data['id']}")))
    chosen = []
    groups = Counter()
    for index in range(max(map(len, queues.values()), default=0)):
        for subject in sorted(queues):
            if index >= len(queues[subject]):
                continue
            row = queues[subject][index]
            group = row.data["source_group"]
            if groups[group] < group_limit:
                chosen.append(row)
                groups[group] += 1
            if len(chosen) >= target:
                return chosen
    return chosen


def link_shared_facts(rows):
    # Components are formed before splitting so even a fact used on opposite
    # sides of two QASC rows cannot cross from training into holdout.
    families = defaultdict(set)
    for row in rows:
        first, second = row.locator["source_facts"]
        families[first].add(second)
        families[second].add(first)
    components = {}
    for root in sorted(families):
        if root in components:
            continue
        pending = [root]
        while pending:
            fact = pending.pop()
            if fact in components:
                continue
            components[fact] = root
            pending.extend(families[fact] - components.keys())
    for row in rows:
        component = components[row.locator["source_facts"][0]]
        row.data["source_group"] = f"qasc-facts-{component[:16]}"


def assign_splits(rows, fixed_groups):
    groups = defaultdict(list)
    for row in rows:
        groups[dataset.normalize(row.data["source_group"])].append(row)
    distribution = Counter((row.source, row.language, row.subject) for row in rows)
    targets = {"train": 0.8, "validation": 0.1, "test": 0.1}
    assigned = {name: [] for name in dataset.SPLITS}
    counts = {name: Counter() for name in targets}

    def add(split, group):
        assigned[split].extend(group)
        counts[split].update((row.source, row.language, row.subject) for row in group)

    for name, group in sorted(groups.items()):
        if name in fixed_groups:
            add(fixed_groups[name], group)
    new = ((name, group) for name, group in groups.items() if name not in fixed_groups)
    for _, group in sorted(new, key=lambda kv: (-len(kv[1]), digest(f"{SEED}:{kv[0]}"))):
        keys = {(row.source, row.language, row.subject) for row in group}
        split = max(targets, key=lambda name: (
            0.65 * (targets[name] - (len(assigned[name]) + 0.5 * len(group)) / len(rows))
            + 0.35 * sum(targets[name] - counts[name][key] / distribution[key] for key in keys) / len(keys)
        ))
        add(split, group)
    for selected in assigned.values():
        selected.sort(key=lambda row: digest(f"{SEED}:{row.data['id']}"))
    return assigned


def vi_examples():
    # New authored Vietnamese fixtures. Unlike adapted public datasets, these
    # do not represent independently sourced labels or human-approved examples.
    dialogues = [
        ("math", "mean-missing", "hint_only",
         "Ba ngày em đọc trung bình 18 trang/ngày. Hai ngày đầu lần lượt là 15 và 21 trang. Chỉ gợi ý cách tìm số trang ngày cuối, đừng tính hộ.",
         "Trước hết em hãy tìm tổng số trang cần đọc trong ba ngày. Sau đó lấy tổng ấy trừ đi số trang của hai ngày đã biết.",
         "Vậy tổng là 54, trừ 15 và 21 thì được 18 trang, đúng không?",
         "Đúng. Kiểm tra bằng cách cộng 15 + 21 + 18 = 54 rồi chia 54 cho 3, ta được 18 trang mỗi ngày."),
        ("math", "ratio-units", "error_feedback",
         "Em chạy 1,8 km trong 12 phút rồi ghi vận tốc là 0,15 km/h. Em nhầm ở đâu? Gợi ý thôi.",
         "Phép chia của em đang cho số ki-lô-mét trong một phút. Hãy giữ giá trị đó, rồi hỏi một giờ có bao nhiêu phút để đổi đơn vị.",
         "Em cần nhân 0,15 với 60, được 9 km/h.",
         "Đúng. Em giữ cùng quãng đường trong mỗi phút rồi quy về 60 phút. Khi ghi đơn vị, bước trung gian là km/phút."),
        ("math", "probability-without-replacement", "hint_only",
         "Hộp có 4 bi xanh, 3 bi vàng. Lấy hai bi liên tiếp không hoàn lại. Em muốn tự tính xác suất cả hai bi đều xanh. Gợi ý bước chọn phân số thứ hai.",
         "Hãy giả sử lần đầu đã lấy trúng bi xanh. Sau lần đó, kiểm tra riêng số bi xanh còn lại và tổng số bi còn trong hộp. Hai số này sẽ tạo phân số cho lần thứ hai.",
         "Lần đầu là 4/7, lần hai là 3/6. Nhân lại ra 2/7 phải không?",
         "Phải. Hai phân số lần lượt tính khả năng lần đầu xanh và khả năng lần hai xanh khi đã biết lần đầu xanh. Tích 4/7 × 3/6 = 2/7."),
        ("math", "negative-distributive", "error_feedback",
         "Em khai triển -2(x - 5) thành -2x - 10. Chỉ ra chỗ em cần tự kiểm tra.",
         "Em đã nhân đúng với x. Hãy viết riêng phép nhân của -2 với số hạng thứ hai, kể cả dấu của số hạng đó.",
         "Số hạng thứ hai là -5 và âm nhân âm ra dương. Kết quả -2x + 10 đúng không?",
         "Đúng. Hai tích là (-2) × x và (-2) × (-5). Em có thể thay x = 0 để đối chiếu nhanh hai biểu thức."),
        ("math", "subtraction-total", "step_by_step",
         "Một khoản chi 120 nghìn đồng giảm 15 nghìn mỗi tuần và không phát sinh khoản mới. Từ 120 xuống còn 45 mất bao nhiêu tuần? Giải thích phép tính.",
         "Mức giảm cần đạt là 120 - 45 = 75 nghìn đồng. Mỗi tuần giảm 15 nghìn nên 75 / 15 = 5 tuần. Kiểm tra lại: 120 - 15 × 5 = 45.",
         "Nếu mỗi tuần mức giảm khác nhau thì có chia như vậy được không?",
         "Chỉ chia trực tiếp khi mức giảm mỗi tuần không đổi. Nếu mức giảm thay đổi, hãy cộng mức giảm của từng tuần và tìm tuần đầu tiên tổng đó đạt hoặc vượt 75 nghìn."),
        ("math", "discount-baseline", "error_feedback",
         "Giá quyển sách tăng 20%, rồi giảm 20%. Em nghĩ nó trở lại giá cũ. Đừng cho kết quả, hãy gợi ý để em thử bằng số dễ tính.",
         "Em hãy lấy giá ban đầu là 100 đơn vị, tính giá sau khi tăng, rồi xác định lần giảm sau đó đang lấy 20% của số nào.",
         "Sau khi tăng là 120, giảm 24 thì còn 96. Hai tỉ lệ giống nhau nhưng mốc tính khác nhau.",
         "Đúng. 20% ở lần thứ nhất tính trên 100, còn 20% ở lần thứ hai tính trên 120. Kết luận của em đúng cho bất kỳ giá ban đầu dương nào nếu giữ hai tỉ lệ này."),
        ("math", "inverse-step", "multi_turn",
         "Giải đến bước đầu thôi nhé: 3(x + 2) = 21. Em nên trừ 2 hay chia 3 trước?",
         "Vế trái có cả ngoặc được nhân với 3. Hãy chia hai vế cho 3 trước; giữ nguyên cả biểu thức trong ngoặc ở bước này.",
         "Em viết được x + 2 = 7. Trừ 2 ở hai vế thì x = 5. Em thay lại được 21.",
         "Đúng. Em đã dùng phép biến đổi ngược theo thứ tự từ ngoài vào trong và kiểm tra lại bằng phép thế."),
        ("math", "odd-prime", "misconception",
         "Mọi số lẻ lớn hơn 1 có phải số nguyên tố không? Nếu sai chỉ em cách tìm phản ví dụ.",
         "Hãy thử nhân hai số lẻ lớn hơn 1. Tích vẫn lẻ mà có ít nhất một ước khác 1 và chính nó.",
         "Em chọn 3 × 3 = 9. Vì 9 chia hết cho 3 nên mệnh đề sai.",
         "Đúng. Chỉ cần một số như 9 để bác bỏ mệnh đề nói về mọi số lẻ. Điều đó vẫn để ngỏ việc một số số lẻ, chẳng hạn 3 và 5, là số nguyên tố."),
        ("programming", "mutable-alias", "hint_only",
         "Python: a = [2, 4]; b = a; b.append(6). Chỉ gợi ý em đoán a có thay đổi không, đừng ghi danh sách kết quả.",
         "Hãy xét phép gán b = a tạo danh sách mới hay chỉ thêm một tên trỏ tới danh sách đang có. Sau đó xác định append tác động tới tên hay tới đối tượng.",
         "Hai tên trỏ cùng một danh sách, nên a cũng thấy số 6. Muốn độc lập thì dùng b = a.copy()?",
         "Đúng trong ví dụ này. a.copy() tạo một danh sách ngoài mới. Nếu có danh sách lồng bên trong, bản sao nông vẫn chia sẻ các phần tử lồng."),
        ("programming", "edge-zero", "error_feedback",
         "Em viết count_even(xs) bằng cách trả về sum(x > 0 and x % 2 == 0 for x in xs). Với [0, -2, 3] em chỉ nhận được 0. Đề chỉ nói đếm số chẵn.",
         "Điều kiện x > 0 đang loại cả 0 lẫn các số chẵn âm. Thử bỏ điều kiện về dấu và chỉ giữ phép kiểm tra phần dư.",
         "Dùng sum(x % 2 == 0 for x in xs) thì ví dụ ra 2.",
         "Đúng. 0 và -2 chia hết cho 2; 3 thì không. Một ca [] cũng hữu ích để xác nhận hàm trả 0 khi không có phần tử."),
        ("programming", "dedup-order", "multi_turn",
         "Em muốn bỏ phần tử trùng trong [3,1,3,2,1] mà vẫn giữ thứ tự xuất hiện đầu tiên. Vì sao chuyển thẳng sang set chưa đủ?",
         "Set trả lời nhanh câu hỏi một phần tử đã xuất hiện chưa, nhưng thứ tự duyệt của set không biểu diễn thứ tự xuất hiện. Hãy dùng một danh sách riêng để lưu kết quả trong lúc duyệt đầu vào.",
         "Em duyệt lần lượt, nếu phần tử chưa có trong seen thì thêm vào cả seen và result. Em ra [3, 1, 2].",
         "Đúng. seen lo tra cứu, result lo thứ tự. Cách dùng set yêu cầu phần tử có thể băm; các số nguyên của em đáp ứng điều này."),
        ("programming", "mutable-boundary", "error_feedback",
         "Đề bắt in 3, 4, 5. Em dùng range(3, 5) nhưng mất 5. Hãy giải thích vì sao.",
         "range nhận mốc dừng theo kiểu loại trừ. Giá trị bắt đầu được lấy, còn mốc dừng không được lấy. Hãy đặt mốc dừng cao hơn giá trị cuối cần in một đơn vị.",
         "Vậy range(3, 6) ra đúng. Nếu em viết [3:6] cho slicing thì vị trí 6 cũng bị bỏ?",
         "Đúng. Trong kiểu cắt thông thường, chỉ số cuối cũng bị loại; các vị trí 3, 4 và 5 được lấy nếu chúng tồn tại."),
        ("programming", "modulo-buckets", "multi_turn",
         "Em cần chia lượt 0, 1, 2, 3, 4, 5 luân phiên vào nhóm A, B, C rồi lặp lại. Nên dùng phép chia nguyên hay phần dư?",
         "Nhìn vào ba lượt đầu: em muốn ba giá trị khác nhau rồi quay lại giá trị đầu. Hãy tính phần dư theo 3 cho từng lượt để xem mẫu lặp.",
         "Em được 0,1,2,0,1,2 và có thể dùng kết quả đó làm chỉ số vào danh sách nhóm.",
         "Đúng. Phần dư theo 3 luôn thuộc tập 0, 1, 2. Chia nguyên cho 3 lại cho cùng thương ở ba lượt đầu, nên không thể dùng trực tiếp làm chỉ số luân phiên."),
        ("programming", "string-int", "error_feedback",
         "Em đọc hai số từ input() rồi nhập 8 và 9, nhưng cộng lại ra '89'. Em cần sửa chỗ nào?",
         "input() trả chuỗi. Phép cộng hai chuỗi nối chúng với nhau, vì thế em cần chuyển từng đầu vào sang số trước khi cộng.",
         "Nếu đề nói chắc chắn nhập số nguyên, dùng int(input()) ở cả hai dòng được chứ?",
         "Được. Với giả định của đề, mỗi chuỗi được chuyển thành số nguyên và phép cộng cho 17. Nếu đầu vào có thể sai định dạng, em sẽ cần xử lý ValueError."),
        ("science", "condensation-glass", "multi_turn",
         "Cốc nước đá đọng giọt bên ngoài. Em nghĩ nước trong cốc thấm ra. Có cách kiểm tra ý tưởng đó không?",
         "Chọn một cốc nguyên vẹn và đậy miệng cốc. Em có thể thêm màu thực phẩm vào nước trong cốc, lau khô mặt ngoài, rồi quan sát giọt mới có màu hay không.",
         "Nếu giọt bên ngoài trong suốt thì có thể nước đó đến từ không khí?",
         "Đúng. Kết quả phù hợp với việc hơi nước trong không khí ngưng tụ khi gặp mặt cốc lạnh; nó không ủng hộ giả thuyết dung dịch màu thấm qua thành cốc."),
        ("science", "parallel-circuit", "error_feedback",
         "Hai bóng mắc song song vào nguồn lý tưởng. Em nghĩ tháo một bóng thì mạch của bóng còn lại cũng hở. Em nên vẽ lại phần nào?",
         "Hãy tô đường đi từ một cực nguồn qua bóng còn lại về cực kia. Xem thử đường đó có đi qua nhánh vừa tháo hay không.",
         "Đường của bóng còn lại đi riêng, nên tháo một nhánh không cắt đường đó.",
         "Đúng. Mỗi nhánh song song nối trực tiếp giữa hai cực nguồn. Với giả định nguồn lý tưởng, nhánh còn lại vẫn nhận cùng hiệu điện thế."),
        ("science", "density-control", "multi_turn",
         "Tại sao khối gỗ 100 g nổi mà viên kim loại 20 g chìm? Có phải vật nhẹ luôn nổi?",
         "Không thể chỉ dựa vào khối lượng. Em hãy so lượng vật chất trong cùng một thể tích; đại lượng cần xét là khối lượng riêng so với chất lỏng.",
         "Nếu hai vật cùng thể tích, vật nặng hơn có khối lượng riêng lớn hơn, đúng không?",
         "Đúng. Khối lượng riêng bằng khối lượng chia thể tích; giữ thể tích như nhau thì khối lượng lớn hơn cho khối lượng riêng lớn hơn."),
        ("science", "phase-change", "error_feedback",
         "Nước tinh khiết đang sôi trong nồi hở ở áp suất gần như không đổi. Em nghĩ tăng công suất luôn làm nhiệt độ nước lỏng tăng. Em bỏ sót yếu tố nào?",
         "Hãy nghĩ phần năng lượng tăng thêm được dùng vào nhiệt độ hay chuyển nước lỏng sang hơi khi hệ đã tới điểm sôi.",
         "Nếu vẫn đang sôi ở cùng áp suất thì nước hóa hơi nhanh hơn, nhiệt độ gần như giữ nguyên.",
         "Đúng trong mô hình đang xét. Thay đổi áp suất có thể làm đổi nhiệt độ sôi, nên giả định về áp suất là quan trọng."),
        ("science", "plant-fair-comparison", "multi_turn",
         "Em muốn thử xem ánh sáng ảnh hưởng tốc độ lớn của cây. Một chậu để ngoài trời, một chậu trong góc phòng là đủ chưa?",
         "Hai vị trí có thể khác cả nhiệt độ, độ ẩm và lượng nước. Hãy nêu các yếu tố cần giữ giống nhau và chỉ thay mức chiếu sáng.",
         "Em sẽ dùng cùng giống, loại đất, lượng nước, thời gian đo và đặt vài chậu ở mỗi mức sáng.",
         "Hợp lý. Nếu có thể, giữ thêm nhiệt độ gần giống nhau và đo mức tăng chiều cao từ cùng một mốc ban đầu. Nhiều chậu giúp giảm ảnh hưởng của khác biệt từng cây."),
        ("language", "english-since-for", "error_feedback",
         "Em viết I have studied English since three years. Sửa giúp em nhưng giải thích vì sao bằng tiếng Việt.",
         "Three years là khoảng thời gian nên dùng for. Câu sửa là I have studied English for three years. Since dùng khi theo sau là mốc bắt đầu, chẳng hạn since 2022.",
         "Vậy từ lúc em vào đại học thì dùng since I started university?",
         "Đúng. Mệnh đề I started university chỉ một mốc bắt đầu. Nếu em nêu khoảng thời gian đã học, chẳng hạn four semesters, hãy dùng for."),
        ("language", "english-false-friend", "multi_turn",
         "Khi hỏi đường, em muốn nói 'rẽ trái ở ngã tư tiếp theo'. Nói Turn left at the next crossroads ổn không?",
         "Ổn. Turn left at the next intersection cũng tự nhiên. At chỉ vị trí của thao tác rẽ; next giúp phân biệt với những ngã tư phía sau.",
         "Nếu muốn nói đi qua ngã tư rồi mới rẽ thì còn dùng at không?",
         "Hãy dùng after để thể hiện thứ tự: Turn left after the intersection. Nếu cần chỉ đúng chỗ rẽ, em có thể bổ sung tên đường hoặc một địa điểm dễ nhận ra."),
        ("economics", "opportunity-cost-budget", "multi_turn",
         "Em chỉ đủ tiền chọn một lớp tối. Nếu chọn lớp lập trình thì chi phí cơ hội có phải là tiền học phí của lớp em chọn không?",
         "Học phí là khoản tiền trả trực tiếp. Chi phí cơ hội là giá trị của lựa chọn tốt nhất mà em phải từ bỏ vì không thể học cả hai.",
         "Nếu lựa chọn tốt thứ hai là lớp tiếng Anh thì lợi ích em kỳ vọng từ lớp đó là phần phải cân nhắc?",
         "Đúng. Hãy xét lợi ích ròng của lựa chọn thay thế tốt nhất trong các lựa chọn em thực sự có thể chọn."),
        ("economics", "sunk-cost-time", "error_feedback",
         "Em đã mua vé xem buổi diễn, nhưng giờ có việc quan trọng hơn. Em nghĩ bắt buộc phải đi vì tiền vé đã mất. Có sai lầm nào trong cách nghĩ đó?",
         "Nếu vé không hoàn tiền và không chuyển nhượng được thì tiền đã trả giống nhau dù em đi hay không. Hãy cân nhắc lợi ích và chi phí phát sinh từ bây giờ.",
         "Nếu có thể bán lại vé thì tiền bán lại có liên quan vì phụ thuộc vào quyết định?",
         "Đúng. Khoản có thể thu hồi nếu em không đi là yếu tố còn thay đổi được. Nó khác với phần tiền đã trả mà em chắc chắn không lấy lại được."),
        ("humanities", "claim-vs-evidence", "multi_turn",
         "Bản ghi chỉ nói lớp đã thay giờ học vào tháng Chín và tuần sau số người đi đúng giờ tăng. Em có thể viết việc đổi giờ chắc chắn gây ra thay đổi không?",
         "Bản ghi cho thấy thứ tự xảy ra và mối liên hệ theo thời gian. Muốn kết luận nguyên nhân, cần xem có yếu tố thay đổi cùng lúc hay có dữ liệu đối chiếu phù hợp không.",
         "Em viết 'sau khi đổi giờ, tỷ lệ đúng giờ tăng; cần thêm dữ liệu để biết nguyên nhân'?",
         "Cách diễn đạt phù hợp với bằng chứng đã nêu. Phần đầu tường thuật quan sát, phần sau nêu giới hạn của kết luận."),
        ("study_skills", "active-recall", "multi_turn",
         "Em đọc lại bài nhiều lần, nhìn vào thấy quen nhưng gấp vở thì không trình bày được. Em thử cách nào?",
         "Sau một đoạn ngắn, hãy gấp vở và tự viết hai ý chính hoặc trả lời một câu hỏi. Mở vở đối chiếu rồi đánh dấu đúng phần mình quên hoặc hiểu lệch.",
         "Sau khi đối chiếu em nên đọc lại cả chương hay chỉ chỗ sai?",
         "Hãy ưu tiên chỗ sai và làm lại câu hỏi sau một khoảng nghỉ. Chỉ quay lại cả chương nếu các chỗ sai cho thấy em thiếu một ý nền chung."),
    ]
    for subject, family, skill, *turns in dialogues:
        if not all(clean_source(turn) for turn in turns) or any(equation_issue(turn) for turn in turns[1::2]):
            raise ValueError(f"Invalid authored fixture: {family}.")
        row = create(f"v21-vi-{family}", VI, "vi", subject, f"v21-original-{family}", skill, turns,
                     {"rule": family, "checks": "original Vietnamese fixture; role, explicit arithmetic and privacy"})
        row.data["source_permission"] = f"{MODE} | Project-original; V2.1 authored exercise ({family})"
        yield row

    references = [
        ("technology", "recycling-room",
         "Phòng thực hành nhận pin tiểu và cáp điện ở hai thùng riêng. Pin được chuyển đi vào thứ Hai đầu tháng. Cáp được cân vào thứ Sáu cuối tháng.",
         "Theo đoạn trên, pin được chuyển vào ngày nào?",
         "Đoạn ghi rõ pin được chuyển đi vào thứ Hai đầu tháng.",
         "Mỗi tháng phòng chuyển bao nhiêu ki-lô-gam pin?"),
        ("science", "measurement-method",
         "Nhóm đặt ba nhiệt kế trong cùng một phòng. Đọc số đo sau 15 phút, ghi tới một chữ số thập phân. Trong bảng, nhiệt kế B cho 24,7 °C.",
         "Nhóm đợi bao lâu trước khi ghi nhiệt độ?",
         "Nhóm đợi 15 phút trước khi đọc số đo.",
         "Nhiệt kế B do hãng nào sản xuất?"),
        ("economics", "cafeteria-voucher",
         "Phiếu ăn phát vào thứ Hai. Mỗi phiếu dùng cho một phần cơm tại quầy A. Phiếu còn hiệu lực tới 16 giờ thứ Sáu cùng tuần.",
         "Nếu dùng phiếu cho một phần cơm thì đến quầy nào?",
         "Đoạn thông tin nêu quầy A.",
         "Quầy có tính thêm phí khi thanh toán bằng phiếu không?"),
        ("humanities", "museum-audio",
         "Tầng một có bản đồ thành phố cũ và ba bản sao thư tay. Quầy hướng dẫn phát tai nghe tại lối vào. Khách trả tai nghe trước khi rời bảo tàng.",
         "Lấy tai nghe ở đâu?",
         "Quầy hướng dẫn phát tai nghe tại lối vào.",
         "Các bức thư tay được viết vào năm nào?"),
        ("language", "reading-club",
         "Câu lạc bộ đọc sách tổ chức cuộc gặp vào chiều thứ Tư. Buổi này dùng tiếng Việt; các thuật ngữ tiếng Anh được ghi trên bảng khi cần.",
         "What is the main language used in this meeting? Answer in English.",
         "The main language is Vietnamese. English terminology may be written on the board if needed.",
         "How long does the meeting last?"),
        ("study_skills", "library-seat",
         "Thư viện cho đặt một chỗ ngồi mỗi lượt. Đặt chỗ được giữ trong 15 phút sau giờ đã chọn. Sau đó chỗ có thể được chuyển cho người đang chờ.",
         "Đặt chỗ được giữ thêm bao lâu kể từ giờ đã chọn?",
         "Chỗ được giữ thêm 15 phút.",
         "Nếu đến muộn, em có bị cấm đặt chỗ vào ngày hôm sau không?"),
        ("earth_science", "rainfall-table",
         "Trạm A ghi lượng mưa 12 mm vào thứ Hai và 5 mm vào thứ Ba. Trạm B không gửi số liệu hai ngày này. Bảng không ghi nhiệt độ.",
         "Thứ Hai trạm A ghi lượng mưa bao nhiêu?",
         "Trạm A ghi 12 mm vào thứ Hai.",
         "Thứ Hai trạm B có mưa ít hơn trạm A không?"),
        ("programming", "api-spec",
         "Đặc tả phiên bản thử nghiệm: GET /tasks trả danh sách việc thuộc tài khoản đã đăng nhập. Khi chưa có việc, phản hồi thành công chứa danh sách rỗng.",
         "Theo đặc tả, tài khoản chưa có việc sẽ nhận dữ liệu gì?",
         "Đặc tả cho biết phản hồi thành công chứa danh sách rỗng.",
         "Kích thước trang mặc định của GET /tasks là bao nhiêu?"),
        ("science", "lab-notice",
         "Buổi thực hành bắt đầu lúc 9 giờ. Nhóm mang kính bảo hộ cá nhân và mượn ống đong ở phòng bên cạnh. Mỗi nhóm nộp một bảng số liệu.",
         "Mỗi nhóm cần nộp bao nhiêu bảng số liệu?",
         "Thông báo yêu cầu mỗi nhóm nộp một bảng số liệu.",
         "Giáo viên sẽ chấm theo thang điểm nào?"),
        ("technology", "battery-manual",
         "Hướng dẫn thiết bị ghi: Đèn xanh sáng liên tục khi quá trình sạc kết thúc, đèn vàng nhấp nháy trong lúc sạc. Nếu cả hai đèn đều tắt, kiểm tra xem dây nguồn đã cắm chưa.",
         "Dựa vào hướng dẫn, đèn vàng nhấp nháy nghĩa là gì?",
         "Đèn vàng nhấp nháy cho biết thiết bị đang sạc.",
         "Một lần sạc đầy làm thiết bị chạy được bao lâu?"),
        ("economics", "household-budget",
         "Bảng chi của nhóm ghi tiền in 60 nghìn đồng và tiền vận chuyển 25 nghìn đồng trong tháng này. Phần chi phí thiết kế không có số liệu.",
         "Khoản vận chuyển là bao nhiêu?",
         "Chi phí vận chuyển được ghi là 25 nghìn đồng.",
         "Có đủ số liệu để tính tổng ba khoản không?"),
        ("humanities", "reading-note",
         "Ghi chú của tổ đọc sách ghi rằng thư được gửi từ Hải Phòng vào tháng Ba; bản lưu không chép tên người gửi. Địa chỉ người nhận nằm ở phần cuối thư.",
         "Thư được gửi từ đâu?",
         "Ghi chú cho biết thư được gửi từ Hải Phòng.",
         "Người gửi thư là ai?"),
    ]
    for subject, family, excerpt, first, answer, followup in references:
        missing = ("The supplied excerpt does not provide the meeting duration." if family == "reading-club"
                   else "Đoạn thông tin được cung cấp không đủ để trả lời câu này.")
        prompt = f"Chỉ sử dụng đoạn tham chiếu sau. Hãy nói rõ nếu thiếu dữ kiện.\n\n{excerpt}\n\n{first}"
        row = create(f"v21-vi-{family}", VI, "vi", subject, f"v21-original-{family}", "source_grounding",
                     [prompt, answer, followup, missing], {"rule": family, "includes_abstention": True,
                                                          "checks": "project-authored excerpt with explicit answer and missing detail"})
        row.data["source_permission"] = f"{MODE} | Project-original; V2.1 authored reference ({family})"
        yield row


def build(args):
    from transformers import AutoTokenizer

    previous, payload, old_rows = load_v2(args.v2)
    inputs = {
        GSM: args.sources / "gsm8k.jsonl",
        DIAL: args.sources / "mathdial.jsonl",
        QUAC: args.sources / "quac.json",
        QASC: args.sources / "qasc.parquet",
        SQUAD: args.sources / "squad.json",
    }
    for source, path in inputs.items():
        if sha(path) != (SOURCES | NEW_SOURCES)[source]["data_sha256"]:
            raise ValueError(f"Source payload checksum mismatch: {source}.")
    shared_license = (args.sources / NEW_SOURCES[QUAC]["license_name"]).read_bytes()
    if hashlib.sha256(shared_license).hexdigest() != NEW_SOURCES[QUAC]["license_sha256"]:
        raise ValueError("CC BY-SA 4.0 license checksum mismatch.")
    here = Path(__file__).resolve().parent
    tokenizer_path = args.tokenizer / "tokenizer.json"
    if sha(tokenizer_path) != previous["tokenizer_sha256"]:
        raise ValueError("Expected the pinned Qwen tokenizer used by V2.")
    tokenizer = AutoTokenizer.from_pretrained(args.tokenizer, local_files_only=True, use_fast=True, trust_remote_code=False)
    independent = [json.loads(raw) for raw in payload["evaluation.jsonl"].splitlines()]
    benchmark_path = here / "benchmark.vi.jsonl"
    if sha(benchmark_path) != previous["benchmark_07a_sha256"]:
        raise ValueError("07A benchmark checksum changed.")
    counters = Counter()
    gsm = gsm_examples(inputs[GSM], counters)
    gsm_by_row = {item.locator["row"]: (key, number) for key, (number, item) in gsm.items()}
    old_ids = {item.data["id"] for item in old_rows}
    taken_problems = set()
    rejected = {}
    retained = []
    fixed_groups = {}
    for item in old_rows:
        ident = item.data["id"]
        group = dataset.normalize(item.data["source_group"])
        split = item.locator["v2_split"]
        if fixed_groups.setdefault(group, split) != split:
            raise ValueError("A V2 source group crosses historical splits.")
        if item.source in {DIAL, GSM}:
            source_row = item.locator["gsm8k_train_row"] if item.source == DIAL else item.locator["row"]
            key, _ = gsm_by_row[source_row]
            taken_problems.add(key)
        reason = OLD_HOLDS.get(ident) or tutor_issue(item)
        if reason:
            rejected[ident] = reason
            counters["v2_quality_exclusions"] += 1
        else:
            retained.append(item)

    dialogued = []
    for item in dial_examples(inputs[DIAL], gsm, counters):
        if item.data["id"] in old_ids or item.problem in taken_problems or tutor_issue(item):
            continue
        dialogued.append(item)
        taken_problems.add(item.problem)
    # A small worked-example quota retains useful problem families without
    # making full-solution math the dominant expansion.
    extra_solved = [item for item in sample_gsm(gsm, taken_problems, cap=65) if not tutor_issue(item)]
    extra_quac = choose_by_diversity(quac_examples(inputs[QUAC], counters), target=275, group_limit=3, prioritize_missing=True)
    squad = list(squad_examples(inputs[SQUAD], counters))
    # Keep answering supported questions more common than abstention. Selecting
    # only the hardest negatives would reward a blanket refusal to answer.
    extra_squad = [
        *choose_by_diversity((item for item in squad if not item.locator["includes_abstention"]), target=235, group_limit=3),
        *choose_by_diversity((item for item in squad if item.locator["includes_abstention"]), target=105, group_limit=2),
    ]
    extra_qasc = choose_by_diversity(qasc_examples(inputs[QASC], counters), target=535, group_limit=1)
    link_shared_facts(extra_qasc)
    authored = list(vi_examples())
    candidates = [*retained, *authored, *dialogued, *extra_quac, *extra_squad, *extra_qasc, *extra_solved]
    heldout = [*independent, *read_jsonl(benchmark_path)]
    accepted, lengths = screen(candidates, heldout, tokenizer, counters)
    records = [dataset.Record(1, i, item.data) for i, item in enumerate(accepted, 1)]
    issues = dataset.dataset_issues(records)
    dropped_lines = {int(re.match(r"Tệp 1, dòng (\d+)", issue)[1]) for issue in issues}
    counters["full_dialogue_duplicate_excluded"] = len(dropped_lines)
    accepted = [item for i, item in enumerate(accepted, 1) if i not in dropped_lines]
    allowed_ids = {item.data["id"] for item in accepted}
    for item in retained:
        if item.data["id"] not in allowed_ids:
            rejected[item.data["id"]] = "global recheck excluded sample for prompt/dialogue overlap or tokenizer"
    splits = assign_splits(accepted, fixed_groups)
    grouped = [dataset.Record(i, line, item.data) for i, split in enumerate(splits.values(), 1)
               for line, item in enumerate(split, 1)]
    issues = dataset.dataset_issues(grouped, cross_splits=True)
    if issues or len(grouped) != len(allowed_ids):
        raise ValueError(f"Final V2.1 cross-split validation failed: {issues[:4]}")
    split_by_id = {item.data["id"]: split for split, rows in splits.items() for item in rows}
    kept = set(split_by_id) & old_ids
    if any(split_by_id[ident] != previous["records"][ident]["split"] for ident in kept):
        raise ValueError("Historical V2 rows moved across splits.")

    output = {f"{name}.jsonl": payload_jsonl(rows) for name, rows in splits.items()}
    output.update({name: value for name, value in payload.items() if name.startswith("LICENSE-")})
    output.update({"evaluation.jsonl": payload["evaluation.jsonl"], NEW_SOURCES[QUAC]["license_name"]: shared_license})
    additions = [
        "",
        "AI Study Assistant Qwen Tutor V2.1 — AUTO_CURATED_PILOT",
        "Retained V2 records keep their original split and upstream attribution.",
        "New QuAC dialogues use contiguous original question prefixes and exact labeled Wikipedia spans.",
        "New SQuAD examples retain the original question and a verified answer span or source abstention label.",
        "These adaptations retain CC BY-SA 4.0. Each article title and attribution URL appears in manifest.json.",
        "QASC examples reduce distractors and use a checked option index and the published supporting facts. Retain CC BY 4.0.",
        "New Vietnamese examples are original AI-assisted project exercises, not independent source labels or human-approved data.",
        "Use of the package is an explicitly opted-in academic pilot. Model training does not imply third-party endorsement.",
    ]
    additions.extend(f"{key} {info['revision']} — {info['attribution']} ({info['license_url']})"
                     for key, info in NEW_SOURCES.items())
    output["ATTRIBUTION.txt"] = payload["ATTRIBUTION.txt"] + ("\n".join(additions) + "\n").encode("utf-8")
    manifest = {
        "schema_version": 2, "data_mode": MODE, "seed": SEED, "split_seed": SEED, "dataset": "qwen-tutor-v2.1",
        "splits": {name: len(rows) for name, rows in splits.items()}, "evaluation_cases": len(independent),
        "sha256": {name: hashlib.sha256(value).hexdigest() for name, value in sorted(output.items())},
        "sources": {**previous["sources"], **NEW_SOURCES, VI: {"license": "Project-original", "method": "AI-assisted authored fixtures"}},
        "v2_package_sha256": V2_SHA, "benchmark_07a_sha256": sha(benchmark_path),
        "curation_sha256": sha(Path(__file__)), "tokenizer_sha256": sha(tokenizer_path),
        "split_policy": ("retain V2 split; group by inherited problem family, original exercise, linked QASC support facts "
                         "and Wikipedia article shared by QuAC/SQuAD; balance new groups by source, language and subject"),
        "counts": {"v2_read": len(old_rows), "v2_retained": len(kept), "v2_excluded": len(rejected),
                   **dict(sorted(counters.items()))},
        "max_sequence_length": 1024,
        "max_tokens": {name: max(lengths[item.data["id"]] for item in rows) for name, rows in splits.items()},
        "distribution": {key: dict(sorted(Counter(getattr(item, key) for item in accepted).items()))
                         for key in ("source", "language", "subject")},
        "skills": dict(sorted(Counter(item.data["task_type"] for item in accepted).items())),
        "v2_excluded_records": rejected,
        "limitations": [
            "This academic pilot has no blanket expert content review or HUMAN_APPROVED status.",
            "Arithmetic and source labels were checked when possible; source premises or prose can still be imperfect.",
            "Lexical screening and group assignment do not prove cross-language semantic disjointness.",
            "Vietnamese examples from licensed independent sources remain limited; authored Vietnamese examples are disclosed.",
            "The inherited 128 independent evaluation cases remain outside all SFT splits.",
        ],
        "records": {item.data["id"]: {**item.locator, "source": item.source, "language": item.language,
                                     "subject": item.subject, "split": split_by_id[item.data["id"]],
                                     "source_group": item.data["source_group"]} for item in accepted},
    }
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
    output["manifest.json"] = manifest_bytes
    with zipfile.ZipFile(args.output, "x") as archive:
        for name, value in sorted(output.items()):
            member = zipfile.ZipInfo(name)
            member.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(member, value)
    print(json.dumps({key: manifest[key] for key in ("splits", "skills", "distribution", "max_tokens", "counts")}, ensure_ascii=False))
    print("MANIFEST SHA256", hashlib.sha256(manifest_bytes).hexdigest())
    print("ZIP SHA256", sha(args.output))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("v2", "sources", "tokenizer", "output"):
        parser.add_argument("--" + key, type=Path, required=True)
    build(parser.parse_args())


if __name__ == "__main__":
    main()
