#!/usr/bin/env python3
"""Entity resolution reconciler for Solvendo Internship 2026 - Problem A.

Pure Python 3 standard-library implementation designed for single-core,
offline execution in under 90 seconds on ~50,000 x 50,000 company records.

Usage:
    python3 main.py register_a.csv register_b.csv matches.csv
    python3 main.py register_a.csv register_b.csv matches.csv --validate data/sample_key.csv
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

REQUIRED_COLUMNS = (
    "record_id",
    "name",
    "jurisdiction",
    "city",
    "address_line",
    "incorporated",
    "registry_ref",
)

SENTINELS = frozenset({"", "-", "n/a", "na", "none", "null"})

MONTHS = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

NAME_ABBREVIATIONS = {
    "intl": "international",
    "itl": "international",
    "o/s": "overseas",
    "bros": "brothers",
    "bors": "brothers",
    "infra": "infrastructure",
    "ent": "enterprises",
    "pharma": "pharmaceuticals",
    "tech": "technologies",
    "elec": "electronics",
    "chem": "chemicals",
    "engg": "engineering",
    "eng": "engineering",
    "inds": "industries",
    "ind": "industries",
    "corp": "corporation",
    "inc": "incorporated",
    "pvt": "private",
    "ltd": "limited",
    "pet": "pte",
    "zfe": "fze",
}

ABBR_TYPO_TARGETS = {k: v for k, v in NAME_ABBREVIATIONS.items() if len(k) >= 4}

GLUED_LEGAL_TOKENS = {
    "pteltd": ("pte", "ltd"),
    "ptelimited": ("pte", "limited"),
    "pvtltd": ("pvt", "ltd"),
    "pvtlimited": ("pvt", "limited"),
    "privatelimited": ("private", "limited"),
    "privateltd": ("private", "ltd"),
    "coltd": ("co", "ltd"),
    "colimited": ("co", "limited"),
}

LEGAL_SINGLE_TOKENS = frozenset({
    "limited", "ltd", "private", "pvt", "pte", "co", "corporation", "corp",
    "incorporated", "inc", "llc", "plc", "gmbh", "ag", "aktiengesellschaft",
    "sarl", "sa", "nv", "bv", "kk", "kabushiki", "kaisha", "kabushik",
    "ltda", "fze",
})

LONG_LEGAL_TYPO_TARGETS = (
    "limited",
    "private",
    "corporation",
    "incorporated",
    "aktiengesellschaft",
    "kabushiki",
    "kaisha",
)

ADDR_ABBREVIATIONS = {
    "ind": "industrial",
    "est": "estate",
    "pk": "park",
    "ctr": "centre",
    "cntr": "centre",
    "st": "street",
    "rd": "road",
    "ave": "avenue",
    "blvd": "boulevard",
    "ln": "lane",
    "dr": "drive",
    "bldg": "building",
    "fl": "floor",
}

PUNCT_RE = re.compile(r"[.,'\"\\-]+")
SPACE_RE = re.compile(r"\s+")
DIGIT_COMMA_RE = re.compile(r"[\d,]")

MATCH_THRESHOLD = 0.75


def clean_val(value: str) -> str:
    """Strip whitespace and normalize known missing-data sentinels to empty string."""
    s = value.strip()
    return "" if s.lower() in SENTINELS else s


def is_valid_ymd(year: int, month: int, day: int) -> bool:
    """Validate calendar bounds for year, month, and day."""
    if not (1800 <= year <= 2100 and 1 <= month <= 12 and 1 <= day <= 31):
        return False
    if month in (4, 6, 9, 11) and day > 30:
        return False
    if month == 2:
        is_leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
        if day > (29 if is_leap else 28):
            return False
    return True


def parse_date(value: str) -> Tuple[Optional[int], Tuple[Tuple[int, int, int], ...]]:
    """Parse incorporation date into (year, tuple_of_valid_YMD_interpretations).

    Handles YYYY, YYYY-MM-DD, YYYY/MM/DD, DD/MM/YYYY, MM/DD/YYYY, DD-MM-YYYY,
    D Mon YYYY, and Month D YYYY without fabricating missing month/day parts.
    """
    s = clean_val(value)
    if not s or s == "0000-00-00":
        return None, ()

    if len(s) == 4 and s.isdigit():
        y = int(s)
        return (y, ()) if 1800 <= y <= 2100 else (None, ())

    if len(s) == 10 and s[4] in ("-", "/") and s[7] == s[4]:
        try:
            y, m, d = int(s[:4]), int(s[5:7]), int(s[8:10])
            if is_valid_ymd(y, m, d):
                return y, ((y, m, d),)
            return None, ()
        except ValueError:
            return None, ()

    if len(s) == 10 and s[2] in ("/", "-") and s[5] == s[2]:
        try:
            p1, p2, y = int(s[:2]), int(s[3:5]), int(s[6:10])
            res = []
            if is_valid_ymd(y, p2, p1):
                res.append((y, p2, p1))
            if p1 != p2 and is_valid_ymd(y, p1, p2):
                res.append((y, p1, p2))
            return (y, tuple(res)) if res else (None, ())
        except ValueError:
            return None, ()

    parts = s.replace(",", " ").split()
    if len(parts) == 3 and parts[2].isdigit():
        y = int(parts[2])
        if parts[0].isdigit():
            m = MONTHS.get(parts[1].lower())
            if m and is_valid_ymd(y, m, int(parts[0])):
                return y, ((y, m, int(parts[0])),)
        elif parts[1].isdigit():
            m = MONTHS.get(parts[0].lower())
            if m and is_valid_ymd(y, m, int(parts[1])):
                return y, ((y, m, int(parts[1])),)

    return None, ()


def jaro_winkler(s1: str, s2: str) -> float:
    """Compute Jaro-Winkler string similarity in [0.0, 1.0]."""
    if s1 == s2:
        return 1.0
    l1, l2 = len(s1), len(s2)
    if l1 == 0 or l2 == 0:
        return 0.0

    match_dist = max(l1, l2) // 2 - 1
    if match_dist < 0:
        match_dist = 0

    s1_matches = [False] * l1
    s2_matches = [False] * l2
    matches = 0

    for i in range(l1):
        start = i - match_dist
        if start < 0:
            start = 0
        end = i + match_dist + 1
        if end > l2:
            end = l2
        ch = s1[i]
        for j in range(start, end):
            if not s2_matches[j] and ch == s2[j]:
                s1_matches[i] = True
                s2_matches[j] = True
                matches += 1
                break

    if matches == 0:
        return 0.0

    transpositions = 0
    k = 0
    for i in range(l1):
        if s1_matches[i]:
            while not s2_matches[k]:
                k += 1
            if s1[i] != s2[k]:
                transpositions += 1
            k += 1

    jaro = (matches / l1 + matches / l2 + (matches - transpositions * 0.5) / matches) / 3.0
    prefix = 0
    limit = min(4, l1, l2)
    while prefix < limit and s1[prefix] == s2[prefix]:
        prefix += 1
    return jaro + 0.1 * prefix * (1.0 - jaro)


def canonical_legal(legal_toks: Sequence[str]) -> str:
    """Map trailing legal suffix tokens to a canonical legal-form group."""
    if not legal_toks:
        return ""
    s = set(legal_toks)
    if "private" in s or "pvt" in s or "p" in s:
        if "limited" in s or not (s - {"private", "pvt", "p"}):
            return "pvt_ltd"
    if "pte" in s:
        return "pte_ltd"
    if "co" in s and "limited" in s:
        return "co_ltd"
    if "limited" in s:
        return "ltd"
    if "corporation" in s:
        return "corp"
    if "incorporated" in s:
        return "inc"
    if "llc" in s:
        return "llc"
    if "plc" in s:
        return "plc"
    if "gmbh" in s:
        return "gmbh"
    if "ag" in s or "aktiengesellschaft" in s:
        return "ag"
    if "sarl" in s:
        return "sarl"
    if "sa" in s:
        return "sa"
    if "nv" in s:
        return "nv"
    if "bv" in s:
        return "bv"
    if "kk" in s or "kabushiki" in s or "kaisha" in s or "kabushik" in s or "k" in s:
        return "kk"
    if "ltda" in s:
        return "ltda"
    if "fze" in s:
        return "fze"
    return "_".join(legal_toks)


def normalize_address(addr_raw: str) -> str:
    """Normalize street address string and expand standard address abbreviations."""
    if not addr_raw:
        return ""
    cleaned = SPACE_RE.sub(" ", PUNCT_RE.sub(" ", addr_raw.lower())).strip()
    if not cleaned:
        return ""
    toks = [ADDR_ABBREVIATIONS.get(t, t) for t in cleaned.split()]
    return " ".join(toks)


def preprocess_record(row: Dict[str, str]) -> Dict[str, object]:
    """Normalize and cache all fields of a single company register record."""
    jur = clean_val(row["jurisdiction"]).upper()
    c_raw = clean_val(row["city"])
    a_raw = clean_val(row["address_line"])

    # Handle swapped city / address_line fields
    if c_raw and DIGIT_COMMA_RE.search(c_raw) and (not a_raw or not DIGIT_COMMA_RE.search(a_raw)):
        c_raw, a_raw = a_raw, c_raw

    # Infer missing city from trailing ', City' in address_line without fabricating
    if not c_raw and "," in a_raw:
        c_raw = a_raw.rsplit(",", 1)[1].strip()

    city = SPACE_RE.sub(" ", PUNCT_RE.sub(" ", c_raw.lower())).strip()
    city3 = city[:3] if city else ""
    addr = normalize_address(a_raw)
    has_addr_num = bool(addr and any(ch.isdigit() for ch in addr))

    year, dates = parse_date(row["incorporated"])
    ref_raw = clean_val(row["registry_ref"])
    ref_num = "".join(ch for ch in ref_raw if ch.isdigit()) if ref_raw else ""

    name_raw = clean_val(row["name"]).lower()
    name_raw = name_raw.replace("&", " and ").replace("o/s", " overseas ")
    name_clean = SPACE_RE.sub(" ", PUNCT_RE.sub(" ", name_raw)).replace("/", " ").strip()
    raw_toks = name_clean.split()

    toks: List[str] = []
    i = 0
    n = len(raw_toks)
    while i < n:
        tok = raw_toks[i]
        if tok in GLUED_LEGAL_TOKENS:
            toks.extend(GLUED_LEGAL_TOKENS[tok])
            i += 1
        elif len(tok) == 1 and i + 1 < n and len(raw_toks[i + 1]) == 1:
            j = i
            buf = []
            while j < n and len(raw_toks[j]) == 1:
                buf.append(raw_toks[j])
                j += 1
            toks.append("".join(buf))
            i = j
        else:
            toks.append(tok)
            i += 1

    toks = [NAME_ABBREVIATIONS.get(t, t) for t in toks]
    if toks and toks[-1] not in LEGAL_SINGLE_TOKENS and len(toks[-1]) >= 6:
        last_tok = toks[-1]
        for legal_target in LONG_LEGAL_TYPO_TARGETS:
            if abs(len(last_tok) - len(legal_target)) <= 1 and jaro_winkler(last_tok, legal_target) >= 0.90:
                toks[-1] = legal_target
                break

    core = list(toks)
    legal_toks: List[str] = []
    while core and (core[-1] in LEGAL_SINGLE_TOKENS or (len(core) > 1 and core[-1] in ("p", "k"))):
        legal_toks.append(core.pop())
    legal_toks.reverse()
    legal = canonical_legal(legal_toks)

    core_no_and = [t for t in core if t != "and"]
    return {
        "id": row["record_id"].strip(),
        "jur": jur,
        "eff_jur": jur,
        "city": city,
        "city3": city3,
        "addr": addr if has_addr_num else "",
        "year": year,
        "dates": frozenset(dates),
        "ref_num": ref_num,
        "core": core_no_and,
        "nospace": "".join(core_no_and),
        "full_nospace": "".join(t for t in toks if t != "and"),
        "legal": legal,
        "brand_freq": False,
    }


def load_register(path: Path) -> List[Dict[str, str]]:
    """Load and validate a company register CSV file."""
    if not path.is_file():
        raise FileNotFoundError(f"Input file not found: {path}")
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            raise ValueError(f"CSV file is empty or missing header: {path}")
        missing_cols = [c for c in REQUIRED_COLUMNS if c not in reader.fieldnames]
        if missing_cols:
            raise ValueError(f"Missing required columns {missing_cols} in {path}")
        rows = [row for row in reader if row.get("record_id", "").strip()]
    if not rows:
        raise ValueError(f"CSV file contains no data rows: {path}")
    return rows


def enrich_corpus_statistics(
    pa: List[Dict[str, object]],
    pb: List[Dict[str, object]],
) -> Tuple[Set[str], Dict[str, str]]:
    """Compute corpus-level frequent token set and unambiguous city->jurisdiction map."""
    total_records = len(pa) + len(pb)
    min_word_freq = max(3, total_records // 6500)
    min_city_count = max(3, total_records // 10000)

    tok_freq: Counter[str] = Counter()
    for rec in pa:
        for tok in rec["core"]:  # type: ignore[attr-defined]
            tok_freq[tok] += 1
    for rec in pb:
        for tok in rec["core"]:  # type: ignore[attr-defined]
            tok_freq[tok] += 1

    # Normalize rare typos of known abbreviations (e.g. 'phrama' -> 'pharmaceuticals')
    for rec in pa + pb:
        core: List[str] = rec["core"]  # type: ignore[assignment]
        new_core: List[str] = []
        changed = False
        for tok in core:
            if tok_freq[tok] < min_word_freq and tok not in ABBR_TYPO_TARGETS:
                mapped = None
                for ak, av in ABBR_TYPO_TARGETS.items():
                    if abs(len(tok) - len(ak)) <= 1 and jaro_winkler(tok, ak) >= 0.88:
                        mapped = av
                        break
                if mapped is not None:
                    new_core.append(mapped)
                    changed = True
                else:
                    new_core.append(tok)
            else:
                new_core.append(tok)
        if changed:
            rec["core"] = new_core
            rec["nospace"] = "".join(new_core)

    freq_words = {w for w, cnt in tok_freq.items() if cnt >= min_word_freq}

    city_jur_counts: Dict[str, Counter[str]] = defaultdict(Counter)
    for rec in pa + pb:
        city = rec["city"]  # type: ignore[assignment]
        jur = rec["jur"]  # type: ignore[assignment]
        if city and jur:
            city_jur_counts[city][jur] += 1

    city_to_jur: Dict[str, str] = {}
    for city, cnt in city_jur_counts.items():
        tot = sum(cnt.values())
        top_jur, top_n = cnt.most_common(1)[0]
        if tot >= min_city_count and top_n / tot >= 0.99:
            city_to_jur[city] = top_jur

    for rec in pa + pb:
        if not rec["eff_jur"] and rec["city"]:
            rec["eff_jur"] = city_to_jur.get(rec["city"], "")  # type: ignore[arg-type]
        core_list: List[str] = rec["core"]  # type: ignore[assignment]
        rec["brand_freq"] = bool(core_list and core_list[0] in freq_words)

    return freq_words, city_to_jur


def build_indexes(pb: Sequence[Dict[str, object]]) -> Dict[str, Dict]:
    """Build multi-strategy inverted indexes over Register B."""
    idx_ref: Dict[str, List[int]] = defaultdict(list)
    idx_addr: Dict[str, List[int]] = defaultdict(list)
    idx_jur_date: Dict[Tuple[str, Tuple[int, int, int]], List[int]] = defaultdict(list)
    idx_city_date: Dict[Tuple[str, Tuple[int, int, int]], List[int]] = defaultdict(list)
    idx_nospace: Dict[str, List[int]] = defaultdict(list)
    idx_full_nospace: Dict[str, List[int]] = defaultdict(list)
    idx_brand_tok: Dict[Tuple[str, str], List[int]] = defaultdict(list)
    idx_brand4_tok4_jur: Dict[Tuple[str, str, str], List[int]] = defaultdict(list)
    idx_brand5_city3: Dict[Tuple[str, str], List[int]] = defaultdict(list)
    idx_brand_jur: Dict[Tuple[str, str], List[int]] = defaultdict(list)
    idx_tail2_jur: Dict[Tuple[str, str, str], List[int]] = defaultdict(list)

    for j, r in enumerate(pb):
        if r["ref_num"]:
            idx_ref[r["ref_num"]].append(j)  # type: ignore[index]
        if r["addr"]:
            idx_addr[r["addr"]].append(j)  # type: ignore[index]
        ej: str = r["eff_jur"]  # type: ignore[assignment]
        for d in r["dates"]:  # type: ignore[attr-defined]
            if ej:
                idx_jur_date[(ej, d)].append(j)
            if r["city3"]:
                idx_city_date[(r["city3"], d)].append(j)  # type: ignore[index]
        if r["nospace"]:
            idx_nospace[r["nospace"]].append(j)  # type: ignore[index]
        if r["full_nospace"]:
            idx_full_nospace[r["full_nospace"]].append(j)  # type: ignore[index]

        core: List[str] = r["core"]  # type: ignore[assignment]
        if core:
            b0 = core[0]
            b4 = b0[:4]
            b5 = b0[:5]
            for tok in core[1:]:
                idx_brand_tok[(b0, tok)].append(j)
                idx_brand4_tok4_jur[(b4, tok[:4], ej)].append(j)
            if r["city3"]:
                idx_brand5_city3[(b5, r["city3"])].append(j)  # type: ignore[index]
            idx_brand_jur[(b0, ej)].append(j)
            if len(core) >= 2:
                idx_tail2_jur[(core[-2][:4], core[-1][:4], ej)].append(j)

    return {
        "ref": idx_ref,
        "addr": idx_addr,
        "jur_date": idx_jur_date,
        "city_date": idx_city_date,
        "nospace": idx_nospace,
        "full_nospace": idx_full_nospace,
        "brand_tok": idx_brand_tok,
        "brand4_tok4_jur": idx_brand4_tok4_jur,
        "brand5_city3": idx_brand5_city3,
        "brand_jur": idx_brand_jur,
        "tail2_jur": idx_tail2_jur,
    }


def generate_candidates(ra: Dict[str, object], indexes: Dict[str, Dict]) -> Set[int]:
    """Retrieve deduplicated Register B candidate indices for one Register A record."""
    s: Set[int] = set()
    if ra["ref_num"]:
        s.update(indexes["ref"].get(ra["ref_num"], ()))
    if ra["addr"]:
        s.update(indexes["addr"].get(ra["addr"], ()))

    ej: str = ra["eff_jur"]  # type: ignore[assignment]
    city3: str = ra["city3"]  # type: ignore[assignment]
    for d in ra["dates"]:  # type: ignore[attr-defined]
        if ej:
            s.update(indexes["jur_date"].get((ej, d), ()))
        if city3:
            s.update(indexes["city_date"].get((city3, d), ()))

    if ra["nospace"]:
        s.update(indexes["nospace"].get(ra["nospace"], ()))
    if ra["full_nospace"]:
        s.update(indexes["full_nospace"].get(ra["full_nospace"], ()))

    core: List[str] = ra["core"]  # type: ignore[assignment]
    if core:
        b0 = core[0]
        b4 = b0[:4]
        b5 = b0[:5]
        idx_bt = indexes["brand_tok"]
        idx_b4t4 = indexes["brand4_tok4_jur"]
        for tok in core[1:]:
            s.update(idx_bt.get((b0, tok), ()))
            if ej:
                s.update(idx_b4t4.get((b4, tok[:4], ej), ()))
                s.update(idx_b4t4.get((b4, tok[:4], ""), ()))
        if city3:
            s.update(indexes["brand5_city3"].get((b5, city3), ()))
        if ej:
            idx_bj = indexes["brand_jur"]
            s.update(idx_bj.get((b0, ej), ()))
            s.update(idx_bj.get((b0, ""), ()))
            if len(core) >= 2:
                idx_t2 = indexes["tail2_jur"]
                t2, t1 = core[-2][:4], core[-1][:4]
                s.update(idx_t2.get((t2, t1, ej), ()))
                s.update(idx_t2.get((t2, t1, ""), ()))
    return s


def city_relation(ca: str, cb: str) -> int:
    """Return 0 if missing, 2 if exact, 1 if abbreviation/fuzzy, -1 if mismatch."""
    if not ca or not cb:
        return 0
    if ca == cb:
        return 2
    if (len(ca) == 3 and cb.startswith(ca)) or (len(cb) == 3 and ca.startswith(cb)):
        return 1
    if abs(len(ca) - len(cb)) <= 2 and jaro_winkler(ca, cb) >= 0.90:
        return 1
    return -1


def date_relation(
    ya: Optional[int],
    dta: Iterable[Tuple[int, int, int]],
    yb: Optional[int],
    dtb: Iterable[Tuple[int, int, int]],
) -> int:
    """Return 0 if missing, 2 if exact date match, 1 if year-only match, -1 if mismatch."""
    if ya is None or yb is None:
        return 0
    if ya != yb:
        return -1
    if dta and dtb:
        return 2 if (set(dta) & set(dtb)) else -1
    return 1


def legal_relation(la: str, lb: str) -> int:
    """Return 0 if missing, 2 if exact, 1 if compatible Ltd variant, -1 if mismatch."""
    if not la or not lb:
        return 0
    if la == lb:
        return 2
    if {la, lb} in ({"pvt_ltd", "ltd"}, {"pte_ltd", "ltd"}, {"co_ltd", "ltd"}):
        return 1
    return -1


def is_typo_or_abbr(
    t1: str,
    t2: str,
    freq_words: Set[str],
    allow_short_prefix: bool = False,
) -> bool:
    """Check whether two tokens match via identity, singular/plural, prefix, or typo."""
    if t1 == t2:
        return True
    if min(len(t1), len(t2)) >= 3 and (t1 + "s" == t2 or t2 + "s" == t1):
        return True
    min_pref = 3 if allow_short_prefix else 4
    if abs(len(t1) - len(t2)) > 3:
        short, long = (t1, t2) if len(t1) < len(t2) else (t2, t1)
        return len(short) >= min_pref and long.startswith(short)
    if t1 in freq_words and t2 in freq_words:
        if allow_short_prefix:
            short, long = (t1, t2) if len(t1) < len(t2) else (t2, t1)
            return len(short) >= min_pref and long.startswith(short)
        return False
    return jaro_winkler(t1, t2) >= 0.87


def is_prefix_truncation(ca: Sequence[str], cb: Sequence[str], freq_words: Set[str]) -> bool:
    """True when the shorter token sequence is a clean prefix of the longer sequence."""
    short, long = (ca, cb) if len(ca) <= len(cb) else (cb, ca)
    n = len(short)
    if n == 0:
        return False
    for k in range(n):
        if not is_typo_or_abbr(
            short[k],
            long[k],
            freq_words,
            allow_short_prefix=(k == n - 1 and n >= 2),
        ):
            return False
    return True


def score_pair(ra: Dict[str, object], rb: Dict[str, object], freq_words: Set[str]) -> float:
    """Compute multi-field similarity score in [-1.0, 1.0]; negative means hard contradiction."""
    ja: str = ra["eff_jur"]  # type: ignore[assignment]
    jb: str = rb["eff_jur"]  # type: ignore[assignment]
    if ja and jb and ja != jb:
        return -1.0

    ya: Optional[int] = ra["year"]  # type: ignore[assignment]
    yb: Optional[int] = rb["year"]  # type: ignore[assignment]
    if ya is not None and yb is not None and ya != yb:
        return -1.0

    ref_a: str = ra["ref_num"]  # type: ignore[assignment]
    ref_b: str = rb["ref_num"]  # type: ignore[assignment]
    ref_mismatch = bool(ref_a and ref_b and ref_a != ref_b)

    crel = city_relation(ra["city"], rb["city"])  # type: ignore[arg-type]
    if crel == -1:
        return -1.0

    drel = date_relation(ya, ra["dates"], yb, rb["dates"])  # type: ignore[arg-type]
    if drel == -1:
        return -1.0

    addr_a: str = ra["addr"]  # type: ignore[assignment]
    addr_b: str = rb["addr"]  # type: ignore[assignment]
    addr_mismatch = False
    if addr_a and addr_b:
        if addr_a != addr_b:
            addr_mismatch = True
            addr_match = False
        else:
            addr_match = True
    else:
        addr_match = False

    if ref_a and ref_b and ref_a == ref_b and len(ref_a) >= 6 and not addr_mismatch:
        return 0.99
    if addr_match and drel == 2 and not ref_mismatch:
        return 0.97

    nsa: str = ra["nospace"]  # type: ignore[assignment]
    nsb: str = rb["nospace"]  # type: ignore[assignment]
    if not nsa or not nsb:
        return 0.0

    lrel = legal_relation(ra["legal"], rb["legal"])  # type: ignore[arg-type]
    ca: List[str] = ra["core"]  # type: ignore[assignment]
    cb: List[str] = rb["core"]  # type: ignore[assignment]

    if nsa == nsb or ra["full_nospace"] == rb["full_nospace"]:
        name_sim = 1.0
        conflict_words = 0
        exact_core = True
    else:
        exact_core = False
        if not addr_match:
            if lrel == -1:
                return 0.0
            c0a, c0b = ca[0], cb[0]
            if c0a != c0b:
                if ra["brand_freq"] and rb["brand_freq"]:
                    if not (c0a.startswith(c0b) or c0b.startswith(c0a)):
                        return 0.0
                elif c0a[0] != c0b[0] and (len(c0a) < 2 or len(c0b) < 2 or c0a[1] != c0b[0]):
                    return 0.0

        jw_ns = jaro_winkler(nsa, nsb)
        prefix_trunc = is_prefix_truncation(ca, cb, freq_words)
        if jw_ns < 0.68 and not addr_match and not prefix_trunc:
            return 0.0

        used_a = [False] * len(ca)
        used_b = [False] * len(cb)
        for ia, ta in enumerate(ca):
            for ib, tb in enumerate(cb):
                if not used_b[ib] and ta == tb:
                    used_a[ia] = True
                    used_b[ib] = True
                    break
        for ia, ta in enumerate(ca):
            if used_a[ia]:
                continue
            for ib, tb in enumerate(cb):
                if not used_b[ib] and is_typo_or_abbr(
                    ta,
                    tb,
                    freq_words,
                    allow_short_prefix=(prefix_trunc and (ia == len(ca) - 1 or ib == len(cb) - 1)),
                ):
                    used_a[ia] = True
                    used_b[ib] = True
                    break

        rem_a = [ca[ia] for ia in range(len(ca)) if not used_a[ia]]
        rem_b = [cb[ib] for ib in range(len(cb)) if not used_b[ib]]
        conflict_words = 0
        if rem_a and rem_b:
            if (len(rem_a) != len(rem_b) or len(rem_a) > 1) and jaro_winkler("".join(rem_a), "".join(rem_b)) >= 0.88:
                conflict_words = 0
            else:
                conflict_words = min(len(rem_a), len(rem_b))
        elif (rem_a or rem_b) and not prefix_trunc:
            rem = rem_a or rem_b
            if any(w in freq_words for w in rem):
                conflict_words = 1

        tok_sim = (2.0 * sum(used_a)) / (len(ca) + len(cb)) if (ca and cb) else 0.0
        name_sim = 0.55 * jw_ns + 0.45 * tok_sim
        if prefix_trunc:
            short_len = min(len(ca), len(cb))
            if short_len >= 2 or (short_len == 1 and (addr_match or drel == 2)):
                name_sim = max(name_sim, 0.88)

    if conflict_words > 0 and not addr_match:
        return 0.0

    if lrel == -1 and not addr_match and not exact_core:
        return 0.0

    score = 0.72 * name_sim
    if name_sim >= 0.96 and len(ca) >= 2 and len(cb) >= 2 and lrel >= 0:
        score += 0.04

    if ra["jur"] and rb["jur"] and ra["jur"] == rb["jur"]:
        score += 0.06
    elif ja and jb and ja == jb:
        score += 0.04

    if crel == 2:
        score += 0.07
    elif crel == 1:
        score += 0.05

    if drel == 2:
        score += 0.12
    elif drel == 1:
        score += 0.05

    if addr_match:
        score += 0.15
    elif addr_mismatch:
        score -= 0.20

    if ref_mismatch:
        score -= 0.20

    if lrel == 2:
        score += 0.03
    elif lrel == 1:
        score += 0.01
    elif lrel == -1:
        score -= 0.08

    return score


def run_validation(
    sample_key_path: Path,
    pa: Sequence[Dict[str, object]],
    pb: Sequence[Dict[str, object]],
    cand_map: Dict[str, Set[int]],
    pred_map: Dict[str, Set[str]],
    score_cache: Dict[str, List[Tuple[str, float]]],
) -> None:
    """Evaluate exact matching pairs, candidate recall, held-out split, and 5-fold CV."""
    if not sample_key_path.is_file():
        raise FileNotFoundError(f"Sample key file not found: {sample_key_path}")

    a_to_bs: Dict[str, Set[str]] = defaultdict(set)
    with open(sample_key_path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            aid = row["a_record_id"].strip()
            bid = row["b_record_id"].strip()
            if bid:
                a_to_bs[aid].add(bid)
            else:
                a_to_bs.setdefault(aid, set())

    b_id_to_idx = {r["id"]: j for j, r in enumerate(pb)}
    total_pos = sum(len(bs) for bs in a_to_bs.values())
    cand_hits = 0
    for aid, bs in a_to_bs.items():
        cset = cand_map.get(aid, set())
        for bid in bs:
            if b_id_to_idx.get(bid, -1) in cset:
                cand_hits += 1

    def metrics_for(a_ids: Iterable[str], preds_by_a: Dict[str, Set[str]]) -> Tuple[int, int, int, float, float, float]:
        tp = fp = fn = 0
        for aid in a_ids:
            true_bs = a_to_bs[aid]
            preds = preds_by_a.get(aid, set())
            tp += len(preds & true_bs)
            fp += len(preds - true_bs)
            fn += len(true_bs - preds)
        p = tp / (tp + fp) if (tp + fp) else 0.0
        r = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2.0 * p * r / (p + r) if (p + r) else 0.0
        return tp, fp, fn, p, r, f1

    all_a_ids = sorted(a_to_bs.keys())
    dev_ids = {aid for aid in all_a_ids if int(hashlib.md5(aid.encode()).hexdigest(), 16) % 5 < 3}
    held_ids = set(all_a_ids) - dev_ids

    tp, fp, fn, p, r, f1 = metrics_for(all_a_ids, pred_map)
    print("\n=== VALIDATION AGAINST SAMPLE KEY ===")
    print(f"Sampled A records: {len(all_a_ids):,} | Ground-truth positive pairs: {total_pos:,}")
    print(f"Candidate recall: {cand_hits}/{total_pos} ({cand_hits / total_pos * 100:.2f}%)")
    print(f"Overall sample (th={MATCH_THRESHOLD:.2f}): TP={tp} FP={fp} FN={fn} | P={p:.4f} R={r:.4f} F1={f1:.4f}")

    dtp, dfp, dfn, dp, dr, df1 = metrics_for(dev_ids, pred_map)
    htp, hfp, hfn, hp, hr, hf1 = metrics_for(held_ids, pred_map)
    print(f"Dev split (n={len(dev_ids)} A-IDs): TP={dtp} FP={dfp} FN={dfn} | P={dp:.4f} R={dr:.4f} F1={df1:.4f}")
    print(f"Held-out split (n={len(held_ids)} A-IDs): TP={htp} FP={hfp} FN={hfn} | P={hp:.4f} R={hr:.4f} F1={hf1:.4f}")

    folds: List[List[str]] = [[] for _ in range(5)]
    for aid in all_a_ids:
        folds[int(hashlib.md5(aid.encode()).hexdigest(), 16) % 5].append(aid)

    cv_tp = cv_fp = cv_fn = 0
    cand_ths = (0.70, 0.72, 0.73, 0.74, 0.75, 0.76, 0.77, 0.78)
    for f_idx in range(5):
        val_set = set(folds[f_idx])
        tr_set = set(all_a_ids) - val_set

        def eval_th(th: float, ids: Set[str]) -> float:
            pm = {aid: {bid for bid, sc in score_cache.get(aid, ()) if sc >= th} for aid in ids}
            return metrics_for(ids, pm)[5]

        best_th = max(cand_ths, key=lambda th: (eval_th(th, tr_set), th))
        pm_val = {aid: {bid for bid, sc in score_cache.get(aid, ()) if sc >= best_th} for aid in val_set}
        ftp, ffp, ffn, fp_val, fr_val, ff1_val = metrics_for(val_set, pm_val)
        cv_tp += ftp
        cv_fp += ffp
        cv_fn += ffn
        print(f"  CV Fold {f_idx} (tuned_th={best_th:.2f}): TP={ftp} FP={ffp} FN={ffn} | P={fp_val:.4f} R={fr_val:.4f} F1={ff1_val:.4f}")

    cv_p = cv_tp / (cv_tp + cv_fp) if (cv_tp + cv_fp) else 0.0
    cv_r = cv_tp / (cv_tp + cv_fn) if (cv_tp + cv_fn) else 0.0
    cv_f1 = 2.0 * cv_p * cv_r / (cv_p + cv_r) if (cv_p + cv_r) else 0.0
    print(f"5-fold out-of-fold total: TP={cv_tp} FP={cv_fp} FN={cv_fn} | P={cv_p:.4f} R={cv_r:.4f} F1={cv_f1:.4f}")


def reconcile(
    reg_a_path: Path,
    reg_b_path: Path,
    out_path: Path,
    validate_path: Optional[Path] = None,
) -> None:
    """Execute end-to-end entity resolution and write predicted pairs to out_path."""
    t_start = time.perf_counter()

    t0 = time.perf_counter()
    rows_a = load_register(reg_a_path)
    rows_b = load_register(reg_b_path)
    t_load = time.perf_counter() - t0

    t0 = time.perf_counter()
    pa = [preprocess_record(r) for r in rows_a]
    pb = [preprocess_record(r) for r in rows_b]
    freq_words, _ = enrich_corpus_statistics(pa, pb)
    t_prep = time.perf_counter() - t0

    t0 = time.perf_counter()
    indexes = build_indexes(pb)
    t_idx = time.perf_counter() - t0

    t_block = 0.0
    t_score = 0.0
    t_class = 0.0
    total_candidates = 0
    matches: List[Tuple[str, str]] = []
    seen_pairs: Set[Tuple[str, str]] = set()

    # Optional caches populated only when --validate is requested
    cand_map: Dict[str, Set[int]] = {}
    pred_map: Dict[str, Set[str]] = defaultdict(set)
    score_cache: Dict[str, List[Tuple[str, float]]] = {}

    for ra in pa:
        aid: str = ra["id"]  # type: ignore[assignment]

        tb0 = time.perf_counter()
        cands = generate_candidates(ra, indexes)
        t_block += time.perf_counter() - tb0
        total_candidates += len(cands)

        if validate_path is not None:
            cand_map[aid] = cands

        ts0 = time.perf_counter()
        scored_a: List[Tuple[str, float]] = []
        for j in cands:
            sc = score_pair(ra, pb[j], freq_words)
            if validate_path is not None and sc >= 0.65:
                scored_a.append((pb[j]["id"], sc))  # type: ignore[arg-type]
            if sc >= MATCH_THRESHOLD:
                bid: str = pb[j]["id"]  # type: ignore[assignment]
                pair = (aid, bid)
                if pair not in seen_pairs:
                    seen_pairs.add(pair)
                    matches.append(pair)
                    if validate_path is not None:
                        pred_map[aid].add(bid)
        t_score += time.perf_counter() - ts0

        if validate_path is not None and scored_a:
            score_cache[aid] = scored_a

    matches.sort()
    t0 = time.perf_counter()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerows(matches)
    t_write = time.perf_counter() - t0

    t_total = time.perf_counter() - t_start
    print(f"Records A: {len(pa):,} | Records B: {len(pb):,}")
    print(f"Candidates generated: {total_candidates:,} (avg {total_candidates / len(pa):.2f}/record)")
    print(f"Predicted matches: {len(matches):,}")
    print(
        "Timings (s): "
        f"load={t_load:.2f}, preprocess={t_prep:.2f}, index={t_idx:.2f}, "
        f"block={t_block:.2f}, score+classify={t_score + t_class:.2f}, "
        f"write={t_write:.2f}, total={t_total:.2f}"
    )

    if validate_path is not None:
        run_validation(validate_path, pa, pb, cand_map, pred_map, score_cache)


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Reconcile matching company records between two CSV registers."
    )
    parser.add_argument("register_a", type=Path, help="Path to register_a.csv")
    parser.add_argument("register_b", type=Path, help="Path to register_b.csv")
    parser.add_argument("matches", type=Path, help="Output path for matches.csv")
    parser.add_argument(
        "--validate",
        type=Path,
        default=None,
        help="Optional labelled sample_key.csv for offline validation metrics only",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        args = parse_args(sys.argv[1:] if argv is None else argv)
        reconcile(args.register_a, args.register_b, args.matches, args.validate)
        return 0
    except (FileNotFoundError, ValueError, csv.Error, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
