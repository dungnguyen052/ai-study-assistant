"""Kiểm tra bài làm bằng code, không dùng AI.

Model 4B chấm bài hay bịa lỗi (bài đúng vẫn báo sai) và tính toán không đáng tin. Mô-đun này kiểm chứng
từng dòng bài làm ở những dạng máy kiểm tra chắc chắn được:

- phương trình một ẩn x (bậc 1, bậc 2): mỗi dòng biến đổi phải giữ nguyên tập nghiệm của đề;
- chuỗi phép tính số (kể cả phần trăm, dòng tiếp nối bắt đầu bằng "="): hai vế liền nhau phải bằng nhau;
- cân bằng phương trình hóa học: số nguyên tử mỗi nguyên tố hai vế phải bằng nhau;
- đổi đơn vị vận tốc km/h <-> m/s.

Kết quả được đưa cho Gia sư (Qwen) diễn đạt lại, và dùng để kiểm tra câu trả lời của Qwen. Dòng nào không
phân tích chắc chắn được thì bỏ qua (không bao giờ kết luận sai từ một dòng không hiểu).
"""
import ast
import math
import re
from dataclasses import dataclass
from fractions import Fraction
from itertools import product
from typing import Literal
from unicodedata import combining, normalize

Verdict = Literal['correct', 'wrong', 'calculations_ok']
Poly = dict[int, Fraction]

MAX_LINES = 40
MAX_DEGREE = 4
SUPERSCRIPTS = str.maketrans('⁰¹²³⁴⁵⁶⁷⁸⁹', '0123456789')
SUBSCRIPTS = str.maketrans('₀₁₂₃₄₅₆₇₈₉', '0123456789')
ELEMENTS = set(
    'H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr '
    'Rb Sr Ag Cd Sn Sb I Ba Pt Au Hg Pb'.split()
)


@dataclass(frozen=True)
class WorkCheck:
    kind: Literal['equation', 'arithmetic', 'chemistry', 'units']
    verdict: Verdict
    step: int | None = None          # số thứ tự dòng trong bài làm (từ 1)
    student_line: str = ''
    reason: str = ''
    fix: str = ''
    answer: str = ''

    def as_payload(self) -> dict[str, object]:
        payload: dict[str, object] = {'verdict': self.verdict, 'kind': self.kind}
        for key in ('step', 'student_line', 'reason', 'fix', 'answer'):
            value = getattr(self, key)
            if value not in (None, ''):
                payload[key] = value
        return payload


# ---------- số và biểu thức ----------

def fmt(value: Fraction) -> str:
    if value.denominator == 1:
        return str(value.numerator)
    if (10**6 % value.denominator == 0) or abs(value) >= 100:
        text = f'{float(value):.6f}'.rstrip('0').rstrip('.')
        return text.replace('.', ',')
    return f'{value.numerator}/{value.denominator}'


def _plain(text: str) -> str:
    return ''.join(ch for ch in normalize('NFD', text.casefold()) if not combining(ch)).replace('đ', 'd')


def _clean_numbers(text: str) -> str:
    text = re.sub(r'(?<=\d)\.(?=\d{3}(?!\d))', '', text)   # 72.000 -> 72000 (dấu chấm phân cách nghìn)
    return re.sub(r'(?<=\d),(?=\d)', '.', text)            # 3,14 -> 3.14


def _math_text(line: str) -> tuple[str, bool, bool] | None:
    """Đổi một dòng bài làm thành biểu thức; trả (biểu thức, có tiếp nối '=' ở đầu, là phép gần đúng)."""
    text = line
    approx = '≈' in text or 'π' in text
    continuation = text.strip().startswith(('=', '≈'))
    for sup, digit in (('²', '^2'), ('³', '^3'), ('⁴', '^4')):
        text = text.replace(sup, digit)
    text = (text.replace('−', '-').replace('–', '-').replace('×', '*').replace('·', '*').replace('÷', '/')
            .replace(':', '/').replace('≈', '=').replace('π', '(157/50)'))
    text = _clean_numbers(text)
    text = re.sub(r'(\d+(?:\.\d+)?)\s*%\s*(?:của|cua|of)\s*(\d+(?:\.\d+)?)', r'(\1/100*\2)', text)
    text = re.sub(r'(\d+(?:\.\d+)?)\s*%', r'(\1/100)', text)
    text = re.sub(r'(?<=[\d)])\s+x\s+(?=[\d(])', '*', text)   # "2 x 3": dấu nhân viết bằng chữ x
    runs = re.findall(r'[0-9x.+\-*/^()=\s]+', text)
    runs = [run for run in runs if '=' in run and re.search(r'\d', run)]
    if not runs:
        return None
    best = max(runs, key=lambda run: len(run.replace(' ', ''))).strip()
    best = best.lstrip('*/+.)').rstrip('*/+-.=( ').strip()
    best = best.lstrip('=').strip()   # "v = s/t = 72/2 = 36" chỉ giữ phần số; dòng tiếp nối đã ghi ở continuation
    # bỏ ngoặc không khớp ở hai đầu
    while best.count('(') > best.count(')') and best.startswith('('):
        best = best[1:].strip()
    while best.count(')') > best.count('(') and best.endswith(')'):
        best = best[:-1].strip()
    if best.count('(') != best.count(')') or not best:
        return None
    return best, continuation, approx


def _to_python(expr: str) -> str:
    expr = expr.replace('^', '**')
    expr = re.sub(r'(?<=[\d)])\s*(?=[x(])', '*', expr)
    expr = re.sub(r'(?<=x)\s*(?=[(\d])', '*', expr)
    return expr


def _poly(expr: str) -> Poly:
    tree = ast.parse(_to_python(expr).strip(), mode='eval')
    if sum(1 for _ in ast.walk(tree)) > 120:
        raise ValueError('quá phức tạp')

    def add(a: Poly, b: Poly, sign: int = 1) -> Poly:
        out = dict(a)
        for k, v in b.items():
            out[k] = out.get(k, Fraction(0)) + sign * v
        return {k: v for k, v in out.items() if v != 0}

    def mul(a: Poly, b: Poly) -> Poly:
        out: Poly = {}
        for i, u in a.items():
            for j, v in b.items():
                if i + j > MAX_DEGREE:
                    raise ValueError('bậc quá cao')
                out[i + j] = out.get(i + j, Fraction(0)) + u * v
        return {k: v for k, v in out.items() if v != 0}

    def walk(node) -> Poly:
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            value = Fraction(str(node.value))
            return {0: value} if value else {}
        if isinstance(node, ast.Name) and node.id == 'x':
            return {1: Fraction(1)}
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            inner = walk(node.operand)
            return {k: -v for k, v in inner.items()} if isinstance(node.op, ast.USub) else inner
        if isinstance(node, ast.BinOp):
            left, right = walk(node.left), walk(node.right)
            if isinstance(node.op, ast.Add):
                return add(left, right)
            if isinstance(node.op, ast.Sub):
                return add(left, right, -1)
            if isinstance(node.op, ast.Mult):
                return mul(left, right)
            if isinstance(node.op, ast.Div):
                if set(right) - {0} or not right:
                    raise ValueError('chia cho biểu thức chứa x hoặc cho 0')
                return {k: v / right[0] for k, v in left.items()}
            if isinstance(node.op, ast.Pow):
                if set(right) - {0}:
                    raise ValueError('số mũ chứa x')
                power = right.get(0, Fraction(0))
                if power.denominator != 1 or not 0 <= power <= MAX_DEGREE:
                    raise ValueError('số mũ không hỗ trợ')
                result: Poly = {0: Fraction(1)}
                for _ in range(int(power)):
                    result = mul(result, left)
                return result
        raise ValueError('cú pháp không hỗ trợ')

    result = walk(tree.body)
    if any(max(abs(v.numerator), v.denominator) > 10**30 for v in result.values()):
        raise ValueError('số quá lớn')
    return result


def _degree(p: Poly) -> int:
    return max(p) if p else -1


def _at(p: Poly, x: Fraction) -> Fraction:
    return sum((c * x**k for k, c in p.items()), Fraction(0))


def _proportional(a: Poly, b: Poly) -> bool:
    if not a or not b or set(a) != set(b):
        return False
    ratio = next(iter(a.values())) / b[next(iter(a))]
    return all(a[k] == ratio * b[k] for k in a)


def _sqrt(value: Fraction) -> Fraction | None:
    if value < 0:
        return None
    n, d = math.isqrt(value.numerator), math.isqrt(value.denominator)
    return Fraction(n, d) if n * n == value.numerator and d * d == value.denominator else None


def _roots(p: Poly) -> set[Fraction] | None:
    """Nghiệm hữu tỉ khi tính chắc được (bậc 1, bậc 2); None nếu không xác định được."""
    deg = _degree(p)
    if deg == 1:
        return {-p.get(0, Fraction(0)) / p[1]}
    if deg == 2:
        a, b, c = p[2], p.get(1, Fraction(0)), p.get(0, Fraction(0))
        disc = b * b - 4 * a * c
        if disc < 0:
            return set()
        root = _sqrt(disc)
        if root is None:
            return None
        return {(-b - root) / (2 * a), (-b + root) / (2 * a)}
    return None


def _close(a: Fraction, b: Fraction, approx: bool) -> bool:
    if a == b:
        return True
    tolerance = Fraction(1, 100) if approx else Fraction(1, 10**9)
    return abs(a - b) <= tolerance * max(abs(a), abs(b), Fraction(1, 100))


LABEL = re.compile(r'^\s*(?:bài làm|bài giải|lời giải|giải|trả lời)\s*[:.]?\s*', re.IGNORECASE)


def strip_labels(attempt: str) -> str:
    """Bỏ nhãn "Bài làm:", "Giải:" ở đầu dòng: nhãn không phải một bước, để số bước khớp với vở của học sinh."""
    lines = (LABEL.sub('', normalize('NFC', line), count=1).strip() for line in attempt.splitlines())
    return '\n'.join(line for line in lines if line)


def _lines(attempt: str) -> list[str]:
    return strip_labels(attempt).splitlines()[:MAX_LINES]


def _readable(value: Fraction) -> str:
    """Số để đọc: phân số không hết thì ghi gần đúng (70 : 6 ≈ 11,67) thay vì 35/3."""
    text = fmt(value)
    return text if '/' not in text else '≈ ' + f'{float(value):.2f}'.replace('.', ',')


def _roots_text(roots: set[Fraction]) -> str:
    ordered = sorted(roots)
    if not ordered:
        return 'phương trình vô nghiệm'
    if len(ordered) == 1:
        return f'x = {fmt(ordered[0])}'
    return ' hoặc '.join(f'x = {fmt(r)}' for r in ordered)


# ---------- phương trình ẩn x ----------

def _equation_parts(text: str) -> list[Poly] | None:
    parsed = _math_text(text)
    if parsed is None or 'x' not in parsed[0]:
        return None
    sides = [side.strip() for side in parsed[0].split('=')]
    if len(sides) < 2 or any(not side for side in sides):
        return None
    try:
        return [_poly(side) for side in sides]
    except (ArithmeticError, SyntaxError, ValueError, RecursionError):
        return None


def _reference_equation(problem: str) -> Poly | None:
    for chunk in re.split(r'[\n;]', problem):
        parts = _equation_parts(chunk)
        if parts and len(parts) == 2:
            diff = _sub(parts[0], parts[1])
            if _degree(diff) >= 1:
                return diff
    return None


def _sub(a: Poly, b: Poly) -> Poly:
    out = dict(a)
    for k, v in b.items():
        out[k] = out.get(k, Fraction(0)) - v
    return {k: v for k, v in out.items() if v != 0}


def _keeps_solutions(diff: Poly, reference: Poly) -> bool | None:
    deg = _degree(diff)
    if deg == -1:
        return True                      # đồng nhất 0 = 0
    if deg == 0:
        return _roots(reference) == set()  # "0 = 5" chỉ đúng khi đề vô nghiệm
    if deg == 1:
        return _at(reference, _roots(diff).pop()) == 0
    return _proportional(diff, reference)


def check_equation(problem: str, attempt: str) -> WorkCheck | None:
    lines = _lines(attempt)
    reference = _reference_equation(problem)
    first_line = None
    if reference is None:
        for index, line in enumerate(lines):
            parts = _equation_parts(line)
            if parts and len(parts) == 2 and _degree(_sub(parts[0], parts[1])) >= 1:
                reference, first_line = _sub(parts[0], parts[1]), index
                break
    if reference is None:
        return None
    roots = _roots(reference)
    checked = 0
    previous_line = problem.strip().splitlines()[-1] if problem.strip() else ''
    final: set[Fraction] | None = None
    for index, line in enumerate(lines):
        if index == first_line:
            continue
        pieces = re.split(r'\s(?:hoặc|hay|và)\s|;', line)
        piece_roots: set[Fraction] = set()
        line_ok = True
        any_piece = False
        solution_line = True
        for piece in pieces:
            parts = _equation_parts(piece)
            if parts is None:
                solution_line = False
                continue
            any_piece = True
            for left, right in zip(parts, parts[1:]):
                diff = _sub(left, right)
                if _degree(diff) == -1:
                    continue
                if not _keeps_solutions(diff, reference):
                    line_ok = False
            # "x = 4": dòng kết luận nghiệm
            if len(parts) >= 2 and parts[0] == {1: Fraction(1)} and _degree(parts[-1]) <= 0:
                piece_roots.add(parts[-1].get(0, Fraction(0)))
            else:
                solution_line = False
        if not any_piece:
            continue
        checked += 1
        if not line_ok:
            got = None
            parts = _equation_parts(pieces[0])
            if parts and len(parts) >= 2:
                got = _roots(_sub(parts[0], parts[-1]))
            reason = 'Dòng này làm thay đổi nghiệm của phương trình'
            if roots is not None:
                reason += f' (phương trình ban đầu có {_roots_text(roots)}'
                reason += f', còn dòng này cho {_roots_text(got)})' if got is not None else ')'
            reason += '. Có bước biến đổi sai (khai triển, chuyển vế, đổi dấu hoặc tính toán).'
            return WorkCheck('equation', 'wrong', step=index + 1, student_line=line, reason=reason,
                             fix=f'Biến đổi lại từ dòng đúng trước đó ("{previous_line}") sao cho hai vế luôn tương đương',
                             answer=_roots_text(roots) if roots is not None else '')
        previous_line = line
        if solution_line and piece_roots:
            final = piece_roots
    if not checked:
        return None
    if roots is not None and final is not None and first_line is None:
        if final == roots:
            return WorkCheck('equation', 'correct', reason='Mọi bước biến đổi đều giữ đúng nghiệm của phương trình.',
                             answer=_roots_text(roots))
        missing = roots - final
        return WorkCheck('equation', 'wrong', step=len(lines), student_line=lines[-1],
                         reason=f'Kết luận còn thiếu nghiệm {", ".join(f"x = {fmt(r)}" for r in sorted(missing))}.',
                         fix=_roots_text(roots), answer=_roots_text(roots))
    return WorkCheck('equation', 'calculations_ok', reason='Các bước biến đổi đã kiểm tra đều giữ đúng nghiệm.',
                     answer=_roots_text(roots) if roots is not None else '')


# ---------- chuỗi phép tính ----------

def _value(expr: str) -> Fraction:
    poly = _poly(expr)
    if set(poly) - {0}:
        raise ValueError('có ẩn')
    return poly.get(0, Fraction(0))


def check_arithmetic(attempt: str) -> WorkCheck | None:
    previous: Fraction | None = None
    previous_expr = ''
    checked = 0
    for index, line in enumerate(_lines(attempt)):
        parsed = _math_text(line)
        if parsed is None or 'x' in parsed[0]:
            previous = None
            continue
        expr, continuation, approx = parsed
        try:
            values = [_value(side) for side in expr.split('=') if side.strip()]
        except (ArithmeticError, SyntaxError, ValueError, RecursionError):
            previous = None
            continue
        if continuation and previous is not None:
            values.insert(0, previous)
        if len(values) < 2:
            previous = values[-1] if values else None
            continue
        checked += 1
        for left, right in zip(values, values[1:]):
            if not _close(left, right, approx):
                mixed = (previous_expr if continuation else expr.split('=')[0])
                order = (' Nhớ thứ tự: nhân, chia trước; cộng, trừ sau.'
                         if re.search(r'[*/]', mixed) and re.search(r'[+\-]', mixed) else '')
                return WorkCheck('arithmetic', 'wrong', step=index + 1, student_line=line,
                                 reason=f'Phép tính sai: giá trị đúng là {_readable(left)}, không phải {_readable(right)}.{order}',
                                 fix=f'= {fmt(left)}', answer=fmt(left))
        previous = values[-1]
        previous_expr = expr.split('=')[-1]
    if not checked:
        return None
    return WorkCheck('arithmetic', 'calculations_ok', reason='Các phép tính số học đều đúng.')


# ---------- phương trình hóa học ----------

def _formula(text: str) -> dict[str, int] | None:
    text = text.translate(SUBSCRIPTS)
    pos = 0

    def group() -> dict[str, int] | None:
        nonlocal pos
        counts: dict[str, int] = {}
        while pos < len(text) and text[pos] != ')':
            if text[pos] == '(':
                pos += 1
                inner = group()
                if inner is None or pos >= len(text) or text[pos] != ')':
                    return None
                pos += 1
                items = inner
            else:
                found = re.match(r'[A-Z][a-z]?', text[pos:])
                if not found or found.group() not in ELEMENTS:
                    return None
                pos += len(found.group())
                items = {found.group(): 1}
            digits = re.match(r'\d+', text[pos:])
            times = int(digits.group()) if digits else 1
            pos += len(digits.group()) if digits else 0
            for element, count in items.items():
                counts[element] = counts.get(element, 0) + count * times
        return counts

    result = group()
    return result if result and pos == len(text) else None


def _chem_side(text: str) -> list[tuple[int, str, dict[str, int]]] | None:
    terms = []
    for term in text.split('+'):
        term = term.strip()
        found = re.fullmatch(r'(\d*)\s*([A-Za-z0-9()₀-₉]+)', term)
        if not found:
            return None
        atoms = _formula(found.group(2))
        if atoms is None:
            return None
        terms.append((int(found.group(1) or 1), found.group(2).translate(SUBSCRIPTS), atoms))
    return terms or None


def _chem_equation(line: str):
    parts = re.split(r'\s*(?:→|->|⟶|=>)\s*', line.strip().rstrip('.'))
    if len(parts) != 2:
        return None
    left = _chem_side(re.sub(r'^.*?:\s*', '', parts[0]) if ':' in parts[0] else parts[0])
    right = _chem_side(parts[1])
    return (left, right) if left and right else None


def _atoms(side) -> dict[str, int]:
    total: dict[str, int] = {}
    for coefficient, _, atoms in side:
        for element, count in atoms.items():
            total[element] = total.get(element, 0) + coefficient * count
    return total


def _show(side) -> str:
    return ' + '.join(f'{c if c > 1 else ""}{n}' for c, n, _ in side)


def _balanced_text(left, right) -> str | None:
    species = [atoms for _, _, atoms in left] + [atoms for _, _, atoms in right]
    if len(species) > 5:
        return None
    for coefficients in sorted(product(range(1, 9), repeat=len(species)), key=sum):
        l_side = [(c, n, a) for c, (_, n, a) in zip(coefficients, left)]
        r_side = [(c, n, a) for c, (_, n, a) in zip(coefficients[len(left):], right)]
        if _atoms(l_side) == _atoms(r_side):
            return f'{_show(l_side)} → {_show(r_side)}'
    return None


def check_chemistry(problem: str, attempt: str) -> WorkCheck | None:
    target = None
    for chunk in problem.splitlines() or [problem]:
        target = _chem_equation(chunk)
        if target:
            break
    target_species = (sorted(n for _, n, _ in target[0]), sorted(n for _, n, _ in target[1])) if target else None
    checked = False
    for index, line in enumerate(_lines(attempt)):
        equation = _chem_equation(line)
        if equation is None:
            continue
        left, right = equation
        if target and (sorted(n for _, n, _ in left), sorted(n for _, n, _ in right)) != target_species:
            continue
        checked = True
        if _atoms(left) != _atoms(right):
            fix = _balanced_text(left, right) or ''
            diffs = [f'{e}: vế trái {_atoms(left).get(e, 0)}, vế phải {_atoms(right).get(e, 0)}'
                     for e in sorted(set(_atoms(left)) | set(_atoms(right))) if _atoms(left).get(e, 0) != _atoms(right).get(e, 0)]
            return WorkCheck('chemistry', 'wrong', step=index + 1, student_line=line,
                             reason='Phương trình chưa cân bằng, số nguyên tử chưa bằng nhau (' + '; '.join(diffs) + ').',
                             fix=fix, answer=fix)
    if not checked:
        return None
    return WorkCheck('chemistry', 'correct', reason='Số nguyên tử mỗi nguyên tố ở hai vế đã bằng nhau.')


# ---------- đổi đơn vị vận tốc ----------

def check_speed_units(problem: str, attempt: str) -> WorkCheck | None:
    p = _clean_numbers(_plain(problem))
    asks_ms, asks_kmh = 'm/s' in p, 'km/h' in p or 'km/gio' in p
    km = re.search(r'(\d+(?:\.\d+)?)\s*km\b', p)
    hours = re.search(r'(\d+(?:\.\d+)?)\s*(?:gio|h\b)', p)
    meters = re.search(r'(\d+(?:\.\d+)?)\s*m\b(?!/)', p)
    seconds = re.search(r'(\d+(?:\.\d+)?)\s*(?:giay|s\b)', p)
    if asks_ms and km and hours and not asks_kmh:
        other = Fraction(km.group(1)) / Fraction(hours.group(1))      # km/h
        right, unit, other_unit = other * 1000 / 3600, 'm/s', 'km/h'
        conversion = f'{fmt(other)} km/h = {fmt(other)} × 1000 : 3600 = {fmt(right)} m/s'
    elif asks_kmh and meters and seconds and not asks_ms:
        other = Fraction(meters.group(1)) / Fraction(seconds.group(1))  # m/s
        right, unit, other_unit = other * Fraction(36, 10), 'km/h', 'm/s'
        conversion = f'{fmt(other)} m/s = {fmt(other)} × 3,6 = {fmt(right)} km/h'
    else:
        return None
    lines = _lines(attempt)
    unit_pattern = re.escape(unit).replace('h', '(?:h|gio)')
    for index in range(len(lines) - 1, -1, -1):
        text = _clean_numbers(_plain(lines[index]))
        found = re.findall(r'(\d+(?:\.\d+)?)\s*' + unit_pattern, text)
        if not found:
            continue
        stated = Fraction(found[-1])
        if _close(stated, right, True):
            return WorkCheck('units', 'correct', reason=f'Đã đổi đúng đơn vị: {conversion}.', answer=f'{fmt(right)} {unit}')
        if _close(stated, other, True):
            reason = (f'{fmt(other)} là vận tốc tính theo {other_unit}, chưa đổi sang {unit} như đề yêu cầu.')
        else:
            reason = f'Kết quả {fmt(stated)} {unit} chưa đúng.'
        return WorkCheck('units', 'wrong', step=index + 1, student_line=lines[index], reason=reason,
                         fix=conversion, answer=f'{fmt(right)} {unit}')
    return None


# ---------- tổng hợp ----------

def check_work(problem: str, attempt: str | None) -> WorkCheck | None:
    """Kết quả kiểm chứng chắc chắn nhất cho bài làm, hoặc None nếu bài này máy không kiểm tra được."""
    if not attempt or not attempt.strip():
        return None
    results = [r for r in (check_speed_units(problem, attempt), check_chemistry(problem, attempt),
                           check_equation(problem, attempt), check_arithmetic(attempt)) if r is not None]
    if not results:
        return None
    wrong = [r for r in results if r.verdict == 'wrong']
    if wrong:
        return min(wrong, key=lambda r: r.step or 10**6)
    for kind in ('units', 'chemistry', 'equation'):
        for result in results:
            if result.kind == kind and result.verdict == 'correct':
                return result
    return results[0]
