"""Поиск чата по сказанному имени — для открытия чата, «напиши маме», «что пишет Ахмад».

Голос даёт имя в падеже («с мамой», «Ахмаду»), иногда разорванным («Оно Жоним» вместо «Онажоним»), а в Telegram
контакт может быть подписан латиницей («Anvar») и с эмодзи («Мама ❤️»). best_match сравнивает всё это:
точное имя → начало/целое слово → похожесть (difflib ≥ 0.62). Навыков здесь нет, только помощники.
"""
from __future__ import annotations

import difflib
import re

# латиница → кириллица, чтобы «Anvar» нашёлся по «Анвар»
_LAT = [("shch", "щ"), ("sh", "ш"), ("ch", "ч"), ("zh", "ж"), ("kh", "х"), ("ts", "ц"), ("ya", "я"), ("yu", "ю"),
        ("yo", "ё"), ("ye", "е"), ("o'", "о"), ("g'", "г"), ("a", "а"), ("b", "б"), ("c", "к"), ("d", "д"), ("e", "е"),
        ("f", "ф"), ("g", "г"), ("h", "х"), ("i", "и"), ("j", "дж"), ("k", "к"), ("l", "л"), ("m", "м"), ("n", "н"),
        ("o", "о"), ("p", "п"), ("q", "к"), ("r", "р"), ("s", "с"), ("t", "т"), ("u", "у"), ("v", "в"), ("w", "в"),
        ("x", "х"), ("y", "й"), ("z", "з")]
_ENDINGS = ("ами", "ями", "ому", "ему", "ого", "его", "ой", "ей", "ою", "ом", "ем", "ём", "ым", "им", "ам", "ям",
            "а", "я", "у", "ю", "е", "и", "ы")
NOT_PERSON = re.compile(r"^(?:с )?(?:gpt|джи ?пи ?ти|гпт|жпт|чат ?гпт|chat ?gpt|ии|нейросет\w*|бот\w* gpt)$")


def cyr(s: str) -> str:
    s = s.lower().replace("ё", "е")
    for lat, ru in _LAT:
        s = s.replace(lat, ru)
    return s


def clean(s: str) -> str:
    """«🌟 Мама ❤️» → «мама»: только буквы, цифры и пробелы, латиница переведена в кириллицу."""
    return " ".join(re.sub(r"[^\w\s]", " ", cyr(s)).split())


_NAME_ENDINGS = ("ою", "ой", "ей", "ом", "ем", "ём", "а", "я", "у", "ю", "е", "ы")   # падежи имён; «-им», «-ам» — часть имени


def base(word: str) -> str:
    """«ахмаду» → «ахмад», «мамой» → «мам»: начальная часть слова без падежного окончания (для поиска в приложении)."""
    w = word.lower()
    for end in _NAME_ENDINGS:
        if w.endswith(end) and len(w) > len(end) + 2:
            return w[: -len(end)]
    return w


def stems(who: str) -> list[str]:
    """«с мамой» → мамой, мам, мама, мамя; «оно жоним» → также «оножоним» (распознавание рвёт имя)."""
    w = clean(re.sub(r"^(?:с|со|к|ко|у)\s+", "", who.strip().lower()))
    out = [w, w.replace(" ", "")]
    words = w.split()
    for i, word in enumerate(words):
        b = base(word)
        if b != word:
            for repl in ("", "а", "я"):
                out.append(" ".join(words[:i] + [b + repl] + words[i + 1:]))
    return [x for x in dict.fromkeys(out) if x]


def best_match(who: str, names: list[str]) -> int:
    """Индекс самого похожего имени из списка или -1."""
    keys = [clean(n) for n in names]
    variants = stems(who)
    for v in variants:
        for i, k in enumerate(keys):
            if k and (k == v or k.replace(" ", "") == v):
                return i
    for v in variants:
        for i, k in enumerate(keys):
            if k and (k.startswith(v + " ") or v in k.split() or (len(v) >= 4 and k.startswith(v))):
                return i
    score, pick = 0.0, -1
    for v in variants:
        for i, k in enumerate(keys):
            if not k:
                continue
            # каждое сказанное слово должно на что-то походить: «телеграм джарвис» — не чат «Telegram»
            per_word = sum(max(difflib.SequenceMatcher(None, w, part).ratio() for part in k.split())
                           for w in v.split()) / len(v.split())
            r = max(difflib.SequenceMatcher(None, v.replace(" ", ""), k.replace(" ", "")).ratio(), per_word)
            if r > score:
                score, pick = r, i
    return pick if score >= 0.72 else -1


def word_fits(want: str, seen: str) -> bool:
    """Одно слово имени: «мам» ~ «мама», «ахмада» ~ «ахмад», но «ахмад» ≁ «ахмадали» (лишние 3 буквы — другой человек)."""
    if want == seen:
        return True
    short, long_ = sorted((want, seen), key=len)
    if len(short) >= 3 and long_.startswith(short) and len(long_) - len(short) <= 2:
        return True
    return len(short) >= 4 and difflib.SequenceMatcher(None, want, seen).ratio() >= 0.8
