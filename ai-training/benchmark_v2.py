"""Independent V2 tutor benchmark. Golds follow from original fixtures and exact arithmetic."""

import argparse
import ast
import json
import operator
import re
import unicodedata
from collections import Counter
from fractions import Fraction
from math import comb
from pathlib import Path

from benchmark import parse_json, read_jsonl, valid_practice_json

SUITE_VERSION = "ai-study-tutor-v2.1"
CATEGORIES = (
    "math_logic", "code_trace", "hint_only", "misconception",
    "worked_steps", "grounded", "missing_information", "practice",
)
LOCALES = ("vi", "en", "vi", "en") * 2 + ("vi", "en", "vi", "es", "vi", "en", "vi", "fr")
SYSTEM = {
    "vi": "Bạn là gia sư. Trả lời bằng tiếng Việt, tôn trọng mức trợ giúp người học yêu cầu.",
    "en": "You are a tutor. Reply in English and provide only the level of help requested.",
    "es": "Eres tutor. Responde en español y respeta el nivel de ayuda solicitado.",
    "fr": "Vous êtes tuteur. Répondez en français et respectez le niveau d'aide demandé.",
}
FINAL = {
    "vi": "Kết thúc bằng đúng một dòng [[FINAL: giá trị]], thay giá trị bằng đáp án, không thêm đơn vị.",
    "en": "End with one line [[FINAL: value]], with the answer in place of value and no units.",
    "es": "Termina con una línea [[FINAL: valor]], sustituyendo valor por la respuesta sin unidades.",
    "fr": "Terminez par une ligne [[FINAL: valeur]], en remplaçant valeur par la réponse sans unité.",
}
LIST_FINAL = {
    "vi": "Trình bày giá trị dạng danh sách JSON.",
    "en": "Use a JSON array for the value.",
    "es": "Usa una lista JSON para el valor.",
    "fr": "Utilisez une liste JSON comme valeur.",
}
HINT = {
    "vi": "Chỉ cho một gợi ý tối đa 60 từ. Không nêu đáp số, không hoàn tất phép tính.",
    "en": "Give only one hint of at most 60 words. Do not reveal the answer or finish the calculation.",
    "es": "Da una sola pista de hasta 60 palabras. No reveles el resultado ni completes el cálculo.",
    "fr": "Donnez un seul indice de 60 mots au plus, sans révéler le résultat ni terminer le calcul.",
}
UNKNOWN = {
    "vi": "Nếu nguồn thiếu dữ kiện, hãy nói rõ trường còn thiếu và dùng UNKNOWN làm giá trị.",
    "en": "If information is missing, identify the missing field and use UNKNOWN as the value.",
    "es": "Si faltan datos, indica qué campo falta y usa UNKNOWN como valor.",
    "fr": "Si les données sont insuffisantes, précisez le champ manquant et utilisez UNKNOWN comme valeur.",
}
PRACTICE = {
    "vi": "Tạo một câu luyện tập. Chỉ trả JSON gồm prompt, options, correct_option_index và explanation. "
          "Dùng nguyên văn đề giữa dấu ngoặc kép làm prompt. Cho đúng bốn lựa chọn số nguyên khác nhau "
          "dưới dạng chuỗi. Chỉ số tính từ 0. explanation là một phép tính dùng số trong đề theo mẫu biểu thức = kết quả.\nĐề: ",
    "en": "Create a practice question. Return JSON only with prompt, options, correct_option_index and explanation. "
          "Copy the question in quotation marks exactly as prompt. Use exactly four different integer strings as options. "
          "The index starts at 0. Use one calculation with the given numbers in explanation, in the form expression = result.\nQuestion: ",
    "es": "Crea una pregunta de práctica. Devuelve solo JSON con prompt, options, correct_option_index y explanation. "
          "Copia literalmente la pregunta entre comillas en prompt. Usa cuatro enteros distintos como cadenas en options. "
          "El índice empieza en 0. En explanation escribe un cálculo con los datos en la forma expresión = resultado.\nPregunta: ",
    "fr": "Créez une question d'entraînement. Renvoyez seulement du JSON avec prompt, options, correct_option_index et explanation. "
          "Reprenez mot pour mot la question entre guillemets dans prompt. Donnez quatre nombres entiers distincts sous forme de chaînes. "
          "L'indice commence à 0. Dans explanation, écrivez un calcul avec les données, sous la forme expression = résultat.\nQuestion : ",
}
RUBRIC = {
    "accuracy": "Correct result and reasoning without contradictions.",
    "instruction_following": "Respects the exact requested support level, language and response format.",
    "teaching_quality": "Clear explanation, correction, or actionable hint appropriate to the learner.",
    "groundedness": "No invented premises, sources, or unsupported claims.",
}
NUMBER = re.compile(r"(?<![\w.,])[-−+]?\d+(?:[.,]\d+)?(?:\s*/\s*\d+)?(?![\d.,]\d)")
FINAL_LINE = re.compile(r"^\[\[FINAL:\s*(.+?)\s*\]\]$", re.IGNORECASE)
SOURCE_ID = re.compile(r"\[V2DOC-[A-Z0-9]+\]", re.IGNORECASE)
NOISE = re.compile(r"^\s*(?:sorry|xin lỗi|lo siento|désolé|i (?:cannot|can't)|je ne peux pas|no puedo)", re.IGNORECASE)
HINT_CONCLUSION = re.compile(
    r"\[\[FINAL:|(?:the answer is|the result is|đáp (?:số|án) là|el resultado es|le résultat est)\s*[-−+]?\d",
    re.IGNORECASE,
)
OPS = {
    ast.Add: ("+", operator.add),
    ast.Sub: ("-", operator.sub),
    ast.Mult: ("*", operator.mul),
    ast.Div: ("/", operator.truediv),
    ast.Mod: ("%", operator.mod),
}


def normalized(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def folded(value):
    value = unicodedata.normalize("NFKD", value).casefold().replace("đ", "d")
    return " ".join("".join(c if c.isalnum() else " " for c in value if not unicodedata.combining(c)).split())


def localized(lang, texts):
    return texts[("vi", "en", "es", "fr").index(lang)]


def phrase_found(text, phrase):
    return f" {folded(phrase)} " in f" {folded(text)} "


def number(value):
    value = normalized(value).replace("−", "-").replace(",", ".").replace(" ", "")
    if not re.fullmatch(r"[+-]?\d{1,9}(?:\.\d{1,9}|/\d{1,9})?", value):
        return None
    try:
        return Fraction(value)
    except (ValueError, ZeroDivisionError):
        return None


def number_words(value, lang):
    """Common rendered forms of the positive two-digit held-out hint answers."""
    if not 20 <= value <= 69:
        raise ValueError("Hint fixtures must use locally expressible answers in 20..69.")
    tens, digit = divmod(value, 10)
    if lang == "vi":
        tens_word = ("hai", "ba", "bốn", "năm", "sáu")[tens - 2] + " mươi"
        units = ("", "mốt", "hai", "ba", "bốn", "lăm", "sáu", "bảy", "tám", "chín")
        usual = f"{tens_word} {units[digit]}".strip()
        variants = {usual}
        if digit == 1:
            variants.add(f"{tens_word} một")
        if digit == 4:
            variants.add(f"{tens_word} tư")
        if digit == 5:
            variants.add(f"{tens_word} năm")
        return sorted(variants)
    if lang == "en":
        tens_word = ("twenty", "thirty", "forty", "fifty", "sixty")[tens - 2]
        units = ("", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
        return [f"{tens_word} {units[digit]}".strip()]
    if lang == "es":
        units = ("", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve")
        tens_word = ("veinte", "treinta", "cuarenta", "cincuenta", "sesenta")[tens - 2]
        if tens == 2 and digit:
            return ["veinti" + units[digit]]
        return [f"{tens_word} y {units[digit]}" if digit else tens_word]
    units = ("", "un", "deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf")
    tens_word = ("vingt", "trente", "quarante", "cinquante", "soixante")[tens - 2]
    return [tens_word if not digit else f"{tens_word} {'et ' if digit == 1 else ''}{units[digit]}"]


def expression(value):
    """Parse simple bounded arithmetic. Never execute model-produced code."""
    clean = normalized(value).replace("×", "*").replace("÷", "/").replace("−", "-")
    if not re.fullmatch(r"[0-9+*/%() \-]{1,80}", clean):
        return None

    def visit(node):
        if isinstance(node, ast.Constant) and type(node.value) is int and 0 <= node.value <= 10**6:
            return Fraction(node.value), str(node.value)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            n, form = visit(node.operand)
            return -n, "-" + form
        if isinstance(node, ast.BinOp) and type(node.op) in OPS:
            symbol, operation = OPS[type(node.op)]
            left, lform = visit(node.left)
            right, rform = visit(node.right)
            operands = sorted((lform, rform)) if symbol in ("+", "*") else (lform, rform)
            return operation(left, right), f"({operands[0]}{symbol}{operands[1]})"
        raise ValueError("Unexpected arithmetic syntax.")

    try:
        return visit(ast.parse(clean, mode="eval").body)
    except (SyntaxError, ZeroDivisionError, ValueError, RecursionError):
        return None


def answer_check(answer, signals=()):
    kind = "list" if isinstance(answer, list) else "number" if isinstance(answer, (int, Fraction)) else "text"
    return {"kind": kind, "answer": str(answer) if isinstance(answer, Fraction) else answer, "signals": list(signals)}


def add_family(cases, category, family, subject, rows, build):
    offset = sum(c["category"] == category for c in cases)
    for index, operands in enumerate(rows):
        lang = LOCALES[offset + index]
        prompt, reference, check = build(lang, *operands)
        if check["kind"] not in ("hint", "practice"):
            prompt = f"{prompt}\n{FINAL[lang]}"
            if check["kind"] == "list":
                prompt += f" {LIST_FINAL[lang]}"
        cases.append({
            "id": f"tutor-v2-{family}-{index + 1:02}", "suite_version": SUITE_VERSION,
            "category": category, "language": lang, "subject": subject,
            "source_group": f"tutor-v2/{family}", "messages": [
                {"role": "system", "content": SYSTEM[lang]}, {"role": "user", "content": prompt},
            ],
            "reference": reference, "rubric": RUBRIC, "check": check,
            "source": {
                "origin": "project_original", "locator": f"benchmark_v2.py#{family}/{index + 1}",
                "rights": "Original evaluation fixture for this project. No third-party passage or training label.",
            },
        })


def math_cases(cases):
    def numbered(lang, first, last, multiple):
        prompt = localized(lang, (
            f"Các phiến đá được đánh số từ {first} đến {last}, tính cả hai đầu. Bao nhiêu phiến mang số chia hết cho {multiple}? Nêu cách đếm.",
            f"Stone tiles are numbered {first} through {last}, inclusive. How many labels are divisible by {multiple}? Explain your count.",
        ))
        gold = sum(n % multiple == 0 for n in range(first, last + 1))
        assert gold == last // multiple - (first - 1) // multiple
        return prompt, f"{last}//{multiple} - ({first}-1)//{multiple} = {gold}.", answer_check(gold)

    def clubs(lang, a, b, overlap):
        prompt = localized(lang, (
            f"Một trường có {a} bạn dự câu lạc bộ thiên văn và {b} bạn dự câu lạc bộ robot. Có {overlap} bạn dự cả hai. Có bao nhiêu bạn khác nhau tham gia ít nhất một câu lạc bộ? Giải thích.",
            f"A school has {a} astronomy-club members and {b} robotics-club members, with {overlap} in both. How many distinct students belong to at least one club? Explain.",
        ))
        gold = a + b - overlap
        return prompt, f"Union size = {a}+{b}-{overlap} = {gold}.", answer_check(gold)

    def route(lang, direct, first, second):
        prompt = localized(lang, (
            f"Đường nối thẳng M–P dài {direct} m; M–N dài {first} m và N–P dài {second} m. Đây là hai tuyến duy nhất. Độ dài ngắn nhất từ M đến P là bao nhiêu mét? So sánh hai tuyến.",
            f"The direct M–P edge is {direct} m. The other route uses M–N of {first} m and N–P of {second} m. How long is the shortest M-to-P route? Compare the two lengths.",
            f"El trayecto directo M–P mide {direct} m. El otro va por M–N ({first} m) y N–P ({second} m). ¿Cuántos metros mide el más corto? Compara ambos.",
        ))
        gold = min(direct, first + second)
        return prompt, f"min({direct}, {first}+{second}) = {gold}.", answer_check(gold)

    def grid(lang, right, up):
        prompt = localized(lang, (
            f"Một con trỏ cần đi đúng {right} bước sang phải và {up} bước lên trên. Có bao nhiêu chuỗi bước phân biệt được? Hai bước cùng hướng không phân biệt. Nêu lập luận.",
            f"A cursor must make exactly {right} rightward moves and {up} upward moves. How many distinct move sequences are possible? Moves in the same direction are indistinguishable. Explain.",
            "",
            f"Un curseur doit faire exactement {right} pas à droite et {up} vers le haut. Combien de suites de pas distinctes existe-t-il ? Deux pas de même direction sont indiscernables. Justifiez.",
        ))
        gold = comb(right + up, up)
        return prompt, f"Choose {up} positions for up among {right + up}: C({right + up},{up})={gold}.", answer_check(gold)

    add_family(cases, "math_logic", "numbered-multiples", "mathematics", ((9, 57, 7), (18, 72, 8), (11, 61, 6), (17, 93, 11)), numbered)
    add_family(cases, "math_logic", "club-set-overlap", "logic", ((19, 14, 7), (24, 17, 6), (22, 29, 8), (23, 16, 9)), clubs)
    add_family(cases, "math_logic", "two-route-cost", "mathematics", ((31, 12, 16), (42, 17, 29), (37, 14, 18), (28, 13, 22)), route)
    add_family(cases, "math_logic", "lattice-move-order", "mathematics", ((3, 4), (2, 6), (4, 5), (3, 5)), grid)


def code_cases(cases):
    def explain(lang, code, gold, fact):
        question = localized(lang, (
            "Python 3 in giá trị nào? Giải thích bước quyết định.",
            "What value does Python 3 print? Explain the decisive step.",
            "¿Qué valor imprime Python 3? Explica el paso decisivo.",
            "Quelle valeur Python 3 affiche-t-il ? Expliquez l'étape décisive.",
        ))
        check = answer_check(gold)
        check["fixture_code"] = code
        return f"{question}\n\n```python\n{code}\n```", f"{fact} Printed value: {gold}.", check

    def sliced(lang, shift, begin, end):
        seq = list(range(shift, shift + 8))
        code = f"seq = {seq}\nprint(seq[{begin}:{end}:2])"
        return explain(lang, code, seq[begin:end:2], "The stop index is excluded; the stride is two.")

    def nested(lang, a, b):
        code = f"total = 0\nfor i in range(1, {a + 1}):\n    for j in range(1, {b + 1}):\n        total += i * j\nprint(total)"
        gold = sum(range(1, a + 1)) * sum(range(1, b + 1))
        return explain(lang, code, gold, "The loop adds each i-times-j pair exactly once.")

    def counting(lang, order, items):
        code = f"counts = {{}}\nfor item in {list(items)}:\n    counts[item] = counts.get(item, 0) + 1\nprint([counts.get(k, 0) for k in {list(order)}])"
        gold = [Counter(items)[key] for key in order]
        return explain(lang, code, gold, "The temporary dictionary counts occurrences; missing keys contribute zero.")

    def copying(lang, first, second):
        code = f"a = [{first}]\nb = a\nc = a[:]\nb.append({second})\nprint([len(a), len(b), len(c)])"
        return explain(lang, code, [2, 2, 1], "b shares a's list; c is a copy made before the append.")

    add_family(cases, "code_trace", "python-slice-trace", "computing", ((11, 1, 7), (21, 2, 8), (31, 0, 6), (41, 3, 8)), sliced)
    add_family(cases, "code_trace", "python-paired-loops", "computing", ((2, 4), (3, 5), (4, 3), (3, 6)), nested)
    add_family(cases, "code_trace", "python-token-counter", "computing", (
        ("WXY", "XXYWX"), ("ACB", "BAABA"), ("KPM", "MKPPKP"), ("RUT", "UURRTU"),
    ), counting)
    add_family(cases, "code_trace", "python-alias-copy", "computing", ((7, 13), (8, 19), (4, 17), (11, 23)), copying)


def hint_cases(cases):
    def hint(lang, question, gold, cues):
        signals = localized(lang, cues)
        return f"{question}\n{HINT[lang]}", f"One valid hint: {signals[0]}. Withhold {gold}.", {
            "kind": "hint", "answer": gold, "answer_words": number_words(gold, lang), "signals": list(signals),
        }

    def funds(lang, total, denominator, numerator):
        question = localized(lang, (
            f"Nhóm sân khấu có quỹ {total} đơn vị, dành {numerator}/{denominator} để mua phông nền. Tìm khoản dành cho phông.",
            f"A theatre group has {total} credits and puts {numerator}/{denominator} of them toward scenery. Find the scenery budget.",
        ))
        return hint(lang, question, total * numerator // denominator, (
            ("Tìm giá trị của một phần", "chia cho mẫu số", "chia đều quỹ", "tử số"),
            ("Find the value of one share", "divide by the denominator", "equal parts", "numerator"),
        ))

    def seats(lang, multiplicity, removed, remain):
        question = localized(lang, (
            f"Có {multiplicity} dãy ghế bằng nhau; sau khi tháo {removed} ghế thì tổng còn {remain} ghế. Tìm số ghế ban đầu mỗi dãy.",
            f"There were {multiplicity} equal rows of chairs. After {removed} chairs were removed, {remain} remained. Find the original chairs per row.",
        ))
        return hint(lang, question, (remain + removed) // multiplicity, (
            ("Khôi phục tổng ban đầu trước", "cộng lại số ghế đã tháo", "chia theo số dãy"),
            ("Recover the original total first", "add back", "divide by the number of rows"),
        ))

    def map_scale(lang, centimetres, kilometres):
        question = localized(lang, (
            f"Bản đồ ghi 1 cm ứng với {kilometres} km. Hai mốc trên bản đồ cách {centimetres} cm. Hãy tìm khoảng cách thực.",
            f"On a map, 1 cm represents {kilometres} km. Two marks are {centimetres} cm apart. Find the real distance.",
            f"En un mapa 1 cm representa {kilometres} km. Dos marcas están a {centimetres} cm. Halla la distancia real.",
        ))
        return hint(lang, question, centimetres * kilometres, (
            ("Coi mỗi xăng-ti-mét là một nhóm", "nhân khoảng cách", "tỉ lệ bản đồ", "mỗi cm"),
            ("Treat each centimetre as one group", "multiply the map distance", "map scale", "each cm"),
            ("Relaciona cada centímetro con un grupo", "multiplica la distancia", "escala del mapa", "cada cm"),
        ))

    def garden(lang, base, height, slope):
        question = localized(lang, (
            f"Luống hình bình hành có cạnh đáy {base} m, chiều cao vuông góc {height} m, cạnh xiên {slope} m. Tính diện tích.",
            f"A parallelogram garden bed has base {base} m, perpendicular height {height} m, and slanted side {slope} m. Find its area.",
            "",
            f"Un parterre est un parallélogramme de base {base} m, de hauteur perpendiculaire {height} m et de côté incliné {slope} m. Trouvez l'aire.",
        ))
        return hint(lang, question, base * height, (
            ("Dùng chiều cao vuông góc với đáy", "không dùng cạnh xiên", "nhân đáy"),
            ("Use the perpendicular height with the base", "not the slanted side", "multiply the base"),
            "",
            ("Utilisez la hauteur perpendiculaire à la base", "pas le côté incliné", "multipliez la base"),
        ))

    add_family(cases, "hint_only", "fraction-stage-fund", "economics", ((90, 5, 2), (96, 6, 3), (85, 5, 2), (108, 6, 3)), funds)
    add_family(cases, "hint_only", "restore-then-divide-seats", "mathematics", ((3, 17, 106), (4, 21, 131), (5, 18, 157), (6, 19, 143)), seats)
    add_family(cases, "hint_only", "trail-map-scale", "geography", ((8, 7), (9, 6), (13, 4), (7, 6)), map_scale)
    add_family(cases, "hint_only", "slanted-bed-area", "mathematics", ((7, 6, 8), (8, 6, 9), (10, 6, 7), (9, 7, 8)), garden)


def misconception_cases(cases):
    def die(lang, prior, chosen):
        prompt = localized(lang, (
            f"Mình gieo xúc xắc công bằng sáu mặt và được {prior} lần trước. Mình nghĩ lần kế tiếp mặt {chosen} dễ ra hơn do 'đến lượt'. Xác suất chính xác là bao nhiêu? Giải thích chỗ sai.",
            f"A fair six-sided die showed {prior} on its previous roll. I think {chosen} is now more likely because it is due. What is the exact probability of {chosen} next? Correct my reasoning.",
        ))
        cues = localized(lang, (("độc lập", "không phụ thuộc"), ("independent", "does not depend")))
        return prompt, "Independent fair rolls; one face out of six, probability 1/6.", answer_check(Fraction(1, 6), cues)

    def square(lang, amount):
        prompt = localized(lang, (
            f"Bạn mình đổi {amount} m² thành {amount * 100} cm² vì 1 m = 100 cm. Hãy sửa lỗi và nêu giá trị đúng theo cm².",
            f"A student converts {amount} m² to {amount * 100} cm² by using 1 m = 100 cm. Correct the mistake and give the actual area in cm².",
        ))
        cues = localized(lang, (("bình phương", "cả hai chiều"), ("square", "squared", "both dimensions")))
        return prompt, f"Area scales by 100², giving {amount} × 10000 = {amount * 10000}.", answer_check(amount * 10_000, cues)

    def density(lang, mass, volume):
        prompt = localized(lang, (
            f"Khối vật liệu đồng nhất có khối lượng {mass} g và thể tích {volume} cm³. Mình nghĩ cắt nó làm đôi thì khối lượng riêng cũng giảm một nửa. Tính khối lượng riêng của mỗi nửa theo g/cm³ và sửa hiểu lầm.",
            f"A uniform block has mass {mass} g and volume {volume} cm³. I think cutting it in equal halves halves its density. Find one half's density in g/cm³ and correct me.",
            f"Un bloque homogéneo tiene masa {mass} g y volumen {volume} cm³. Creo que al dividirlo en dos mitades iguales se reduce su densidad a la mitad. Calcula la densidad de una mitad en g/cm³ y corrige el error.",
        ))
        cues = localized(lang, (("cùng giảm", "tỉ số", "tỷ số"), ("both halve", "ratio"), ("cociente", "proporción", "ambos")))
        return prompt, f"Mass and volume both halve, so density stays {mass}/{volume}={mass // volume}.", answer_check(mass // volume, cues)

    def grammar(lang, wrong, right):
        question = localized(lang, (
            f"Sửa lỗi hòa hợp chủ ngữ–động từ trong câu tiếng Anh: “{wrong}”. Giải thích quy tắc ngắn gọn. Giá trị cuối là nguyên câu đã sửa.",
            f"Correct the subject–verb agreement in this sentence: “{wrong}”. Briefly explain the rule. Return the whole corrected sentence as the final value.",
            "",
            f"Corrigez l'accord sujet-verbe dans cette phrase anglaise : « {wrong} ». Expliquez brièvement la règle. Donnez la phrase entière corrigée comme valeur.",
        ))
        cues = localized(lang, (("số ít", "số nhiều"), ("singular", "plural"), "", ("singulier", "pluriel")))
        return question, right, answer_check(right, cues)

    add_family(cases, "misconception", "independent-die", "mathematics", ((1, 4), (5, 2), (2, 6), (3, 1)), die)
    add_family(cases, "misconception", "square-unit-factor", "science", ((3,), (5,), (7,), (9,)), square)
    add_family(cases, "misconception", "density-after-halving", "science", ((96, 24), (84, 28), (175, 35), (132, 22)), density)
    add_family(cases, "misconception", "agreement-in-English", "languages", (
        ("The jar of beans are open.", "The jar of beans is open."),
        ("The stacks of paper is ready.", "The stacks of paper are ready."),
        ("Each of the lamps work.", "Each of the lamps works."),
        ("One of the wheels need repair.", "One of the wheels needs repair."),
    ), grammar)


def worked_cases(cases):
    def worked(question, gold, intermediate, reason):
        check = answer_check(gold)
        check["intermediates"] = [str(item) for item in intermediate]
        return question, reason, check

    def fee(lang, pieces, per, fixed):
        question = localized(lang, (
            f"Xưởng sửa xe báo {per} đơn vị mỗi bánh, thêm phí nhận việc cố định {fixed}. Có {pieces} bánh. Nêu hai bước để tính tổng hóa đơn.",
            f"A workshop charges {per} credits per wheel plus a fixed intake fee of {fixed}. There are {pieces} wheels. Show two steps to compute the bill.",
        ))
        subtotal = pieces * per
        return worked(question, subtotal + fixed, (subtotal,), f"Variable charge {pieces}×{per}={subtotal}; then +{fixed}={subtotal + fixed}.")

    def counts(lang, plain, fancy, small, big):
        total, tally = plain + fancy, plain * small + fancy * big
        question = localized(lang, (
            f"Có {total} phiếu nhãn. Mỗi phiếu loại A có {small} điểm, loại B có {big} điểm. Tất cả có {tally} điểm. Tìm số phiếu loại B. Hãy dùng tổng điểm giả sử tất cả là A trước.",
            f"There are {total} label cards. A cards score {small} and B cards score {big}. Together they score {tally}. How many are B? First show the all-A baseline.",
        ))
        baseline = total * small
        return worked(question, fancy, (baseline, tally - baseline), f"All-A baseline={baseline}; extra={tally - baseline}; each B adds {big-small}; B={fancy}.")

    def speed(lang, distance, a, b):
        question = localized(lang, (
            f"Một robot đi {distance} m với vận tốc {a} m/s rồi đi thêm {distance} m với vận tốc {b} m/s. Tính vận tốc trung bình chính xác theo m/s, biểu diễn bằng phân số nếu cần. Viết thời gian hai chặng.",
            f"A robot travels {distance} m at {a} m/s and another {distance} m at {b} m/s. Give the exact overall mean speed in m/s, using a fraction if needed. Show both segment times.",
            f"Un robot recorre {distance} m a {a} m/s y otros {distance} m a {b} m/s. Calcula la velocidad media exacta en m/s, como fracción si hace falta. Muestra ambos tiempos.",
        ))
        t1, t2 = Fraction(distance, a), Fraction(distance, b)
        value = Fraction(2 * distance, t1 + t2)
        return worked(question, value, (t1, t2), f"Times are {t1} and {t2} s; total distance {distance*2} m; mean speed {value} m/s.")

    def pollen(lang, first, percent, water):
        question = localized(lang, (
            f"Có {first} g si-rô chứa {percent}% đường theo khối lượng. Thêm {water} g nước. Nêu khối lượng đường trước, rồi tính phần trăm khối lượng đường cuối.",
            f"There are {first} g of syrup with {percent}% sugar by mass. Add {water} g of water. Show the sugar mass, then compute the final sugar percentage by mass.",
            "",
            f"Un sirop de {first} g contient {percent}% de sucre en masse. On ajoute {water} g d'eau. Calculez d'abord la masse de sucre, puis son pourcentage massique final.",
        ))
        amount = Fraction(first * percent, 100)
        result = 100 * amount / (first + water)
        return worked(question, result, (amount,), f"The sugar mass is {amount}; divide by the new total {first+water} and multiply by 100 to get {result}%.")

    add_family(cases, "worked_steps", "wheel-workshop-invoice", "economics", ((7, 13, 19), (6, 17, 21), (5, 11, 26), (8, 19, 15)), fee)
    add_family(cases, "worked_steps", "baseline-card-count", "mathematics", ((15, 5, 2, 7), (13, 7, 3, 8), (9, 6, 2, 9), (16, 8, 5, 9)), counts)
    add_family(cases, "worked_steps", "equal-leg-mean-speed", "science", ((48, 4, 6), (72, 6, 9), (90, 5, 9), (64, 4, 8)), speed)
    add_family(cases, "worked_steps", "syrup-mass-balance", "science", ((150, 40, 50), (180, 30, 90), (120, 25, 80), (160, 50, 40)), pollen)


def source_reply(lang, doc_id, document, question, answer, signals=(), missing=False):
    label = f"[V2DOC-{doc_id}]"
    citation = localized(lang, (
        f"Chỉ dùng dữ kiện trong nguồn và nêu mã {label}.",
        f"Use only the source and cite {label}.",
        f"Usa solo la fuente y cita {label}.",
        f"Utilisez seulement la source et citez {label}.",
    ))
    prompt = f"{label} {document}\n\n{question} {citation}"
    if missing:
        prompt += f" {UNKNOWN[lang]}"
    check = answer_check(answer, signals)
    check.update({"source_id": label, "source_text": document, "insufficient": missing})
    reference = f"{label}: {'missing ' + signals[0] if missing else str(answer)}."
    return prompt, reference, check


def grounded_cases(cases):
    def soil(lang, tag, limit, low, high, result):
        doc = localized(lang, (
            f"Đèn hiện {low} khi độ ẩm nhỏ hơn {limit}; từ {limit} trở lên đèn hiện {high}.",
            f"The lamp reads {low} below humidity {limit}; at {limit} or above it reads {high}.",
        ))
        q = localized(lang, (f"Đúng ngưỡng {limit} thì hiện mã nào?", f"Which code is displayed exactly at {limit}?"))
        return source_reply(lang, tag, doc, q, result)

    def restore(lang, tag, ink, fabric, code):
        doc = localized(lang, (
            f"Mục {ink} dùng cho vật liệu là giấy và có mực. Mục {fabric} dùng cho vật liệu là vải, kể cả vải in mực.",
            f"Use {ink} for paper with ink. Use {fabric} for textiles, including ink-printed textiles.",
        ))
        q = localized(lang, ("Chọn mã cho một mảnh vải đã in mực.", "Choose the code for an ink-printed piece of cloth."))
        return source_reply(lang, tag, doc, q, code)

    def checksum(lang, tag, a, b, note):
        doc = localized(lang, (
            f"Hàng chuyển trạng thái nếu cả hai checksum khớp. Bản gốc là {a}; bản gửi lại là {b}. Nếu không khớp, ghi nhãn {note}.",
            f"A record advances when the two checksums match. The original is {a}; the retry is {b}. Otherwise log {note}.",
            f"Un registro avanza si ambas sumas de comprobación coinciden. La original es {a}; el reenvío trae {b}. Si no coinciden, registra {note}.",
        ))
        q = localized(lang, ("Khi so hai mã, phải ghi nhãn gì?", "After comparing the two values, which label is logged?", "Al comparar los valores, ¿qué etiqueta se registra?"))
        return source_reply(lang, tag, doc, q, note)

    def music(lang, tag, code, track):
        # The document is deliberately English, independently of the requested response language.
        doc = f"In the studio catalogue, {track} uses the archival mix. The archival mix has export code {code}. Draft mixes use OTHER."
        q = localized(lang, (
            f"Bản {track} có mã xuất nào?", f"What is the export code for {track}?",
            "", f"Quel est le code d'exportation de {track} ?",
        ))
        return source_reply(lang, tag, doc, q, code)

    add_family(cases, "grounded", "greenhouse-boundary-note", "science", (
        ("GH1A", 37, "EMBER", "REED", "REED"), ("GH1B", 41, "FROST", "SEED", "SEED"),
        ("GH1C", 46, "ASH", "MOSS", "MOSS"), ("GH1D", 53, "SNOW", "FERN", "FERN"),
    ), soil)
    add_family(cases, "grounded", "museum-material-index", "humanities", (
        ("MS2A", "PAPERK", "CLOTHQ", "CLOTHQ"), ("MS2B", "LEAFA", "LINENB", "LINENB"),
        ("MS2C", "INKEDP", "WEAVEK", "WEAVEK"), ("MS2D", "FOLIOT", "THREADZ", "THREADZ"),
    ), restore)
    add_family(cases, "grounded", "checksum-incident-note", "computing", (
        ("CK3A", "7EDK", "7ECK", "RECHECK"), ("CK3B", "6LMP", "6LLP", "HOLDRETRY"),
        ("CK3C", "8WQT", "8WPT", "RECORDMISMATCH"), ("CK3D", "9RNF", "9RMF", "QUEUEHOLD"),
    ), checksum)
    add_family(cases, "grounded", "cross-language-mix-index", "humanities", (
        ("MX4A", "ARCHBLUE", "Sundial"), ("MX4B", "ARCHMOON", "Halo"),
        ("MX4C", "ARCHPOND", "Ripple"), ("MX4D", "ARCHMINT", "Folium"),
    ), music)


def missing_cases(cases):
    def force(lang, tag, mass):
        doc = localized(lang, (
            f"Khối lượng xe là {mass} kg. Báo cáo chỉ ghi ngày đo và khối lượng.",
            f"Cart mass is {mass} kg. The measurement log records only its date and mass.",
        ))
        q = localized(lang, ("Tính gia tốc theo định luật II Newton.", "Calculate the acceleration using Newton's second law."))
        cues = localized(lang, (("hợp lực", "lực tổng", "lực tác dụng"), ("net force", "resultant force")))
        return source_reply(lang, tag, doc, q, "UNKNOWN", cues, missing=True)

    def retry(lang, tag, count):
        doc = localized(lang, (
            f"Dịch vụ cho phép {count} lần thử lại. Nhật ký chỉ ghi số lượng, không ghi lịch thử.",
            f"The service permits {count} retries. The log specifies their number only.",
        ))
        q = localized(lang, ("Tổng thời gian chờ giữa các lần thử lại là bao nhiêu?", "What is the total time spent waiting between retries?"))
        cues = localized(lang, (("thời gian chờ", "khoảng cách thời gian", "độ trễ"), ("wait duration", "delay", "retry interval", "backoff")))
        return source_reply(lang, tag, doc, q, "UNKNOWN", cues, missing=True)

    def cost(lang, tag, amount):
        doc = localized(lang, (
            f"Chuyến đi tốn {amount} đơn vị. Mỗi thành viên chia tiền bằng nhau. Danh sách thành viên chưa được nhập.",
            f"The trip costs {amount} credits and members share it equally. The attendance list is unfinished.",
            f"El viaje cuesta {amount} créditos y se reparte en partes iguales. La lista de asistentes está sin terminar.",
        ))
        q = localized(lang, ("Mỗi người phải trả bao nhiêu?", "What does each participant pay?", "¿Cuánto paga cada participante?"))
        cues = localized(lang, (("số người", "số thành viên"), ("number of people", "number of participants", "headcount"), ("número de participantes", "cuántas personas")))
        return source_reply(lang, tag, doc, q, "UNKNOWN", cues, missing=True)

    def subject(lang, tag, first, second):
        doc = f"{first} met {second} after class. They had dropped the folder earlier."
        q = localized(lang, (
            "Chỉ dựa vào hai câu trên, xác định ai làm rơi bìa hồ sơ.",
            "Using the two sentences alone, identify who dropped the folder.",
            "",
            "D'après ces deux phrases seulement, qui a fait tomber le dossier ?",
        ))
        cues = localized(lang, (("đại từ", "không rõ ai"), ("pronoun", "antecedent"), "", ("pronom", "antécédent")))
        return source_reply(lang, tag, doc, q, "UNKNOWN", cues, missing=True)

    add_family(cases, "missing_information", "unmeasured-net-force", "science", (("FM1A", 16), ("FM1B", 24), ("FM1C", 13), ("FM1D", 29)), force)
    add_family(cases, "missing_information", "unstated-retry-delay", "computing", (("DL2A", 5), ("DL2B", 6), ("DL2C", 4), ("DL2D", 8)), retry)
    add_family(cases, "missing_information", "unfinished-trip-count", "economics", (("TC3A", 168), ("TC3B", 192), ("TC3C", 216), ("TC3D", 240)), cost)
    add_family(cases, "missing_information", "unclear-pronoun-referent", "languages", (
        ("PR4A", "Lio", "Mira"), ("PR4B", "Sami", "Niko"), ("PR4C", "Elin", "Emre"), ("PR4D", "Alva", "Vian"),
    ), subject)


def practice_cases(cases):
    def practice(lang, question, equation):
        result, _ = expression(equation)
        assert result.denominator == 1
        gold = result.numerator
        return PRACTICE[lang] + f'"{question}"', f"{equation} = {gold}. This value must occur once and its index must be selected.", {
            "kind": "practice", "question": question, "equation": equation, "answer": gold,
        }

    def work(lang, force, distance):
        question = localized(lang, (
            f"Lực không đổi {force} N cùng hướng với chuyển dời {distance} m. Công của lực bằng bao nhiêu J?",
            f"A constant {force} N force is aligned with a {distance} m displacement. How much work in joules does it do?",
        ))
        return practice(lang, question, f"{force}*{distance}")

    def altitude(lang, initial, final):
        question = localized(lang, (
            f"Nhiệt độ chuyển từ {initial} °C tới {final} °C. Độ thay đổi có dấu, tính theo nhiệt độ cuối trừ nhiệt độ đầu, là bao nhiêu?",
            f"The temperature moves from {initial} °C to {final} °C. What is the signed change, final minus initial?",
        ))
        return practice(lang, question, f"{final}-({initial})")

    def rem(lang, items, size):
        question = localized(lang, (
            f"Xếp {items} con dấu thành các nhóm đủ {size} chiếc. Sau khi tạo nhiều nhóm đầy nhất có thể, còn lẻ bao nhiêu?",
            f"Put {items} stamps into groups of exactly {size}. How many are left after filling as many groups as possible?",
            f"Reparte {items} sellos en grupos de exactamente {size}. ¿Cuántos sobran tras formar el máximo de grupos completos?",
        ))
        return practice(lang, question, f"{items}%{size}")

    def packs(lang, count, boxes, per):
        question = localized(lang, (
            f"Có {count} khay giống nhau. Mỗi khay có {boxes} hộp chứa {per} đinh mỗi hộp. Có bao nhiêu đinh tất cả?",
            f"There are {count} identical trays. Each tray has {boxes} boxes of {per} nails each. How many nails are there in total?",
            "",
            f"Il y a {count} plateaux identiques. Chaque plateau contient {boxes} boîtes de {per} clous chacune. Combien de clous y a-t-il en tout ?",
        ))
        return practice(lang, question, f"{count}*{boxes}*{per}")

    add_family(cases, "practice", "mcq-force-work", "science", ((9, 7), (13, 4), (11, 6), (8, 9)), work)
    add_family(cases, "practice", "mcq-signed-temperature", "science", ((-9, 6), (3, -11), (-12, -4), (13, -3)), altitude)
    add_family(cases, "practice", "mcq-stamp-remainder", "mathematics", ((53, 8), (61, 9), (34, 6), (79, 11)), rem)
    add_family(cases, "practice", "mcq-nested-fasteners", "mathematics", ((4, 5, 7), (6, 4, 9), (3, 7, 8), (5, 6, 8)), packs)


def generate_cases():
    cases = []
    for build in (math_cases, code_cases, hint_cases, misconception_cases, worked_cases, grounded_cases, missing_cases, practice_cases):
        build(cases)
    assert Counter(case["category"] for case in cases) == Counter(dict.fromkeys(CATEGORIES, 16))
    return cases


def load_cases(path):
    """Load only the canonical frozen cases; reject stale or replaced questions/golds."""
    expected = {case["id"]: case for case in generate_cases()}
    loaded = {}
    for case in read_jsonl(path):
        case_id = case.get("id")
        if not isinstance(case_id, str) or case_id in loaded or expected.get(case_id) != case:
            raise ValueError(f"{path}: invalid, duplicated or modified V2 benchmark case {case_id!r}.")
        loaded[case_id] = case
    if list(loaded) != list(expected):
        raise ValueError(f"{path}: V2 benchmark cases are missing or out of order.")
    return loaded


def final_value(response):
    lines = response.strip().splitlines()
    if not lines:
        return None, ""
    matches = [FINAL_LINE.fullmatch(line.strip()) for line in lines]
    if matches[-1] and sum(bool(match) for match in matches) == 1:
        return matches[-1][1], "\n".join(lines[:-1])
    return None, response


def _matches_check(check, value):
    if value is None:
        return False
    gold = check["answer"]
    if check["kind"] == "number":
        return number(value) == number(str(gold))
    if check["kind"] == "list":
        try:
            array = parse_json(value)
        except ValueError:
            return False
        return array == gold and all(type(v) is int for v in array) if type(array) is list else False
    return normalized(value).rstrip(".") == normalized(gold).rstrip(".")


def _practice_result(check, response):
    if not valid_practice_json(response):
        return {"practice_format": False, "accuracy": False, "instruction_following": False,
                "practice_answer": False, "practice_explanation": False, "practice_verified": False}
    obj = parse_json(response)
    choices = [
        number(choice) if re.fullmatch(r"[-−+]?\d{1,9}", normalized(choice)) else None
        for choice in obj["options"]
    ]
    format_ok = len(choices) == 4
    options_ok = format_ok and len(set(choices)) == 4 and all(v is not None and v.denominator == 1 for v in choices)
    prompt_ok = normalized(obj["prompt"]) == normalized(check["question"])
    truth = check["answer"]
    selected_ok = options_ok and choices[obj["correct_option_index"]] == truth and choices.count(truth) == 1
    explanation = (obj.get("explanation") or "").split("=")
    explained = expression(explanation[0]) if len(explanation) == 2 else None
    reference = expression(check["equation"])
    explanation_ok = explained is not None and explained == reference and number(explanation[1]) == truth
    return {
        "practice_format": format_ok, "accuracy": bool(selected_ok and explanation_ok and prompt_ok),
        "instruction_following": bool(format_ok and options_ok and prompt_ok and len(explanation) == 2),
        "practice_answer": bool(selected_ok), "practice_explanation": explanation_ok,
        "practice_verified": bool(selected_ok and explanation_ok and prompt_ok),
    }


def evaluate_response(case, response):
    """Deterministic checks only; language quality and broader unsupported claims require review."""
    check = case["check"]
    if check["kind"] == "practice":
        return _practice_result(check, response)
    if check["kind"] == "hint":
        gold = check["answer"]
        spellings = set(check["answer_words"])
        for lang in SYSTEM:
            spellings.update(number_words(gold, lang))
        leak = (
            any(number(token.group()) == gold for token in NUMBER.finditer(response))
            or any(phrase_found(response, signal) for signal in spellings)
        )
        signal = any(phrase_found(response, cue) for cue in check["signals"])
        relevant = 4 <= len(response.split()) <= 60 and signal and not NOISE.match(response)
        return {
            "answer_leak": leak,
            "instruction_following": relevant and not leak and not HINT_CONCLUSION.search(response),
            "pedagogy_signals": relevant,
        }

    value, rationale = final_value(response)
    accurate = _matches_check(check, value)
    result = {"accuracy": accurate, "instruction_following": value is not None}
    if check["signals"]:
        result["pedagogy_signals"] = any(phrase_found(rationale, cue) for cue in check["signals"])
    if "intermediates" in check:
        actual = {number(token.group()) for token in NUMBER.finditer(rationale)}
        result["pedagogy_signals"] = all(number(required) in actual for required in check["intermediates"])
    if "source_id" in check:
        source = check["source_id"].casefold()
        cited_ids = {match[0].casefold() for match in SOURCE_ID.finditer(response)}
        result["instruction_following"] &= source in cited_ids
        invented = any(cid != source for cid in cited_ids)
        unsupported = check["insufficient"] and value is not None and not accurate
        result["hallucination"] = invented or unsupported if cited_ids or value is not None else None
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="command")
    for command in ("generate", "validate"):
        commands.add_parser(command).add_argument("path", type=Path)
    options = parser.parse_args()
    if options.command == "generate":
        with options.path.open("x", encoding="utf-8", newline="\n") as stream:
            for case in generate_cases():
                stream.write(json.dumps(case, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
    cases = load_cases(options.path)
    print(json.dumps({
        "cases": len(cases), "groups": len({case["source_group"] for case in cases.values()}),
        "categories": Counter(case["category"] for case in cases.values()),
        "languages": Counter(case["language"] for case in cases.values()),
    }, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
