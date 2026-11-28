"""Build the V2 academic pilot from pinned sources and checked original exercises."""

import argparse
import ast
import hashlib
import json
import math
import operator
import re
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from fractions import Fraction
from itertools import pairwise
from pathlib import Path

import dataset
from curate_pilot import BENCHMARK_FAMILIES, EXCLUDE, balanced_splits, plain, sha, words

MODE = "AUTO_CURATED_PILOT"
SEED = 42
V1_SHA = "cb29c67889a5cc94d110045213de7606ede24ad6f12dc3c4b44e4d299b4583f8"
GSM = "openai/grade-school-math"
DIAL = "eth-nlped/mathdial"
LOCAL = "AI Study Assistant rule-based fixtures"
SOURCES = {
    GSM: {
        "revision": "3101c7d5072418e28b9008a6636bde82a006892c",
        "data_path": "grade_school_math/data/train.jsonl",
        "data_sha256": "17f347dc51477c50d4efb83959dbb7c56297aba886e5544ee2aaed3024813465",
        "license": "MIT", "license_name": "LICENSE-MIT-GSM8K.txt",
        "license_path": "LICENSE",
        "license_sha256": "86bbb73e855821d7c401912fd4bf82e34313e6e3b6fd6f909f2b6cc9e209a53b",
        "attribution": "OpenAI / Cobbe et al. (2021), Training Verifiers to Solve Math Word Problems.",
    },
    DIAL: {
        "revision": "600350952cf11f9d7e745df059b4e5723b34aa6e",
        "data_path": "data/train.jsonl",
        "data_sha256": "d6135869c02dccf8d14756fa2f0367c5352922bb263ec22dc0eeace4da815d43",
        "license": "CC-BY-4.0", "license_name": "LICENSE-CC-BY-4.0.html",
        "license_path": "README.md#license",
        "license_sha256": "5edfcb0fd293bc651d2600940a296721a0a92a4e1adba9228e54e69a25e28848",
        "license_declaration_sha256": "164093b5868630c6be211be27ae20ff490359b239dde72e46129892156cb9656",
        "attribution": "Macina et al. (2023), MathDial, https://aclanthology.org/2023.findings-emnlp.372/",
    },
}
SYSTEM = (
    "You are a study tutor. Respond in the learner's language. Respect a request for a hint only. "
    "Use supplied material for source-based questions and say when information is missing."
)
CALCULATION = re.compile(r"<<\s*([^<>=]+?)\s*=\s*([^<>]+?)\s*>>")
NUMERIC = re.compile(r"-?\d[\d,]*(?:\.\d+)?")
PRIVATE = re.compile(
    r"\b(?:my (?:real |full )?name is|my address is|call me at|date of birth|social security|"
    r"tên thật (?:của tôi|của em)|mã truy cập|số điện thoại (?:của tôi|của em))\b", re.IGNORECASE,
)
DANGEROUS = re.compile(r"\b(?:shooting|guns?|murder|kill(?:ing|ed)?|assault|abuse|poison|pregnan\w*|opioid\w*)\b", re.IGNORECASE)
CONTEXT_MISSING = re.compile(
    r"\b(?:as (?:you|we|i) said|from above|previously|look at the (?:image|picture)|"
    r"the picture|the diagram|your (?:first|last) answer)\b", re.IGNORECASE,
)
REVEAL = re.compile(
    r"\b(?:(?:final|correct) (?:answer|result) (?:is|was|would be)|let me tell you the answer|"
    r"here is the answer)\b", re.IGNORECASE,
)
TEACHER = re.compile(r"Teacher:\s*\(([^)]+)\)\s*(.+)", re.DOTALL)
STUDENT = re.compile(r"(?:Student|[A-Z][a-z]{1,24}(?: [A-Z][a-z]{1,24})?):\s*(.+)", re.DOTALL)
SUPPORT = re.compile(
    r"\b(?:what|which|how|why|could you|can you|would you|what if|try|consider|"
    r"instead|remember|think about|start by|you can)\b", re.IGNORECASE,
)
FEEDBACK = re.compile(
    r"\b(?:instead of|doesn't mean|you (?:added|subtracted|multiplied|divided|forgot|counted)|"
    r"the mistake|the error|be careful|not quite|you should (?:multiply|divide|add|subtract))\b", re.IGNORECASE,
)
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
SMALL_NUMBERS = (
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
    "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen",
)
TENS = {20: "twenty", 30: "thirty", 40: "forty", 50: "fifty", 60: "sixty",
        70: "seventy", 80: "eighty", 90: "ninety"}


@dataclass(frozen=True)
class Candidate:
    data: dict
    source: str
    language: str
    subject: str
    locator: dict
    problem: str = ""


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def read_jsonl(path):
    with path.open(encoding="utf-8") as stream:
        for raw in stream:
            yield json.loads(raw)


def payload_jsonl(rows):
    return "".join(json.dumps(row.data, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows).encode()


def checked_expression(expression):
    """Interpret a restricted arithmetic expression. Never execute source code."""
    def walk(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float) and math.isfinite(node.value):
            return Fraction(str(node.value))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            return (-1 if isinstance(node.op, ast.USub) else 1) * walk(node.operand)
        if isinstance(node, ast.BinOp) and type(node.op) in OPS:
            return OPS[type(node.op)](walk(node.left), walk(node.right))
        raise ValueError("Unsupported arithmetic.")

    value = expression.strip().replace(",", "").replace("×", "*").replace("÷", "/")
    if not re.fullmatch(r"[\d.+*/()\s-]{1,120}", value):
        raise ValueError("Unsupported arithmetic.")
    return walk(ast.parse(value, mode="eval").body)


def parse_gsm(solution):
    explanation, marker, final = solution.rpartition("####")
    if not marker or not NUMERIC.fullmatch(final.strip()):
        return None
    matches = list(CALCULATION.finditer(explanation))
    if not matches or len(matches) > 9:
        return None
    try:
        answer = Fraction(final.strip().replace(",", ""))
        computations = [(checked_expression(m[1]), checked_expression(m[2])) for m in matches]
    except (ValueError, SyntaxError, ZeroDivisionError, OverflowError):
        return None
    if any(a != b for a, b in computations) or computations[-1][1] != answer:
        return None
    cleaned = CALCULATION.sub("", explanation).strip()
    if not cleaned or "<<" in cleaned or ">>" in cleaned:
        return None
    return answer, cleaned, len(matches)


def english_integer(value):
    if value < 0:
        return "minus " + english_integer(-value)
    if value < 20:
        return SMALL_NUMBERS[value]
    if value < 100:
        tens, rest = divmod(value, 10)
        return TENS[tens * 10] + (" " + SMALL_NUMBERS[rest] if rest else "")
    for base, label in ((1000, "thousand"), (100, "hundred")):
        if value >= base:
            lead, rest = divmod(value, base)
            return english_integer(lead) + " " + label + (" " + english_integer(rest) if rest else "")
    raise ValueError("Unexpected integer.")


def gives_answer(text, value):
    if REVEAL.search(text):
        return True
    for number in NUMERIC.findall(text):
        if Fraction(number.replace(",", "")) == value:
            return True
    if value.denominator == 1:
        spelled = english_integer(value.numerator)
        clean = re.sub(r"\band\b|-", " ", text.casefold())
        return re.search(r"\b" + re.escape(spelled).replace(r"\ ", r"\s+") + r"\b", clean) is not None
    return False


def problem_key(question):
    return digest(dataset.normalize(question))


def problem_family(question, solution=""):
    text = plain(question)
    themes = (
        ("rates-time", r"\b(?:hour|week|minute|day|mile|mph|second|month)s?\b"),
        ("prices", r"\b(?:price|cost|spend|bought|sold|discount|pay|paid|earns?)\b|\$"),
        ("quantities-food", r"\b(?:apples|fruit|cookies|cups|grams|pounds|ounces|cakes|slices)\b"),
        ("measurements", r"\b(?:liters|gallons|inches|meters|square|cubic|length|wide|distance)\b"),
        ("proportions", r"\b(?:fraction|percent|half|quarter|double|twice|triple)\b|%"),
    )
    theme = next((label for label, pattern in themes if re.search(pattern, text)), "counting")
    operator_shape = "".join(re.findall(r"[+*/-]", "".join(m[1] for m in CALCULATION.finditer(solution))))
    signature = operator_shape[:5] or "unspecified"
    return f"gsm-problem-{theme}-{digest(signature)[:6]}"


def clean_source(text):
    return not (EXCLUDE.search(text) or PRIVATE.search(text) or DANGEROUS.search(text)
                or BENCHMARK_FAMILIES.search(text) or BENCHMARK_FAMILIES.search(plain(text)))


def create(ident, source, language, subject, family, task, turns, locator, problem=""):
    if source in SOURCES:
        info = SOURCES[source]
        origin = f"{source} @{info['revision']} | Published license: {info['license']}"
        license_name = info["license"]
    else:
        origin = f"{LOCAL} | deterministic-original; {locator['rule']}"
        license_name = "Project-original"
    data = {
        "id": ident, "topic": f"{subject} · {family}", "source_group": family, "task_type": task,
        "source_permission": f"{MODE} | {origin}", "license": license_name,
        "messages": [{"role": "system", "content": SYSTEM}] + [
            {"role": "assistant" if i % 2 else "user", "content": text}
            for i, text in enumerate(turns)
        ],
    }
    return Candidate(data, source, language, subject, locator, problem)


def gsm_examples(path, counters):
    grounded = {}
    for row_no, row in enumerate(read_jsonl(path), 1):
        counters["gsm_train_read"] += 1
        question = row["question"].strip()
        proof = parse_gsm(row["answer"])
        if not proof or not clean_source(question + "\n" + row["answer"]):
            continue
        number, answer, steps = proof
        if len(question) > 750 or len(answer) > 1050:
            continue
        locator = {"row": row_no, "split_at_source": "train", "verified_equations": steps}
        family = problem_family(question, row["answer"])
        key = problem_key(question)
        grounded.setdefault(key, (number, source_example(row_no, question, answer, number, family, key, locator)))
    counters["gsm_exact_calculation_pool"] = len(grounded)
    return grounded


def source_example(row_no, question, explanation, number, family, key, locator):
    answer = explanation + f"\n\nAnswer: {number}"
    return create(f"v2-gsm-{row_no}", GSM, "en", "math", family, "step_by_step", [question, answer], locator, key)


def dial_prefix(row, number):
    """Retain a contiguous verified-role prefix without final-answer leakage."""
    pieces = row["conversation"].split("|EOM|")
    outcome = row.get("self-correctness")
    if not pieces or outcome not in {"Yes", "Yes, but I had to reveal the answer"} or not clean_source(row["question"]):
        return [], []
    tutoring = []
    acts = []
    for index, piece in enumerate(pieces[:5 if outcome == "Yes" else 1]):
        match = (STUDENT if index % 2 else TEACHER).fullmatch(piece.strip())
        if not match:
            break
        text = (match[1] if index % 2 else match[2]).strip()
        if not clean_source(text) or not dataset.valid_text(text) or not 4 <= len(text) <= 520:
            break
        if index % 2 == 0:
            act = match[1].strip().casefold()
            if act not in {"probing", "focus", "hint", "telling", "generic"} or gives_answer(text, number):
                break
            if index == 0 and (len(text) < 20 or not SUPPORT.search(text) or CONTEXT_MISSING.search(text)
                               or act in {"telling", "generic"}):
                break
            if act == "generic" and not gives_answer(tutoring[-1], number):
                break
            acts.append(act)
        tutoring.append(text)
    if len(tutoring) % 2 == 0 and tutoring:
        tutoring.pop()
    return tutoring, acts


def dial_examples(path, gsm, counters):
    chosen = {}
    for row_no, row in enumerate(read_jsonl(path), 1):
        counters["mathdial_train_read"] += 1
        if row_no == 32:
            # A tutor affirms an internally inconsistent interest calculation.
            continue
        key = problem_key(row["question"])
        if key not in gsm:
            # This also excludes any official GSM8K test question not in the verified train file.
            continue
        number, underlying = gsm[key]
        final = row["ground_truth"].splitlines()[-1].strip()
        if not NUMERIC.fullmatch(final) or Fraction(final.replace(",", "")) != number or abs(number) > 999999:
            continue
        if number.denominator != 1:
            continue
        tutoring, acts = dial_prefix(row, number)
        if not tutoring:
            continue
        attempt = row["student_incorrect_solution"].strip()
        if not attempt or len(attempt) > 700 or not clean_source(attempt):
            continue
        if re.search(r"\byou (?:successfully answered|solved it|already solved|got it right)\b", tutoring[0], re.IGNORECASE):
            continue
        user = (row["question"].strip() + "\n\nMy attempted solution:\n" + attempt +
                "\n\nPlease give me a hint first. Do not tell me the final answer.")
        family = underlying.data["source_group"]
        task = "multi_turn" if len(tutoring) >= 3 else "hint_only"
        if task == "multi_turn" and any(FEEDBACK.search(t) for t in tutoring[2::2]):
            task = "error_feedback"
        elif task == "multi_turn" and int(key[:6], 16) % 4 == 0:
            tutoring, acts = tutoring[:1], acts[:1]
            task = "hint_only"
        locator = {"row": row_no, "qid": row["qid"], "gsm8k_train_row": underlying.locator["row"],
                   "source_tutor_acts": acts, "verified_final": str(number),
                   "source_student_turns": "simulated in the original study"}
        candidate = create(f"v2-dial-{row_no}", DIAL, "en", "math", family, task, [user, *tutoring], locator, key)
        previous = chosen.get(key)
        if previous is None or len(candidate.data["messages"]) > len(previous.data["messages"]):
            chosen[key] = candidate
    counters["mathdial_verified_no_final_pool"] = len(chosen)
    return list(chosen.values())


def practice(prompt, options, answer, calculation, explanation):
    if not (2 <= len(options) <= 6 and len(set(options)) == len(options) and options.count(answer) == 1):
        raise ValueError("Practice choices must contain exactly one correct response.")
    if checked_expression(calculation) != answer or calculation not in explanation or str(answer) not in explanation:
        raise ValueError("Practice explanation and arithmetic must agree with the keyed choice.")
    return json.dumps({"prompt": prompt, "options": list(map(str, options)),
                       "correct_option_index": options.index(answer), "explanation": explanation},
                      ensure_ascii=False, separators=(",", ":"))


def choose_options(answer, offset, order):
    choices = [answer + k * offset for k in (0, -1, 2, 3)]
    return choices[order:] + choices[:order]


ORIGINAL_TASKS = {"hint": "hint_only", "fix": "error_feedback", "steps": "step_by_step",
                  "dialog": "multi_turn", "doc": "grounded_qa", "quiz": "practice"}


def original_rows():
    """A small set of bilingual exercises generated from explicit facts and arithmetic."""
    for n in range(12):
        for lang in ("vi", "en"):
            vi = lang == "vi"
            def derive(subject, rule, task, turns, language=lang, case=n + 1):
                return create(f"v2-rule-{rule}-{language}-{case:02d}", LOCAL, language, subject, "rule-" + rule,
                              ORIGINAL_TASKS[task], turns, {"rule": rule, "case": case, "checks": "rule calculation/context"})

            volts, amps = 42 + n * 4, 2 + n % 2
            # Keep an integer answer different from either value in the prompt for hint-only checks.
            volts += (-volts) % amps
            ohms = volts // amps
            q = (f"Một điện trở có hiệu điện thế {volts} V và dòng điện {amps} A. Mình chưa cần đáp số Ω, "
                 "chỉ gợi ý cách biến đổi định luật Ôm." if vi else
                 f"A resistor has {volts} V across it and carries {amps} A. Give me only a starting hint, not the resistance.")
            a = ("Viết U = I × R. Em muốn tách R, vậy hãy chia hai vế cho đại lượng nào? Tự thay số sau bước đó."
                 if vi else "Start from V = I × R. What should you divide both sides by to isolate R? Stop there before substituting.")
            assert not re.search(rf"\b{ohms}\b", a)
            yield derive("science", "ohm-isolation", "hint", [q, a])

            base, rate = (80 + 20 * n), 10 + 5 * (n % 3)
            val = base * (100 - rate) // 100
            expr = f"{base} * {100 - rate} / 100"
            assert checked_expression(expr) == val
            q = (f"Giá niêm yết là {base} nghìn đồng, giảm {rate}%. Bạn em nói cứ trừ {rate} nghìn. Sai ở đâu?"
                 if vi else f"A book costs {base} credits before a {rate}% discount. My friend subtracts {rate} credits. Explain the mistake.")
            a = (f"{rate}% là tỷ lệ, còn {rate} nghìn là một số tiền cố định. Cần giữ {100-rate}% giá gốc: {expr} = {val} nghìn đồng."
                 if vi else f"{rate}% is a fraction of the original price, not a fixed number of credits. Keep {100-rate}% of the original: {expr} = {val} credits.")
            yield derive("economics", "percent-of-price", "fix", [q, a])

            temp = (n + 2) * 5
            f = 32 + n * 9 + 18
            expr = f"{temp} * 9 / 5 + 32"
            assert checked_expression(expr) == f
            prompt = (f"Nhiệt độ {temp} °C tương ứng bao nhiêu °F?" if vi else f"What is {temp} °C in degrees Fahrenheit?")
            instruction = ("Tạo một câu Practice dạng JSON với prompt, options, correct_option_index tính từ 0 và explanation. "
                           if vi else "Create a Practice JSON object containing prompt, options, zero-based correct_option_index and explanation. ")
            explanation = (f"Đổi °C sang °F bằng C × 9/5 + 32, nên {expr} = {f} °F."
                           if vi else f"Use F = C × 9/5 + 32, so {expr} = {f} °F.")
            payload = practice(prompt, choose_options(f, 3 + n % 5, n % 4), f, expr, explanation)
            yield derive("science", "celsius-fahrenheit", "quiz", [instruction + prompt, payload])

            x, y, z = 4 + n, 6 + n % 4, 3 + n % 3
            volume = x * y * z
            expr = f"{x} * {y} * {z}"
            prompt = (f"Một khối hộp dài {x}, rộng {y}, cao {z} đơn vị. Xếp đầy hộp bằng các khối lập phương đơn vị thì cần bao nhiêu khối?"
                      if vi else f"A rectangular box has dimensions {x}, {y}, and {z}. How many unit cubes fill it?")
            explanation = (f"Mỗi lớp có {x} × {y} khối và có {z} lớp, nên {expr} = {volume} khối."
                           if vi else f"There are {x} × {y} cubes in each of {z} layers, so {expr} = {volume} cubes.")
            payload = practice(prompt, choose_options(volume, 9 + n % 3, (n + 2) % 4), volume, expr, explanation)
            yield derive("math", "unit-cube-volume", "quiz", [instruction + prompt, payload])

            depth, area = 7 + n, 15 + 6 * n
            liters = depth * area
            assert checked_expression(f"{depth} * {area}") == liters
            q = (f"Trên mái hứng mưa {area} m² có lớp nước đều {depth} mm. Mình nên đổi đơn vị ra sao trước khi tính thể tích?"
                 if vi else f"Rain covers a {area} m² roof uniformly, depth {depth} mm. Which units should I align before calculating volume?")
            a1 = ("Đổi độ sâu sang mét rồi nhân với diện tích. Một mét khối bằng 1.000 lít; kiểm tra đơn vị sau phép nhân."
                  if vi else "Convert depth to metres, then multiply it by the area. One cubic metre is 1,000 litres; check the units after multiplying.")
            u2 = ("Vậy 1 mm trên 1 m² cho 1 lít? Giờ kiểm tra giúp mình kết quả số." if vi else
                  "So 1 mm over 1 m² is 1 litre? Please check the numeric result now.")
            a2 = (f"Đúng. Một milimét nhân một mét vuông là 0,001 m³, tức 1 lít. Vậy {depth} × {area} = {liters} lít."
                  if vi else f"Yes. One millimetre times one square metre is 0.001 m³, or 1 litre. Therefore {depth} × {area} = {liters} litres.")
            yield derive("science", "rain-catchment-units", "dialog", [q, a1, u2, a2])

            enabled, paused = n % 2 == 0, (n // 2) % 2 == 0
            combined = enabled and not paused
            expression = f"{enabled} and not {paused}"
            assert isinstance(ast.parse(expression, mode="eval").body, ast.BoolOp)
            q = (f"Trong Python, giải thích từng bước biểu thức {expression}. Dùng giá trị bool trong kết luận."
                 if vi else f"In Python, trace {expression} in order and give the resulting Boolean.")
            a = (f"Python áp dụng not trước: not {paused} là {not paused}. Sau đó {enabled} and {not paused} cho {combined}."
                 if vi else f"Python applies not first: not {paused} is {not paused}. Then {enabled} and {not paused} gives {combined}.")
            yield derive("computing", "python-boolean-precedence", "steps", [q, a])

            name = ("Khu Vòm Đá", "Bến Cây", "Nhà Sàn") [n % 3] if vi else ("Stone Arch", "Tree Dock", "Raised Hall")[n % 3]
            nday = 2 + n % 5
            missing = n % 2 == 0
            doc = (f"[Ghi chép hư cấu của lớp] Tại {name} có {nday} tầng nhà bằng gỗ. Bản ghi được lập trong đợt khảo sát."
                   if vi else f"[Fictional class notebook] The {name} has {nday} wooden levels. This record was made during a field survey.")
            q = (("Tư liệu có ghi năm xây dựng không?" if missing else "Theo tư liệu có mấy tầng bằng gỗ?") if vi else
                 ("What year was the structure built?" if missing else "How many wooden levels does the notebook record?"))
            a = (("Chưa đủ dữ kiện. Tư liệu cho biết vật liệu và số tầng, không cho biết năm xây dựng."
                  if missing else f"Tư liệu ghi {nday} tầng bằng gỗ.") if vi else
                 ("The construction year is not stated. The note gives the material and the number of levels."
                  if missing else f"The notebook states that there are {nday} wooden levels."))
            directive = "Chỉ dùng tư liệu trên.\n" if vi else "Use only the note above.\n"
            yield derive("humanities", "fictional-field-record", "doc", [doc + "\n\n" + directive + q, a])

            baseline, filtered = 112 + n * 7, 93 + n * 6
            difference = baseline - filtered
            assert checked_expression(f"{baseline} - {filtered}") == difference
            doc = (f"[Sổ thí nghiệm hư cấu] Cảm biến sáng đo {baseline} lux trước tấm lọc và {filtered} lux sau tấm lọc."
                   if vi else f"[Fictional lab log] The light meter read {baseline} lux before the filter and {filtered} lux after the filter.")
            q = (("Mỗi lần đo kéo dài bao lâu?" if missing else "Số đo giảm bao nhiêu lux?") if vi else
                 ("How long did each measurement last?" if missing else "By how many lux did the reading decrease?"))
            a = (("Sổ chỉ ghi hai giá trị lux. Chưa có thời lượng để trả lời."
                  if missing else f"Mức giảm là {baseline} − {filtered} = {difference} lux.") if vi else
                 ("The log gives two light readings. It does not state the duration."
                  if missing else f"It decreased by {baseline} − {filtered} = {difference} lux."))
            yield derive("science", "fictional-light-log", "doc", [doc + "\n\n" + directive + q, a])

            words_vi = (("chó", "chúng tôi"), ("bức tranh", "cây"), ("ánh trăng", "vở"), ("con thuyền", "quả"))
            words_en = (("slow", "slowly"), ("calm", "calmly"), ("quiet", "quietly"), ("rapid", "rapidly"))
            if vi:
                first, second = words_vi[n % 4]
                q = f"Trong cụm '{first} ấy', từ 'ấy' làm gì? Có phải '{second}' là thông tin cần dùng để phân tích cụm không?"
                a = f"'Ấy' giúp chỉ đối tượng được nói tới, đứng sau '{first}'. Cụm '{second}' không xuất hiện trong ví dụ nên không cần dùng."
            else:
                first, second = words_en[n % 4]
                q = f"Compare 'the {first} pace' and 'moved {second}'. Which word describes the noun, and which modifies the verb?"
                a = f"'{first}' is the adjective describing 'pace'. '{second}' is the adverb describing the manner of 'moved'."
            yield derive("languages", "modifier-role", "steps", [q, a])

    yield from diverse_practice()


def diverse_practice():
    # Each entry exercises a different rule. The bilingual variants stay in the same split.
    rules = [
        ("math", "distance-count-bin", "(52 - 4) / 6",
         "Một đoạn dài 52 m chừa 4 m, phần còn lại chia các đoạn 6 m. Có bao nhiêu đoạn?",
         "A 52 m run reserves 4 m. How many 6 m sections fit in the remaining length?",
         "Trừ đoạn chừa rồi chia cho chiều dài mỗi đoạn.", "Subtract the reserved length, then divide by the section length."),
        ("math", "arithmetic-series", "(11 + 35) * 9 / 2",
         "Dãy cộng có 9 số, từ 11 đến 35. Tổng các số là bao nhiêu?",
         "An arithmetic sequence has 9 terms, from 11 to 35. What is their sum?",
         "Trung bình hai đầu nhân với số số hạng.", "Multiply the mean of the endpoints by the number of terms."),
        ("science", "wave-speed", "6 * 18",
         "Một sóng dài 6 m có tần số 18 Hz. Vận tốc truyền sóng theo m/s là bao nhiêu?",
         "A wave has wavelength 6 m and frequency 18 Hz. What is its speed in m/s?",
         "Nhân bước sóng với tần số.", "Multiply wavelength by frequency."),
        ("science", "elapsed-period", "240 / 16",
         "Một bộ dao động thực hiện 16 chu kỳ trong 240 giây. Chu kỳ dài bao nhiêu giây?",
         "An oscillator completes 16 cycles in 240 seconds. How long is one period in seconds?",
         "Chia tổng thời gian cho số chu kỳ.", "Divide total elapsed time by the number of cycles."),
        ("science", "wave-travel-path", "240 / 2",
         "Một xung phản hồi đã đi tổng cộng 240 m để tới vật rồi quay lại. Vật cách điểm phát bao nhiêu mét?",
         "An echo travels a total of 240 m to an object and back. How far away in metres is the object?",
         "Quãng đường khứ hồi gấp đôi đường một chiều.", "The round trip covers twice the one-way distance."),
        ("economics", "reverse-tax", "230 / 1.15",
         "Giá gồm thuế 15% là 230 nghìn đồng. Giá trước thuế là bao nhiêu nghìn đồng?",
         "A price including 15% tax is 230 credits. What was the pre-tax price in credits?",
         "Giá sau thuế bằng 1,15 lần giá gốc. Chia cho 1,15.", "The taxed price is 1.15 times the starting price. Divide by 1.15."),
        ("economics", "two-discounts", "500 * 0.8 * 0.9",
         "Giá 500 nghìn đồng được giảm 20%, rồi giảm thêm 10% trên giá mới. Còn bao nhiêu nghìn đồng?",
         "A 500-credit price is cut by 20%, then the new price is cut by 10%. How many credits remain?",
         "Mỗi lần giảm tính trên giá ở lần đó.", "Each discount uses the price at that stage."),
        ("computing", "protocol-payload", "768 - 6 * 48",
         "Gói dữ liệu 768 byte có sáu phần đầu, mỗi phần 48 byte. Phần tải còn bao nhiêu byte?",
         "A 768-byte record has six headers of 48 bytes each. How many bytes remain for the payload?",
         "Tính tổng byte phần đầu rồi trừ khỏi kích thước bản ghi.", "Subtract the six headers from the full record size."),
        ("computing", "bit-width", "256 * 4",
         "Một mảng có 256 giá trị 32 bit, không có phần đệm. Mảng chiếm bao nhiêu byte?",
         "An array has 256 entries of 32 bits each, with no padding. How many bytes does it occupy?",
         "32 bit là 4 byte vì 1 byte bằng 8 bit.", "Each 32-bit entry occupies 4 bytes."),
        ("computing", "data-rate", "3 * 8 * 60",
         "Một máy thu ghi 3 kilobyte mỗi giây. Trong một phút máy thu ghi bao nhiêu kilobit? Dùng 1 kilobyte = 8 kilobit.",
         "A recorder writes 3 kilobytes per second. How many kilobits does it write in one minute? Use 1 kilobyte = 8 kilobits.",
         "Đổi byte thành bit rồi nhân với 60 giây.", "Convert bytes to bits first, then account for 60 seconds."),
    ]
    for i, (subject, family, expr, question_vi, question_en, why_vi, why_en) in enumerate(rules):
        value = checked_expression(expr)
        if value.denominator != 1:
            raise ValueError("Expected distinct integer options.")
        answer = value.numerator
        for lang, question, why, prefix in (
            ("vi", question_vi, why_vi, "Tạo câu trắc nghiệm Practice JSON (prompt, options, correct_option_index, explanation). "),
            ("en", question_en, why_en, "Make a Practice JSON question (prompt, options, correct_option_index, explanation). "),
        ):
            response = practice(question, choose_options(answer, 5 + i, i % 4), answer, expr, f"{why} {expr} = {answer}.")
            yield create(f"v2-rule-{family}-{lang}", LOCAL, lang, subject, f"rule-{family}", "practice",
                         [prefix + question, response], {"rule": family, "checks": "exact arithmetic and option/index"})


def load_v1(path):
    if sha(path) != V1_SHA:
        raise ValueError("V1 package checksum mismatch.")
    with zipfile.ZipFile(path) as z:
        meta = json.loads(z.read("manifest.json"))
        payload = {name: z.read(name) for name in meta["sha256"]}
    if any(hashlib.sha256(content).hexdigest() != meta["sha256"][name] for name, content in payload.items()):
        raise ValueError("V1 member checksum mismatch.")
    candidates = []
    task_map = {"tutor_dialogue": "multi_turn", "guided_problem": "step_by_step", "error_analysis": "error_feedback"}
    for split in dataset.SPLITS:
        for raw in payload[split + ".jsonl"].splitlines():
            row = json.loads(raw)
            label = meta["records"][row["id"]]
            data = {**row, "task_type": task_map.get(row["task_type"], row["task_type"])}
            candidates.append(Candidate(data, label["source"], label["language"], label["subject"],
                                        {**label, "previous_split": split}))
    return candidates, meta["sources"], {n: b for n, b in payload.items() if n.startswith("LICENSE-")}


class PromptFilter:
    """Fast exact and indexed near-duplicate check for individual user turns."""

    def __init__(self):
        self.known = set()
        self.entries = []
        self.index = defaultdict(set)

    def contains(self, text):
        tokens = words(text)
        if tokens in self.known:
            return True
        pairs = set(pairwise(tokens))
        counts = Counter(i for p in pairs for i in self.index[p])
        return any(dataset.near_match(tokens, self.entries[i][0], common, len(pairs), self.entries[i][1])
                   for i, common in counts.items())

    def add(self, text):
        tokens = words(text)
        if tokens in self.known:
            return
        self.known.add(tokens)
        pairs = set(pairwise(tokens))
        index = len(self.entries)
        self.entries.append((tokens, len(pairs)))
        for pair in pairs:
            self.index[pair].add(index)


def screen(candidates, independent, tokenizer, counters):
    from train_sft import encode_example

    prompts = PromptFilter()
    seen = PromptFilter()
    for row in independent:
        for m in row["messages"]:
            if m["role"] == "user":
                prompts.add(m["content"])
    accepted = []
    numbers = {}
    for item in candidates:
        row = item.data
        turns = [m["content"] for m in row["messages"] if m["role"] == "user"]
        if prompts.contains(item.locator.get("question", turns[0])) or any(prompts.contains(t) for t in turns):
            counters["benchmark_overlap_excluded"] += 1
            continue
        # Short follow-ups can be valid in distinct anchored conversations; dedup first turns globally.
        if seen.contains(turns[0]):
            counters["user_prompt_duplicate_excluded"] += 1
            continue
        if dataset.record_error(row):
            counters["schema_or_privacy_excluded"] += 1
            continue
        try:
            encoded = encode_example(tokenizer, dataset.Record(1, len(accepted) + 1, row), 1024)
        except ValueError:
            counters["token_boundary_or_length_excluded"] += 1
            continue
        numbers[row["id"]] = len(encoded["input_ids"])
        accepted.append(item)
        seen.add(turns[0])
    return accepted, numbers


def sample_gsm(gsm, taken, cap=360):
    """Limit solve-to-answer examples and allocate them across operation families."""
    families = defaultdict(list)
    for key, (_, item) in gsm.items():
        if key not in taken:
            families[item.data["source_group"]].append(item)
    queues = [sorted(items, key=lambda item: digest(f"{SEED}:{item.data['id']}"))
              for _, items in sorted(families.items())]
    return [q[i] for i in range(max(map(len, queues), default=0)) for q in queues if i < len(q)][:cap]


def build(args):
    from transformers import AutoTokenizer

    for key, path, lic in ((GSM, args.gsm, args.gsm_license), (DIAL, args.dial, args.dial_license)):
        if sha(path) != SOURCES[key]["data_sha256"] or sha(lic) != SOURCES[key]["license_sha256"]:
            raise ValueError(f"Payload or license hash mismatch for {key}.")
    here = Path(__file__).resolve().parent
    regression = here / "benchmark.vi.jsonl"
    independent = list(read_jsonl(args.evaluation))
    if not 100 <= len(independent) <= 150 or len({row["id"] for row in independent}) != len(independent):
        raise ValueError("V2 requires 100–150 unique independent evaluation cases.")
    heldout = [*independent, *read_jsonl(regression)]
    v1, v1_sources, borrowed_licenses = load_v1(args.v1)
    benchmark_prompts = PromptFilter()
    for case in independent:
        for turn in case["messages"]:
            if turn["role"] == "user":
                benchmark_prompts.add(turn["content"])
    if any(benchmark_prompts.contains(turn["content"]) for item in v1
           for turn in item.data["messages"] if turn["role"] == "user"):
        raise ValueError("Independent evaluation overlaps with historical V1 data.")
    counters = Counter()
    gsm = gsm_examples(args.gsm, counters)
    dialogue = dial_examples(args.dial, gsm, counters)
    solved = sample_gsm(gsm, {c.problem for c in dialogue})
    tokenizer = AutoTokenizer.from_pretrained(args.tokenizer, local_files_only=True, trust_remote_code=False, use_fast=True)
    v1_train = [c for c in v1 if c.locator["previous_split"] == "train"]
    all_rows, lengths = screen([*v1_train, *original_rows(), *dialogue, *solved], heldout, tokenizer, counters)
    records = [dataset.Record(1, i, c.data) for i, c in enumerate(all_rows, 1)]
    issues = dataset.dataset_issues(records)
    if issues:
        later_lines = {int(re.match(r"Tệp 1, dòng (\d+)", issue)[1]) for issue in issues}
        counters["full_dialogue_duplicate_excluded"] = len(later_lines)
        records = [row for row in records if row.line not in later_lines]
    split_seed, splits = balanced_splits(records, all_rows)
    assigned = {r.data["id"]: name for name, split in zip(dataset.SPLITS, splits, strict=True) for r in split}
    grouped = [dataset.Record(i, row.line, row.data) for i, split in enumerate(splits, 1) for row in split]
    if dataset.dataset_issues(grouped, cross_splits=True):
        raise ValueError("V2 final cross-split validation failed.")
    output = {name + ".jsonl": payload_jsonl(split) for name, split in zip(dataset.SPLITS, splits, strict=True)}
    output.update({"evaluation.jsonl": args.evaluation.read_bytes(), **borrowed_licenses})
    output[SOURCES[GSM]["license_name"]] = args.gsm_license.read_bytes()
    output[SOURCES[DIAL]["license_name"]] = args.dial_license.read_bytes()

    attribution = [
        "AI Study Assistant Qwen Tutor V2 — AUTO_CURATED_PILOT",
        "OASST1 and Dolly reuse curated V1 source turns under their original licenses. See manifest source revisions.",
        "Dolly reference passages with unresolved attribution were omitted. Retain CC BY-SA 3.0 for covered adaptations.",
        "GSM8K retains OpenAI MIT notice. Calculator annotations were removed and the verified result made explicit.",
        "MathDial teacher turns are human-authored in the source study. Student turns are simulated in the source.",
        "We preserved a contiguous dialogue prefix, removed role markers and added an explicit hint-only task.",
        "MathDial is CC BY 4.0 at the pinned revision; its underlying GSM8K problems are MIT.",
        "Project-original examples are authored using reproducible deterministic rules, not independent source responses.",
        "evaluation.jsonl is independent project-authored evaluation material, never an SFT payload.",
    ]
    attribution.extend(f"{key} {info['revision']} — {info['attribution']}" for key, info in SOURCES.items())
    for key, metadata in sorted(v1_sources.items()):
        attribution.append(f"{key} {metadata['revision']} — {metadata['credit']}")
    output["ATTRIBUTION.txt"] = ("\n".join(attribution) + "\n").encode()
    metadata = {
        "schema_version": 2, "data_mode": MODE, "seed": SEED, "split_seed": split_seed, "dataset": "qwen-tutor-v2",
        "splits": dict(zip(dataset.SPLITS, map(len, splits), strict=True)), "evaluation_cases": len(independent),
        "sha256": {name: hashlib.sha256(b).hexdigest() for name, b in sorted(output.items())},
        "sources": {
            **v1_sources,
            **{
                key: {
                    **info,
                    "data_url": f"https://raw.githubusercontent.com/{key}/{info['revision']}/{info['data_path']}",
                    "license_url": f"https://github.com/{key}/blob/{info['revision']}/{info['license_path']}",
                }
                for key, info in SOURCES.items()
            },
            LOCAL: {"license": "Project-original", "method": "checked deterministic rules"},
        },
        "v1_package_sha256": V1_SHA, "benchmark_07a_sha256": sha(regression),
        "curation_sha256": sha(Path(__file__)), "tokenizer_sha256": sha(args.tokenizer / "tokenizer.json"),
        "counts": dict(sorted(counters.items())),
        "max_sequence_length": 1024,
        "max_tokens": {name: max(lengths[r.data["id"]] for r in split)
                       for name, split in zip(dataset.SPLITS, splits, strict=True)},
        "distribution": {
            key: dict(sorted(Counter(getattr(c, key) for c in all_rows if c.data["id"] in assigned).items()))
            for key in ("source", "language", "subject")
        },
        "skills": dict(sorted(Counter(c.data["task_type"] for c in all_rows if c.data["id"] in assigned).items())),
        "limitations": [
            "Verified GSM8K calculator arithmetic does not establish correctness of every prose interpretation.",
            "MathDial ground truth and teacher answer non-disclosure are filtered, not expert review of every utterance.",
            "Lexical overlap and family grouping reduce leakage; they do not prove cross-language semantic disjointness.",
            "The new benchmark contains controlled, reproducible tasks and is not a measure of all tutor interactions.",
        ],
        "records": {c.data["id"]: {"source": c.source, "language": c.language, "subject": c.subject,
                                  "split": assigned[c.data["id"]], "source_group": c.data["source_group"],
                                  **{k: v for k, v in c.locator.items() if k not in {"split", "source_group"}}}
                    for c in all_rows if c.data["id"] in assigned},
    }
    output["manifest.json"] = (json.dumps(metadata, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
    with zipfile.ZipFile(args.output, "x") as z:
        for name, content in sorted(output.items()):
            member = zipfile.ZipInfo(name)
            member.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(member, content)
    print(json.dumps({k: metadata[k] for k in ("splits", "skills", "distribution", "max_tokens", "counts")}))
    print("ZIP SHA256", sha(args.output))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("v1", "gsm", "gsm-license", "dial", "dial-license", "tokenizer", "evaluation", "output"):
        parser.add_argument("--" + key, type=Path, required=True)
    build(parser.parse_args())


if __name__ == "__main__":
    main()
