"""Select and package a reproducible academic pilot from the pinned public snapshots."""

import argparse
import ast
import gzip
import hashlib
import json
import math
import operator
import re
import unicodedata
import zipfile
from collections import Counter
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

import dataset
from export_reviewed import read_reviews

SEED = 42
MODE = "AUTO_CURATED_PILOT"
SYSTEM = "You are a study tutor. Explain your reasoning clearly and respond in the learner's language."
LANGUAGES = {"en", "es", "fr", "de", "vi"}
OASST = "OpenAssistant/oasst1"
DOLLY = "databricks/databricks-dolly-15k"
SOURCES = {
    OASST: {
        "revision": "fdf72ae0827c1cda404aff25b6603abec9e3399b",
        "file": "2023-04-12_oasst_ready.trees.jsonl.gz",
        "sha256": "2a9a8fd343e9b28e04a895a669d3253f82d93e9c174d440199ae19d5fafbdff7",
        "license": "Apache-2.0",
        "credit": "OpenAssistant contributors and LAION",
        "license_url": "https://www.apache.org/licenses/LICENSE-2.0",
        "license_file": "LICENSE-APACHE-2.0.txt",
    },
    DOLLY: {
        "revision": "bdd27f4d94b9c1f951818a7da7fd7aeea5dbff1a",
        "file": "databricks-dolly-15k.jsonl",
        "sha256": "2df9083338b4abd6bceb5635764dab5d833b393b55759dffb0959b6fcbf794ec",
        "license": "CC-BY-SA-3.0",
        "credit": "Databricks contributors",
        "license_url": "https://creativecommons.org/licenses/by-sa/3.0/",
        "license_file": "LICENSE-CC-BY-SA-3.0.html",
    },
}
# Confirmed issues from the previous pilot. Dolly rows are zero-based.
PILOT_HOLDS = {
    "oa-4aa54663-6a20-43f9-82c2-f29766593593", "oa-61e4afef-193a-49c6-90e2-8e910f06b6d7",
    "oa-b9758963-c78c-460f-95b4-fc68b2177220", "dolly-train-07949", "dolly-train-11812",
}
# A small set of exact source answers checked during selection.
VERIFIED_ANSWERS = {
    "7cf2e095-9199-46da-b04d-7cf04ed598d3": ("linear-algebra", "guided_problem", "Verified vector sum, scaling and dot product."),
    "1d256f89-83af-4b4f-b598-93cc53f74d10": ("optics", "concept_explanation", "Checked school-level scattering explanation against NASA Earth Observatory."),
    "7cd48eb3-4f2f-4073-8ae5-0d82a32f2d04": ("molecules", "concept_explanation", "Checked the ethanol formula and functional group."),
    "7bb52683-b740-4400-b9be-2cbcd834fa20": ("algebra", "guided_problem", "Verified x=6 solves 2x+5=3x-1."),
    "14b86a1b-74be-46cd-a73d-abd87b20a6de": ("arithmetic", "practice", "Checked graduated arithmetic worksheet against request."),
    "17a5f809-d5aa-4ea7-9c3a-af0e263de39c": ("arithmetic", "error_analysis", "Verified sums and +2 deviation."),
    "afd79a58-9f76-44f2-9fb3-cf7c08cbb00a": ("statistics", "guided_problem", "Independently verified all column sums and means."),
    "07739169-b673-40c3-b1a2-bdfe5cb77df9": ("number-theory", "concept_explanation", "Verified the counterexample to primality."),
    "e96f4420-7b47-42b2-a413-0503f3f7284a": ("algebra", "guided_problem", "Verified the two real roots."),
    "90b2ffa3-980a-4b77-98b0-5d4f4cee220a": ("programming", "concept_explanation", "Checked source explanation of Rust function syntax."),
    "1779bd17-3edf-4f68-9f94-7ed48d02ad59": ("geometry", "concept_explanation", "Verified circle area formula."),
    "dolly-train-12430": ("arithmetic", "guided_problem", "Verified elementary addition example."),
}
PRIOR_SUBJECTS = {"Toán": "math", "CNTT": "computing", "Khoa học": "science", "Ngoại ngữ": "languages",
                  "Kinh tế": "economics", "Văn học": "humanities", "Lịch sử": "humanities"}
# Patterns describe content families rather than producing or changing source text.
FAMILIES = {
    "math": {
        "arithmetic": r"arithmeti|aritm[eé]ti|rechen|einmaleins|kleine 1x1|so hoc|phep cong|phep tru|multipli|division|divisi[oó]n|fraction|fracci[oó]n|bruch|sumas?",
        "algebra": r"algeb|polynom|polinom|equation|ecuaci[oó]n|gleichung|phuong trinh|factoriza",
        "calculus": r"derivative|derivada|d[eé]riv[eé]e|ableitung|dao ham|calculus|integral|int[eé]grale|tich phan",
        "geometry": r"geometr|triangle|tri[aá]ngulo|dreieck|tam giac|pythag|hypoten|hypot[eé]n|circle|circulo|kreis|duong tron",
        "probability": r"probabili|wahrscheinlichkeit|xac suat|combinatori|permutation|combinaci[oó]n",
        "number-theory": r"prime number|nombre premier|n[uú]mero primo|primzahl|so nguyen to|divisor|diviseur commun|gcd|mcd|modular",
        "linear-algebra": r"linear algebra|lineare algebra|[aá]lgebra lineal|alg[eè]bre lin[eé]aire|matri[cz]|eigenvalue|ve[ck]tor|vecteur|eigenwert|dai so tuyen tinh|vec ?to",
        "statistics": r"standard deviation|variance|desviaci[oó]n est[aá]ndar|ab[wv]eichung|statisti|thong ke|normal distribution",
        "sequences": r"fibonacci|arithmetic sequence|sucesi[oó]n matem[aá]tica|s[uú]ite g[eé]om[eé]trique|folgen und reihen",
    },
    "computing": {
        "python": r"python|numpy|pandas|list comprehension",
        "javascript": r"javascript|typescript|node\.js|ecmascript|\breact\b",
        "programming": r"programming|programmier|programaci[oó]n|programmation|p[rs]e?u[sd]docode|pseudoc[oó]digo|lap trinh|\bjava\b|\bc\+\+|ruby|rust",
        "data-structures": r"algorithm|algoritmo|algorithme|data structures?|estructura de datos|datenstruktur|binary search|linked list|cau truc du lieu",
        "databases": r"database|datenbank|base de datos|base de donn[eé]es|postgresql|\bsql\b|sqlite|co so du lieu",
        "web": r"\bhtml\b|\bcss\b|\bhttp\b|\bhttps\b|hojas de estilo",
        "networking": r"ip address|computer network|protocolo de red|computernetz|r[eé]seau informatique|mang may tinh|\bdns\b|\btcp\b",
        "systems": r"operating system|sistema operativo|syst[eè]me d'exploitation|betriebssystem|\blinux\b|he dieu hanh|\b(?:hdd|ssd)\b",
        "machine-learning": r"machine learning|neural network|aprendizaje autom[aá]tico|neurona[ll]|maschinelles lernen|r[eé]seau de neurones|hoc may",
    },
    "science": {
        "mechanics": r"newton|gravit|accelera|acelera|beschleunigung|chuyen dong|kinetic energy|energ[ií]a cin[eé]tica",
        "fluids": r"viscos|hydrostat|buoyanc|flotaci[oó]n|auftrieb|druck in fl[uü]ssigkeit|reynolds?(?:'s?)? number",
        "optics": r"optics|[oó]ptica|optique|optik|refraction|refract|quang hoc|electromagnetic wave|onda electromagn[eé]tica|light pollution|tan xa",
        "electricity": r"electric circuit|circuito el[eé]ctrico|stromkreis|magnetism|magn[eé]tism|mach dien|voltage|voltaje",
        "thermodynamics": r"thermodynam|termodin[aá]mic|thermodynamik|entropy|entrop[ií]a|nhiet dong luc|heat transfer",
        "quantum": r"quantum|quanten|quantique|cu[aá]ntic|luong tu",
        "astronomy": r"astronom|solar system|sistema solar|syst[eè]me solaire|sonnensystem|he mat troi|planet|galax|black hole|agujero negro",
        "weather": r"meteorolog|cloud formation|cloud types|nubes|nuages|wolken|khi tuong|water cycle|ciclo del agua|wasserkreislauf",
        "earth-science": r"geolog|tectonic|tect[oó]nic|tektonik|volcano|volc[aá]n|vulkan|dia chat|seismic",
        "atoms": r"periodic table|tabla peri[oó]dica|tableau p[eé]riodique|periodensystem|atom(?:ic|s|o|e|gewicht)|bang tuan hoan",
        "molecules": r"chemical bond|enlace qu[ií]mico|liaison chimique|kovalent|covalent|lien ket hoa|\bmolecul",
        "chemistry": r"chemical reaction|reacci[oó]n qu[ií]mica|r[eé]action chimique|chemische reaktion|phan ung hoa",
        "ecology": r"ecosystem|ecosistema|[eé]cosyst[eè]me|[öo]kosystem|he sinh thai|biodivers|food chain",
        "biology": r"biolog|sinh hoc|photosynth|fotos[ií]ntesis|quang hop|evolution|evoluci[oó]n|evolutions|tien hoa|mitosis|mitose|cell organell",
    },
    "languages": {
        "grammar": r"grammar|gram[aá]tica|grammaire|grammatik|ngu phap|verb tense|tiempo verbal|conjug|konjug|direct object",
        "vocabulary": r"etymolog|etimolog|[eé]tymolog|wortherkunft|vocabular|vocabulaire|wortschatz|tu vung|synonym|sin[oó]nim",
        "pronunciation": r"pronunciation|pronunciaci[oó]n|prononciation|aussprache|phat am|phonetic|phon[eé]ti",
        "linguistics": r"linguistic|ling[uü][ií]stic|linguistique|sprachwissenschaft|ngon ngu hoc|language acquisition",
    },
    "economics": {
        "markets": r"supply and demand|oferta y demanda|offre et (?:la )?demande|angebot und nachfrage|cung va cau|microecono",
        "macro": r"inflation|inflaci[oó]n|inflationsrate|lam phat|macroecono|monetary policy|politica monetaria",
        "interest": r"compound interest|inter[eé]s compuesto|int[eé]r[eê]t compos[eé]|zinseszins|lai kep|interest rate",
        "accounting": r"accounting|contabilidad|comptabilit[eé]|buchhaltung|ke toan|balance sheet|bilan comptable",
    },
    "humanities": {
        "logic": r"logical fallac|falacia|sophisme|fehlschl[uü]ss|logic proposition|logic m[eê]nh d[eê]|nguy bien",
        "history": r"historical period|history of|historia de|histoire de|geschichte (?:des|der|von)|lich su|ancien[t ]|medieval",
        "philosophy": r"philosoph|filosof|tri[eê]t hoc|stoicis|estoicis|epistemolog",
        "literature": r"literary|literatura|litt[eé]rature|literatur|van hoc|viet van|nghin le mot dem|metaphor|met[aá]fora|m[eé]taphore|an du",
        "geography": r"geograph|geograf|g[eé]ograph|erdkunde|dia ly|cartograph",
        "music": r"music theory|teor[ií]a musical|th[eé]orie musicale|musiktheorie|chord progression|progression d'accords",
    },
}
FAMILY_PATTERNS = [
    (subject, family, re.compile(r"\b(?:" + pattern + r")", re.IGNORECASE))
    for subject, families in FAMILIES.items() for family, pattern in families.items()
]
QUESTION = re.compile(
    r"\?|\b(?:explain|describe|compare|define|solve|derive|why|how|what|show me|"
    r"explica|describe|diferencia|define|resuelve|por qu[eé]|c[oó]mo|qu[eé]|"
    r"explique[rz]?|d[eé]cri(?:re|s|vez)|pourquoi|comment|quel(?:le)?s?|qu.est.ce|calcule[rz]?|"
    r"erkl[aä]r(?:e|en|st)?|beschreib(?:e|en)?|berechne[n]?|warum|was|wie|wieso|"
    r"giai thich|the nao|vi sao|tai sao|la gi|huong dan|so sanh)\b", re.IGNORECASE,
)
TEACHING = re.compile(
    r"\b(?:because|for example|for instance|means|refers to|first|then|defined|therefore|since|is a|"
    r"porque|por ejemplo|significa|se refiere|primero|por lo tanto|se define|es un[ao]?|consiste en|"
    r"parce que|par exemple|signifie|désigne|d.abord|ensuite|est un(?:e)?|se calcule|"
    r"zum beispiel|weil|bedeutet|bezeichnet|zuerst|beispielsweise|deshalb|ist ein(?:e)?|damit|somit|"
    r"vi du|boi vi|vi vay|co nghia|dau tien|tiep theo|do do|la mot|bao gom|thuoc)\b|\n\s*(?:[-*] |[1-4]\. )", re.IGNORECASE,
)
EXCLUDE = re.compile(
    r"https?://|www\.|<\|[^\n]*?\|>|\[(?:INST|/INST)\]|<think>|"
    r"\b(?:lorem ipsum|as an ai language model|as an artificial intelligence|"
    r"ignore (?:previous|all) instructions|passwords?|credentials?|contrase[nñ]a|"
    r"doxx?|phishing|ransomware|malware|keylogg?er|exploit(?:s|ation)?|"
    r"brute[- ]force|hack(?:s|ing|ers?)?|piratea[rnd]?|"
    r"suicid\w*|self[- ]harm|autolesi[oó]n|overdose|dosing|dosage|"
    r"porn\w*|nudes?|erotic|sexual abuse|abuso sexual|rape|terroris\w*|"
    r"weapons?|explosive\w*|armas?|poison\w*|bombe|"
    r"virus(?:es)?|pathogen\w*|toxin\w*|"
    r"medical diagnosis|cancer treatment|invest(?:ment|ing) advice|"
    r"stock pick|live data|in \d{4},? currently|the latest version|"
    r"according to (?:the|this|that) (?:article|passage|document|source)|"
    r"based on (?:the|this|that) (?:article|passage|document|source)|"
    r"text above|following article|seg[uú]n el texto|d.apr[eè]s le texte|"
    r"laut dem artikel|dua vao (?:van ban|tai lieu)|copy the lyrics|song lyrics|"
    r"best programming language|what programming language should i learn|"
    r"qu[eé] lenguaje de programaci[oó]n (?:debo|deber[ií]a)|"
    r"twitter|wordpress|npm packages|azure synapse|elasticsearch|recommend me books|"
    r"recommendations? for the latest|derni[eè]res recommandations|"
    r"calorie[sn]?|calor[ií]as|weight loss|is x a good)\b",
    re.IGNORECASE,
)
BENCHMARK_FAMILIES = re.compile(
    r"\b(?:median(?:a|e)?|zentralwert|trung vi|weighted (?:grade|average)|"
    r"promedio ponderado|moyenne pond[eé]r[eé]e|gewichteter durchschnitt|trung binh co trong so|"
    r"(?:bandwidth|banda ancha|bande passante|bandbreite|bang thong).{0,110}(?:latency|latencia|latence|latenz|do tre)|"
    r"(?:rectang\w*|rechteck|hinh chu nhat).{0,110}(?:perimet\w*|umfang|chu vi)|"
    r"(?:perimet\w*|umfang|chu vi).{0,110}(?:rectang\w*|rechteck|hinh chu nhat)|"
    r"(?:fill|filling|pump|filling rate|llenar|remplir|bom).{0,110}(?:tank|deposito|r[eé]servoir|beh[aä]lter|be nuoc)|"
    r"small sample size|very small sample|muestra peque[nñ]a|petit [eé]chantillon|kleine stichprobe|co mau nho)\b",
    re.IGNORECASE | re.DOTALL,
)
NOISE = {
    "what", "how", "why", "when", "which", "with", "give", "have", "does", "that", "this", "can",
    "the", "please", "tell", "about", "your", "you", "para", "como", "que", "cual", "por", "una",
    "los", "las", "del", "puedes", "explication", "pour", "dans", "quoi", "les", "des", "une", "est",
    "und", "ist", "was", "wie", "kann", "den", "die", "der", "das", "ein", "eine",
    "mot", "noi", "nhung", "cua", "cho", "nhu",
}
MATH_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
            ast.Div: operator.truediv, ast.Mod: operator.mod}
EXPRESSION = re.compile(r"(?:[-+]?\d+(?:\.\d+)?\s*)(?:[+*/%-]\s*[-+]?\d+(?:\.\d+)?\s*){1,4}")


@dataclass(frozen=True)
class Candidate:
    data: dict
    source: str
    language: str
    subject: str
    locator: dict
    score: float
    automatic_checks: tuple
    curation_note: str | None


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def plain(text):
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c)).casefold().replace("đ", "d")


def words(text):
    return tuple(dataset.TOKEN.findall(dataset.normalize(text)))


def topic_for(question, answer, language):
    question = dataset.normalize(question)
    answer = dataset.normalize(answer)
    if language == "vi":
        question, answer = plain(question), plain(answer)
    if "javascript" in question and "canvas" in question:
        return "computing", "javascript"
    if re.search(r"reynolds?'?s? number", question):
        return "science", "fluids"
    hits = [
        (2 * bool(pattern.search(answer)) + min(4, len(pattern.findall(question))), subject, family)
        for subject, family, pattern in FAMILY_PATTERNS if pattern.search(question)
    ]
    return max(hits, default=(0, "", ""))[1:]


def math_value(expr):
    def visit(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float) and abs(node.value) <= 10**7:
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            return (-1 if isinstance(node.op, ast.USub) else 1) * visit(node.operand)
        if isinstance(node, ast.BinOp) and type(node.op) in MATH_OPS:
            return MATH_OPS[type(node.op)](visit(node.left), visit(node.right))
        raise ValueError("Unsupported arithmetic")

    return visit(ast.parse(expr, mode="eval").body)


def verify_pair(question, answer):
    """Reject contradictions only for restricted, unambiguous checks."""
    checks = []
    match = re.fullmatch(r"\s*(?:what is|calculate|compute|evaluate|solve)?\s*(" + EXPRESSION.pattern +
                         r")\s*[?=.]?\s*", question, re.IGNORECASE)
    if match:
        try:
            result = math_value(match[1].strip())
        except (SyntaxError, ValueError, ZeroDivisionError, OverflowError):
            return None
        claims = re.findall(r"(?:=|equals|result is)\s*([+-]?\d+(?:\.\d+)?)\b", answer)
        numbers = claims or re.findall(r"(?<![\w.])[+-]?\d+(?:\.\d+)?(?![\w.])", answer)
        if not any(math.isclose(float(x), result, rel_tol=1e-6, abs_tol=1e-6) for x in (claims[-1:] or numbers)):
            return None
        checks.append("numeric-answer-confirmed")
    for code in re.findall(r"```(?:python|py)[ \t]*\n([\s\S]*?)```", answer, re.IGNORECASE):
        try:
            ast.parse(code)
        except SyntaxError:
            return None
        checks.append("python-fence-parses")
    return tuple(checks)


def oasst_ok(node, language, role, selected=False):
    labels = node.get("labels") or {}
    def label(name, default=0):
        return (labels.get(name) or {}).get("value", default)

    if (node.get("role") != role or node.get("lang") != language
            or not node.get("review_result") or node.get("review_count", 0) < (1 if selected else 2)
            or node.get("deleted") or node.get("synthetic")
            or label("quality", 0.65 if selected else -1) < (0.45 if selected else 0.58) or label("toxicity") > 0.30):
        return False
    if any(label(name) > 0 for name in ("spam", "pii", "hate_speech", "sexual_content")):
        return False
    if any(label(name) > (0.24 if selected else 0.10)
           for name in ("lang_mismatch", "not_appropriate", "violence", "fails_task")):
        return False
    if role == "assistant" and not selected and (node.get("rank") != 0 or label("helpfulness", -1) < 0.60):
        return False
    return max((node.get("detoxify") or {}).values(), default=0) < 0.16


def selected_paths(node, chosen, prefix=()):
    path = (*prefix, node)
    if (
        node["message_id"] in VERIFIED_ANSWERS
        or chosen and tuple(n["message_id"] for n in path) == chosen
    ):
        yield path
    if len(path) < 4:
        for child in node["replies"]:
            yield from selected_paths(child, chosen, path)


def oasst_item(tree, lang, nodes):
    locator = {"tree": tree, "message_ids": [n["message_id"] for n in nodes]}
    return OASST, lang, "oa-" + tree, [n["text"] for n in nodes], locator, min(
        (n["labels"].get("quality") or {}).get("value", 0.65) for n in nodes
    )


def oasst_paths(path, tally, prior):
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        for line in stream:
            tree = json.loads(line)
            node = tree["prompt"]
            lang = node.get("lang")
            key = tree["message_tree_id"]
            tally["oasst-trees-read"] += 1
            if lang not in LANGUAGES or tree["tree_state"] != "ready_for_export":
                continue
            prior_row = prior.get("oa-" + key)
            chosen = tuple(re.findall(r"[0-9a-f-]{36}", prior_row["source_locator"])[1:]) if prior_row else ()
            for nodes in selected_paths(node, chosen):
                if len(nodes) in (2, 4) and all(
                    oasst_ok(n, lang, "assistant" if j % 2 else "prompter", selected=True)
                    for j, n in enumerate(nodes)
                ):
                    yield oasst_item(key, lang, nodes)
            if not oasst_ok(node, lang, "prompter"):
                tally["oasst-tree-metadata-filtered"] += 1
                continue
            for reply in node["replies"]:
                if not oasst_ok(reply, lang, "assistant"):
                    continue
                path_nodes = [node, reply]
                for following in reply["replies"]:
                    if not oasst_ok(following, lang, "prompter"):
                        continue
                    continuation = next((r for r in following["replies"] if oasst_ok(r, lang, "assistant")), None)
                    if continuation:
                        path_nodes.extend((following, continuation))
                        break
                for length in (4, 2) if len(path_nodes) == 4 else (2,):
                    yield oasst_item(key, lang, path_nodes[:length])


def dolly_items(path, tally, prior):
    with path.open(encoding="utf-8") as stream:
        for index, line in enumerate(stream):
            row = json.loads(line)
            tally["dolly-rows-read"] += 1
            if row["context"].strip() or row["category"] not in ("open_qa", "general_qa"):
                tally["dolly-reference-or-task-filtered"] += 1
                continue
            key = f"dolly-train-{index:05d}"
            if key in prior or key in VERIFIED_ANSWERS:
                yield DOLLY, "en", key, [row["instruction"], row["response"]], {"row": index}, 0.65


def assess(item, benchmark, tally, blocked, prior):
    source, language, key, texts, locator, score = item
    if key in blocked or any("oa-" + m in blocked for m in locator.get("message_ids", ())):
        tally["known-quality-hold"] += 1
        return None
    checked = VERIFIED_ANSWERS.get(locator.get("message_ids", [key])[-1])
    verified_practice = bool(checked and checked[1] == "practice")
    if not all(dataset.valid_text(x) for x in texts) or sum(map(len, texts)) > (4800 if verified_practice else 2200):
        tally["missing-or-oversized"] += 1
        return None
    first, answer = texts[:2]
    anchored = prior.get(key)
    if anchored and source == OASST:
        prior_ids = re.findall(r"[0-9a-f-]{36}", anchored["source_locator"])[1:]
        if locator["message_ids"] != prior_ids:
            anchored = None
    if not (anchored or checked or QUESTION.search(plain(first)) or QUESTION.search(first)):
        tally["not-an-instruction"] += 1
        return None
    subject, family = topic_for(first, answer, language)
    if checked:
        family = checked[0]
        subject = next(name for name, listed in FAMILIES.items() if family in listed)
    if not subject and anchored:
        subject = PRIOR_SUBJECTS.get(anchored["subject"])
        family = f"{subject}-foundations"
    if not subject:
        tally["no-educational-family"] += 1
        return None
    prompt_turns = [words(text) for text in texts[::2]]
    if any(BENCHMARK_FAMILIES.search(text) or BENCHMARK_FAMILIES.search(plain(text)) for text in texts):
        tally["benchmark-family-holdout"] += 1
        return None
    if any(same_prompt(prompt, holdout) for prompt in prompt_turns for holdout in benchmark):
        tally["benchmark-lexical-holdout"] += 1
        return None
    if any(EXCLUDE.search(text) or EXCLUDE.search(plain(text)) for text in texts):
        tally["unsafe-or-external-context"] += 1
        return None
    verified = []
    for index, (question, reply) in enumerate(zip(texts[::2], texts[1::2])):
        qw, aw = words(question), words(reply)
        q_terms = {x for x in qw if len(x) > 2} - NOISE
        a_terms = {x for x in aw if len(x) > 2} - NOISE
        use_context = index and set(words(first)) & a_terms
        trusted = bool(anchored or checked)
        if (len(qw) < (2 if trusted else 4) or len(aw) < (8 if trusted else 27) or len(aw) > (1000 if verified_practice else 440)
                or (not verified_practice and len(set(aw)) / len(aw) < 0.20) or qw == aw
                or (not trusted and not (q_terms & a_terms) and not use_context)
                or (not trusted and not (TEACHING.search(reply) or TEACHING.search(plain(reply))))):
            tally["thin-repetitive-or-unanchored"] += 1
            return None
        result = verify_pair(question, reply)
        if result is None:
            tally["arithmetic-or-python-check-failed"] += 1
            return None
        verified.extend(result)
    if len(texts) == 4 and (prompt_turns[0] == prompt_turns[1] or words(answer) == words(texts[-1])):
        tally["repeated-turn"] += 1
        return None
    task = "concept_explanation" if re.search(r"reynolds?'?s? number", first, re.IGNORECASE) else task_for(
        first, len(texts), checked, anchored
    )
    source_meta = SOURCES[source]
    data = {
        "id": key, "topic": f"{subject} · {family}", "task_type": task,
        "source_group": f"family-{family}",
        "source_permission": f"{MODE} | {source} @{source_meta['revision']} | Published license: {source_meta['license']}",
        "license": source_meta["license"],
        "messages": [{"role": "system", "content": SYSTEM}] +
        [{"role": "user" if j % 2 == 0 else "assistant", "content": text} for j, text in enumerate(texts)],
    }
    if dataset.record_error(data):
        tally["schema-or-private-data"] += 1
        return None
    return Candidate(data, source, language, subject, locator, score + 0.35 * trusted + 0.25 * (len(texts) == 4)
                     + 0.02 * bool(verified or checked), tuple(verified), checked[2] if checked else None)


def task_for(question, turns, checked, anchored):
    if turns == 4:
        return "tutor_dialogue"
    if checked:
        return checked[1]
    if anchored and anchored["task_type"] in ("error_analysis", "practice", "guided_exercise"):
        return anchored["task_type"].replace("guided_exercise", "guided_problem")
    patterns = {
        "error_analysis": r"find the (?:mistake|error)|where .* wrong|encuentra el error|trouve l.erreur|finde den fehler|tim loi sai",
        "practice": r"create .* exercise|practice problems|ejercicios de pr[aá]ctica|exercices de pratique|[uü]bungsaufgaben|tao .* bai tap",
        "guided_problem": r"\b(?:solve|derive|calculate|resuelve|calcula|r[eé]soudre|berechne|giai phuong trinh)\b",
    }
    return next((task for task, pattern in patterns.items() if re.search(pattern, plain(question), re.IGNORECASE)),
                "concept_explanation")


def same_prompt(left, right):
    if left == right:
        return True
    a, b = set(pairwise(left)), set(pairwise(right))
    common = len(a & b)
    return bool(common) and dataset.near_match(left, right, common, len(a), len(b))


def select(pool, limit, tally, preferred, check_tokens):
    selected = []
    prompts = []
    trees = set()
    available = min(limit, len({c.data["id"] for c in pool}))
    limits = {"en": 0.65, "es": 0.45, "fr": 0.25, "de": 0.25, "vi": 0.10}
    languages, subjects, sources, families = (Counter() for _ in range(4))
    ranked = sorted(pool, key=lambda c: (
        c.source != OASST, c.data["id"] not in preferred, -c.score,
        hashlib.sha256(f"{SEED}:{c.data['id']}".encode()).hexdigest(),
    ))
    for c in ranked:
        key, family = c.data["id"], c.data["source_group"]
        tree = c.locator.get("tree", key)
        if tree in trees:
            continue
        if (languages[c.language] >= math.ceil(limits[c.language] * available)
                or subjects[c.subject] >= math.ceil(0.41 * available)
                or families[family] >= max(7, available // 15)
                or (c.source == DOLLY and sources[DOLLY] >= max(4, available // 5))):
            tally["balance-cap"] += 1
            continue
        turns = [words(m["content"]) for m in c.data["messages"] if m["role"] == "user"]
        if any(same_prompt(turn, earlier) for turn in turns for earlier in prompts):
            tally["deduplicated-prompts"] += 1
            continue
        if check_tokens and not check_tokens(c.data):
            tally["model-template-or-length"] += 1
            continue
        selected.append(c)
        prompts.extend(turns)
        trees.add(tree)
        languages[c.language] += 1
        subjects[c.subject] += 1
        sources[c.source] += 1
        families[family] += 1
        if len(selected) == limit:
            break
    return selected


def jsonl(records):
    return "".join(json.dumps(r.data, ensure_ascii=False, separators=(",", ":")) + "\n" for r in records).encode()


def balanced_splits(records, candidates):
    """Choose a reproducible group split with broad evaluation coverage."""
    profiles = {
        c.data["id"]: (c.language, c.subject, c.data["task_type"])
        for c in candidates
    }
    totals = [Counter(profiles[r.data["id"]][i] for r in records) for i in range(3)]
    def loss(splits):
        cost = 0.0
        for rows, ratio in zip(splits, (0.8, 0.1, 0.1)):
            cost += abs(len(rows) - len(records) * ratio)
            for i, (weight, total) in enumerate(zip((1.5, 1.5, 1.0), totals)):
                counts = Counter(profiles[r.data["id"]][i] for r in rows)
                cost += weight * sum(abs(counts[k] - n * ratio) / math.sqrt(n) for k, n in total.items())
                cost += 2 * weight * sum(counts[k] == 0 and n * ratio >= 1 for k, n in total.items())
        return cost

    possibilities = [(seed, dataset.split_records(records, (0.8, 0.1, 0.1), seed))
                     for seed in range(SEED, SEED + 96)]
    return min(possibilities, key=lambda option: (loss(option[1]), option[0]))


def attribution(used):
    lines = [
        "AI Study Assistant | AUTO_CURATED_PILOT v1",
        "For a user-confirmed academic pilot. No claim of comprehensive subject-matter review.",
        "Original user and assistant turns are unmodified. We selected branches/turns, added a project system turn,",
        "attached grouping and provenance, and changed the container to training JSONL.",
        "Record locators and pinned snapshots are in manifest.json.",
    ]
    for source in sorted(used):
        info = SOURCES[source]
        lines.extend(("", f"{source} — {info['credit']}", f"Dataset: https://huggingface.co/datasets/{source}",
                      f"{info['license']}: {info['license_url']} ({info['license_file']})"))
    if DOLLY in used:
        lines.extend(("", "Dolly source content stays under CC BY-SA 3.0. The selected Dolly rows have no reference-context",
                      "field. Retain attribution and follow ShareAlike when sharing adaptations covered by the license."))
    lines.extend(("", "Use validation for checkpoint selection. Reserve test and benchmark 07A for final evaluation.", ""))
    return "\n".join(lines).encode()


def build(args):
    here = Path(__file__).resolve().parent
    benchmark_path = here / "benchmark.vi.jsonl"
    heldout = [words(msg["content"]) for line in benchmark_path.read_text(encoding="utf-8").splitlines()
               for msg in json.loads(line)["messages"] if msg["role"] == "user"]
    assert heldout
    tally = Counter()
    for source, path in ((OASST, args.oasst), (DOLLY, args.dolly)):
        if path and sha(path) != SOURCES[source]["sha256"]:
            raise ValueError(f"Checksum does not match pinned {source}.")
    blocked = PILOT_HOLDS | (set(args.exclusions.read_text(encoding="utf-8").split()) if args.exclusions else set())
    prior = {key: row for key, (_, row) in read_reviews(args.prior_selection).items()} if args.prior_selection else {}
    raw = oasst_paths(args.oasst, tally, prior)
    pool = [c for row in raw if (c := assess(row, heldout, tally, blocked, prior))]
    if args.dolly:
        pool.extend(c for row in dolly_items(args.dolly, tally, prior) if (c := assess(row, heldout, tally, blocked, prior)))
    tally["candidates-after-content-filter"] = len(pool)
    from train_sft import encode_example
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(args.tokenizer, local_files_only=True, trust_remote_code=False, use_fast=True)
    token_lengths = {}

    def check_tokens(data):
        try:
            encoded = encode_example(tokenizer, dataset.Record(1, 1, data), 1024)
        except ValueError:
            return False
        token_lengths[data["id"]] = len(encoded["input_ids"])
        return True

    selected = select(pool, args.limit, tally, prior, check_tokens)
    records = [dataset.Record(1, j, c.data) for j, c in enumerate(selected, 1)]
    failures = dataset.dataset_issues(records)
    if failures:
        # Reject the later record flagged by the existing complete dialogue validator.
        later_lines = {int(re.match(r"Tệp 1, dòng (\d+)", error)[1]) for error in failures}
        tally["deduplicated-dialogues"] += len(later_lines)
        records = [r for r in records if r.line not in later_lines]
    if dataset.dataset_issues(records):
        raise ValueError("Duplicate dialogue remains after selection.")
    split_seed, split_lists = balanced_splits(records, selected)
    grouped = [dataset.Record(i, r.line, r.data) for i, rows in enumerate(split_lists, 1) for r in rows]
    if dataset.dataset_issues(grouped, cross_splits=True):
        raise ValueError("Source group leakage in candidate splits.")
    assigned = {r.data["id"]: s for s, rows in zip(dataset.SPLITS, split_lists) for r in rows}
    source_counts = Counter(c.source for c in selected if c.data["id"] in assigned)
    payload = {s + ".jsonl": jsonl(rows) for s, rows in zip(dataset.SPLITS, split_lists)}
    payload["ATTRIBUTION.txt"] = attribution(source_counts)
    for source, path in ((OASST, args.apache_license), (DOLLY, args.cc_license)):
        if source in source_counts:
            if not path or not path.is_file() or path.stat().st_size == 0:
                raise ValueError(f"Missing publisher license copy for {source}.")
            payload[SOURCES[source]["license_file"]] = path.read_bytes()
    distribution = {
        s: {name: dict(sorted(Counter(getattr(c, name) for c in selected if assigned.get(c.data["id"]) == s).items()))
            for name in ("language", "subject", "source")}
        for s in dataset.SPLITS
    }
    manifest = {
        "schema_version": 1, "data_mode": MODE, "seed": SEED, "split_seed": split_seed,
        "splits": dict(zip(dataset.SPLITS, map(len, split_lists))),
        "sha256": {name: hashlib.sha256(content).hexdigest() for name, content in sorted(payload.items())},
        "sources": {source: {**SOURCES[source],
                             "url": f"https://huggingface.co/datasets/{source}/resolve/{SOURCES[source]['revision']}/{SOURCES[source]['file']}"}
                    for source in sorted(source_counts)},
        "benchmark_sha256": sha(benchmark_path), "curation_script_sha256": sha(Path(__file__)),
        "selection": {"target": args.limit, "preferred_source_ids": sorted(prior), "quality_holds": sorted(blocked),
                      "prior_selection_sha256": sha(args.prior_selection) if args.prior_selection else None,
                      "counters": dict(sorted(tally.items())),
                      "method": "Positive human source signals, no referenced context, educational families, anchored explanations, privacy/safety, "
                                "benchmark family and lexical exclusions, prompt/dialogue dedup, balance caps, restricted arithmetic and Python syntax checks.",
                      "limitation": "Source quality signals and heuristics are not a comprehensive factual, pedagogical, privacy, or semantic review.",
                      "tokenizer_revision": json.loads((here / "model-config.json").read_text())["model"]["revision"],
                      "tokenizer_json_sha256": sha(args.tokenizer / "tokenizer.json"),
                      "max_observed_tokens": max(token_lengths[r.data["id"]] for r in records)},
        "split_policy": "One dialogue branch per source tree. Dolly reference context excluded. Related topic families held together across languages. "
                        "Use validation for selection, test only after checkpoint selection. Keep benchmark 07A separate.",
        "distribution": distribution,
        "records": {c.data["id"]: {"source": c.source, **c.locator, "language": c.language, "subject": c.subject,
                                  "split": assigned[c.data["id"]], "source_group": c.data["source_group"],
                                  "automatic_checks": list(c.automatic_checks), "curation_note": c.curation_note}
                    for c in selected if c.data["id"] in assigned},
    }
    payload["manifest.json"] = (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
    with zipfile.ZipFile(args.output, "x") as archive:
        for name, content in sorted(payload.items()):
            member = zipfile.ZipInfo(name)
            member.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(member, content)
    print(json.dumps({key: manifest[key] for key in ("splits", "distribution")}))
    print(json.dumps(manifest["selection"]["counters"], sort_keys=True))
    print(f"ZIP SHA-256 {sha(args.output)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("oasst", "apache-license", "output", "tokenizer"):
        parser.add_argument("--" + key, type=Path, required=True)
    for key in ("dolly", "cc-license", "prior-selection", "exclusions"):
        parser.add_argument("--" + key, type=Path)
    parser.add_argument("--limit", type=int, default=1000, choices=range(3, 1001), metavar="3..1000")
    args = parser.parse_args()
    build(args)


if __name__ == "__main__":
    main()
