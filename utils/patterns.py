import random

PATTERNS = [
    # Ends with
    {"display": "ends with: -ation", "type": "endswith", "value": "ation", "word_count": 2000, "difficulty": "easy"},
    {"display": "ends with: -ness",  "type": "endswith", "value": "ness",  "word_count": 1500, "difficulty": "easy"},
    {"display": "ends with: -ment",  "type": "endswith", "value": "ment",  "word_count": 1200, "difficulty": "easy"},
    {"display": "ends with: -ful",   "type": "endswith", "value": "ful",   "word_count": 900,  "difficulty": "easy"},
    {"display": "ends with: -less",  "type": "endswith", "value": "less",  "word_count": 900,  "difficulty": "easy"},
    {"display": "ends with: -tion",  "type": "endswith", "value": "tion",  "word_count": 2500, "difficulty": "easy"},
    {"display": "ends with: -ing",   "type": "endswith", "value": "ing",   "word_count": 3000, "difficulty": "easy"},
    {"display": "ends with: -ology", "type": "endswith", "value": "ology", "word_count": 300,  "difficulty": "hard"},
    {"display": "ends with: -ism",   "type": "endswith", "value": "ism",   "word_count": 500,  "difficulty": "medium"},
    {"display": "ends with: -ist",   "type": "endswith", "value": "ist",   "word_count": 600,  "difficulty": "medium"},
    # Starts with
    {"display": "starts with: un-",  "type": "startswith", "value": "un",   "word_count": 800,  "difficulty": "medium"},
    {"display": "starts with: pre-", "type": "startswith", "value": "pre",  "word_count": 700,  "difficulty": "medium"},
    {"display": "starts with: over-","type": "startswith", "value": "over", "word_count": 500,  "difficulty": "medium"},
    {"display": "starts with: out-", "type": "startswith", "value": "out",  "word_count": 400,  "difficulty": "medium"},
    {"display": "starts with: re-",  "type": "startswith", "value": "re",   "word_count": 1000, "difficulty": "easy"},
    {"display": "Custom…",           "type": "custom",     "value": None,   "word_count": None, "difficulty": None},
]

CURATED = [p for p in PATTERNS if p["type"] != "custom"]

DIFFICULTY_WEIGHTS = {"easy": 3, "medium": 2, "hard": 1}


def recommend_pattern() -> dict:
    pool = []
    for p in CURATED:
        weight = DIFFICULTY_WEIGHTS.get(p["difficulty"], 1)
        pool.extend([p] * weight)
    return random.choice(pool)


def get_select_options():
    """Returns list of (label, value_index) for building a Discord SelectMenu."""
    return [(p["display"], str(i)) for i, p in enumerate(PATTERNS)]
