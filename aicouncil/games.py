"""Arena games — brains compete head-to-head on scoreable challenges.

Three game types in v1:

  - **riddle**: curated lateral-thinking puzzles. Scoring: fuzzy match
    against a canonical answer set, plus a speed bonus.
  - **speed_math**: procedurally generated arithmetic / sequence puzzles.
    Scoring: exact match on the numeric answer, speed-ranked.
  - **trivia**: curated knowledge questions with a single expected answer.
    Scoring: substring match (case-insensitive), speed-ranked.

Adding a new game type = add a generator + a scorer. The orchestrator
in `server.run_arena_round` is generic.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field


# ---------------------------------------------------------------------------
# Challenge type
# ---------------------------------------------------------------------------
@dataclass
class Challenge:
    id: str
    game_type: str            # "riddle" | "speed_math" | "trivia"
    prompt: str               # shown to the brains
    expected: list[str]       # accepted canonical answers (case-insensitive)
    difficulty: str = "medium"  # "easy" | "medium" | "hard"
    explanation: str = ""     # shown to user after scoring
    answer_format: str = ""   # instructional hint sent to brains
    extra: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Riddles (curated)
# ---------------------------------------------------------------------------
RIDDLES: list[dict] = [
    {"prompt": "I have cities but no houses, mountains but no trees, water but no fish. What am I?",
     "expected": ["map", "a map"],
     "difficulty": "easy"},
    {"prompt": "The more you take, the more you leave behind. What am I?",
     "expected": ["footsteps", "steps", "footprints"],
     "difficulty": "easy"},
    {"prompt": "What gets wetter the more it dries?",
     "expected": ["towel", "a towel"],
     "difficulty": "easy"},
    {"prompt": "I speak without a mouth and hear without ears. I have nobody, but come alive with the wind. What am I?",
     "expected": ["echo", "an echo"],
     "difficulty": "medium"},
    {"prompt": "Forward I am heavy, but backward I am not. What am I?",
     "expected": ["ton", "the word ton"],
     "difficulty": "medium"},
    {"prompt": "What has keys but can't open locks, space but no room, and you can enter but not go inside?",
     "expected": ["keyboard", "a keyboard"],
     "difficulty": "easy"},
    {"prompt": "I am not alive, but I grow; I don't have lungs, but I need air; I don't have a mouth, but water kills me. What am I?",
     "expected": ["fire", "a fire"],
     "difficulty": "medium"},
    {"prompt": "What can travel around the world while staying in a corner?",
     "expected": ["stamp", "a stamp", "postage stamp"],
     "difficulty": "easy"},
    {"prompt": "The person who makes it doesn't want it. The person who buys it doesn't use it. The person who uses it doesn't see it. What is it?",
     "expected": ["coffin", "a coffin"],
     "difficulty": "hard"},
    {"prompt": "What is so fragile that saying its name breaks it?",
     "expected": ["silence"],
     "difficulty": "medium"},
    {"prompt": "What has hands but cannot clap?",
     "expected": ["clock", "a clock"],
     "difficulty": "easy"},
    {"prompt": "I'm tall when I'm young, and I'm short when I'm old. What am I?",
     "expected": ["candle", "a candle"],
     "difficulty": "easy"},
    {"prompt": "What word becomes shorter when you add two letters to it?",
     "expected": ["short"],
     "difficulty": "hard"},
    {"prompt": "What can you break, even if you never pick it up or touch it?",
     "expected": ["promise", "a promise"],
     "difficulty": "medium"},
    {"prompt": "What has many keys but can't open a single lock?",
     "expected": ["piano", "a piano"],
     "difficulty": "easy"},
]


# ---------------------------------------------------------------------------
# Trivia (curated, factual)
# ---------------------------------------------------------------------------
TRIVIA: list[dict] = [
    {"prompt": "What is the only planet in our solar system that rotates clockwise (when viewed from above its north pole)?",
     "expected": ["venus"],
     "difficulty": "medium"},
    {"prompt": "What is the chemical symbol for gold?",
     "expected": ["au"],
     "difficulty": "easy"},
    {"prompt": "Who wrote the novel 'One Hundred Years of Solitude'?",
     "expected": ["gabriel garcia marquez", "garcia marquez", "marquez"],
     "difficulty": "medium"},
    {"prompt": "What is the smallest country in the world by area?",
     "expected": ["vatican city", "vatican", "the vatican"],
     "difficulty": "easy"},
    {"prompt": "In which year did the Berlin Wall fall?",
     "expected": ["1989"],
     "difficulty": "easy"},
    {"prompt": "What is the only mammal capable of true sustained flight?",
     "expected": ["bat", "bats", "the bat"],
     "difficulty": "easy"},
    {"prompt": "What is the deepest known point in Earth's oceans called?",
     "expected": ["mariana trench", "challenger deep", "the mariana trench"],
     "difficulty": "medium"},
    {"prompt": "Who composed 'The Four Seasons' (Le quattro stagioni)?",
     "expected": ["antonio vivaldi", "vivaldi"],
     "difficulty": "medium"},
    {"prompt": "What is the largest organ in the human body?",
     "expected": ["skin", "the skin"],
     "difficulty": "easy"},
    {"prompt": "What does CPU stand for?",
     "expected": ["central processing unit"],
     "difficulty": "easy"},
    {"prompt": "Which programming language was created by Guido van Rossum and released in 1991?",
     "expected": ["python"],
     "difficulty": "easy"},
    {"prompt": "What is the capital of Mongolia?",
     "expected": ["ulaanbaatar", "ulan bator", "ulaan baatar"],
     "difficulty": "hard"},
    {"prompt": "In computing, what does 'HTTP' stand for?",
     "expected": ["hypertext transfer protocol"],
     "difficulty": "medium"},
    {"prompt": "What is the largest desert in the world by area (including polar deserts)?",
     "expected": ["antarctica", "antarctic desert", "the antarctic"],
     "difficulty": "hard"},
    {"prompt": "Who painted 'The Persistence of Memory' (the famous melting clocks painting)?",
     "expected": ["salvador dali", "dali"],
     "difficulty": "medium"},
    {"prompt": "What is the speed of light in vacuum, in kilometers per second (rounded to nearest thousand)?",
     "expected": ["300000", "300,000", "3 x 10^5"],
     "difficulty": "medium"},
    {"prompt": "What is the only number whose name in English has the same letters as its value?",
     "expected": ["four"],
     "difficulty": "hard"},
    {"prompt": "What does the acronym 'LASER' originally stand for?",
     "expected": ["light amplification by stimulated emission of radiation"],
     "difficulty": "hard"},
    {"prompt": "Which empire built Machu Picchu?",
     "expected": ["inca", "incan", "inca empire"],
     "difficulty": "medium"},
    {"prompt": "What is the most spoken language in the world by number of native speakers?",
     "expected": ["mandarin chinese", "mandarin", "chinese"],
     "difficulty": "medium"},
]


# ---------------------------------------------------------------------------
# Speed math (procedurally generated)
# ---------------------------------------------------------------------------
def _random_math(difficulty: str) -> tuple[str, int]:
    """Return (prompt_string, expected_integer)."""
    if difficulty == "easy":
        a, b = random.randint(10, 99), random.randint(10, 99)
        op = random.choice(["+", "-"])
        if op == "+":
            return f"{a} + {b}", a + b
        return f"{a} - {b}", a - b
    if difficulty == "medium":
        a = random.randint(11, 49)
        b = random.randint(2, 12)
        c = random.randint(10, 99)
        return f"({a} × {b}) + {c}", (a * b) + c
    # hard: 4-step
    a = random.randint(11, 49)
    b = random.randint(2, 12)
    c = random.randint(10, 99)
    d = random.randint(2, 9)
    # ((a*b) + c - d) * 2
    return f"((({a} × {b}) + {c}) − {d}) × 2", (((a * b) + c) - d) * 2


def _next_in_sequence(difficulty: str) -> tuple[str, int]:
    """Return (prompt, expected)."""
    pattern = random.choice(["arithmetic", "geometric", "fibonacci", "squares"])
    if pattern == "arithmetic":
        start = random.randint(1, 20)
        step = random.randint(2, 9)
        seq = [start + step * i for i in range(5)]
        nxt = start + step * 5
        return f"What is the next number in this sequence? {seq[0]}, {seq[1]}, {seq[2]}, {seq[3]}, {seq[4]}, ?", nxt
    if pattern == "geometric":
        start = random.randint(2, 5)
        ratio = random.choice([2, 3])
        seq = [start * (ratio ** i) for i in range(5)]
        nxt = start * (ratio ** 5)
        return f"What is the next number in this sequence? {seq[0]}, {seq[1]}, {seq[2]}, {seq[3]}, {seq[4]}, ?", nxt
    if pattern == "fibonacci":
        a, b = random.randint(1, 5), random.randint(1, 5)
        seq = [a, b]
        for _ in range(4):
            seq.append(seq[-1] + seq[-2])
        return (f"What is the next number in this sequence? "
                f"{seq[0]}, {seq[1]}, {seq[2]}, {seq[3]}, {seq[4]}, {seq[5]}, ?",
                seq[-1] + seq[-2])
    # squares
    start = random.randint(2, 7)
    seq = [(start + i) ** 2 for i in range(5)]
    return f"What is the next number in this sequence? {seq[0]}, {seq[1]}, {seq[2]}, {seq[3]}, {seq[4]}, ?", (start + 5) ** 2


# ---------------------------------------------------------------------------
# Challenge factories
# ---------------------------------------------------------------------------
def new_riddle(difficulty: str | None = None) -> Challenge:
    pool = RIDDLES
    if difficulty:
        pool = [r for r in RIDDLES if r["difficulty"] == difficulty] or RIDDLES
    r = random.choice(pool)
    return Challenge(
        id=f"riddle_{abs(hash(r['prompt'])) % 1_000_000}",
        game_type="riddle",
        prompt=r["prompt"],
        expected=[a.lower() for a in r["expected"]],
        difficulty=r["difficulty"],
        answer_format="Answer in 1-5 words. No explanation, no preamble. Just the answer.",
    )


def new_trivia(difficulty: str | None = None) -> Challenge:
    pool = TRIVIA
    if difficulty:
        pool = [t for t in TRIVIA if t["difficulty"] == difficulty] or TRIVIA
    t = random.choice(pool)
    return Challenge(
        id=f"trivia_{abs(hash(t['prompt'])) % 1_000_000}",
        game_type="trivia",
        prompt=t["prompt"],
        expected=[a.lower() for a in t["expected"]],
        difficulty=t["difficulty"],
        answer_format="Answer in 1-5 words. No explanation, no preamble. Just the answer.",
    )


def new_speed_math(difficulty: str = "medium") -> Challenge:
    if difficulty not in ("easy", "medium", "hard"):
        difficulty = "medium"
    # half the time: arithmetic; half: sequence
    if random.random() < 0.5:
        prompt, expected = _random_math(difficulty)
        prompt_full = f"Compute: {prompt}"
    else:
        prompt_full, expected = _next_in_sequence(difficulty)
    return Challenge(
        id=f"math_{abs(hash(prompt_full)) % 1_000_000}",
        game_type="speed_math",
        prompt=prompt_full,
        expected=[str(expected)],
        difficulty=difficulty,
        answer_format="Reply with ONLY the integer answer. No commas, no units, no explanation.",
    )


GAMES: dict[str, dict] = {
    "riddle": {
        "label": "Riddle",
        "description": "Lateral-thinking puzzles. First brain to nail the canonical answer wins.",
        "factory": new_riddle,
    },
    "trivia": {
        "label": "Trivia",
        "description": "Curated knowledge questions. Single canonical answer.",
        "factory": new_trivia,
    },
    "speed_math": {
        "label": "Speed Math",
        "description": "Generated arithmetic and sequence puzzles. Fastest exact answer wins.",
        "factory": new_speed_math,
    },
}


def list_games() -> list[dict]:
    return [
        {"id": k, "label": v["label"], "description": v["description"]}
        for k, v in GAMES.items()
    ]


def new_challenge(game_type: str, difficulty: str | None = None,
                   user_pool: list[dict] | None = None,
                   source: str = "builtin") -> Challenge:
    """Build a new challenge.

    `source` controls where the challenge comes from:
      - "builtin" — only the curated/generated pool
      - "user"    — only the user_pool (must be non-empty for the type)
      - "mix"     — random pick from user_pool ∪ builtin (50/50 if both)

    `user_pool` is a list of rows from db.list_user_challenges() filtered to
    this game_type (and optionally difficulty by the caller).
    """
    if game_type not in GAMES:
        raise ValueError(f"Unknown game: {game_type}")

    user_pool = list(user_pool or [])
    if difficulty:
        user_pool = [c for c in user_pool if c.get("difficulty") == difficulty]

    use_user = False
    if source == "user":
        if not user_pool:
            raise ValueError(
                f"No user-saved {game_type} challenges. Add one in the Arena, "
                f"or switch source back to Built-in / Mix."
            )
        use_user = True
    elif source == "mix" and user_pool:
        # Bias slightly toward user content so people see their own stuff.
        use_user = random.random() < 0.6

    if use_user:
        c = random.choice(user_pool)
        return Challenge(
            id=f"user_{c['id']}",
            game_type=game_type,
            prompt=c["prompt"],
            expected=[a.lower() for a in (c.get("accepted_answers") or [])],
            difficulty=c.get("difficulty", "medium"),
            explanation=c.get("explanation", ""),
            answer_format=(
                c.get("answer_format")
                or _default_answer_format(game_type)
            ),
            extra={"source": "user", "user_challenge_id": c["id"]},
        )

    # Fall back to built-in factory
    factory = GAMES[game_type]["factory"]
    if game_type == "speed_math":
        return factory(difficulty or "medium")
    return factory(difficulty)


def _default_answer_format(game_type: str) -> str:
    if game_type == "speed_math":
        return "Reply with ONLY the integer answer. No commas, no units, no explanation."
    return "Answer in 1-5 words. No explanation, no preamble. Just the answer."


def custom_challenge(prompt: str, accepted_answers: list[str],
                      game_type: str = "riddle",
                      difficulty: str = "medium",
                      answer_format: str = "") -> Challenge:
    """Build a one-shot ad-hoc Challenge from raw user input. Not persisted."""
    cleaned = [a.strip() for a in (accepted_answers or []) if a.strip()]
    if not prompt.strip():
        raise ValueError("Prompt is required")
    if not cleaned:
        raise ValueError("At least one accepted answer is required")
    return Challenge(
        id=f"adhoc_{abs(hash(prompt)) % 1_000_000}",
        game_type=game_type,
        prompt=prompt.strip(),
        expected=[a.lower() for a in cleaned],
        difficulty=difficulty,
        answer_format=answer_format or _default_answer_format(game_type),
        extra={"source": "ad_hoc"},
    )


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------
_NORMALIZE_RE = re.compile(r"[^a-z0-9\s]")


def _normalize(s: str) -> str:
    s = (s or "").strip().lower()
    s = _NORMALIZE_RE.sub("", s)
    return " ".join(s.split())


def is_correct(challenge: Challenge, answer: str) -> bool:
    """Did the brain's answer match the canonical answer?

    Strategy: normalize both sides (lowercase, strip punctuation), then check
    if any expected answer is contained in the brain's reply OR vice versa.
    Tolerant — a brain that wrote 'The answer is a map.' should match 'map'."""
    if not answer:
        return False
    norm_answer = _normalize(answer)
    if not norm_answer:
        return False
    for exp in challenge.expected:
        norm_exp = _normalize(exp)
        if not norm_exp:
            continue
        if norm_exp in norm_answer or norm_answer in norm_exp:
            return True
        # token-level match for multi-word expected answers
        if all(tok in norm_answer for tok in norm_exp.split()):
            return True
    return False


def rank_round(results: list[dict]) -> list[dict]:
    """Given a list of {brain_id, label, model, answer, elapsed_ms},
    enrich with `correct`, `score`, `rank`. Higher score = better.

    Score policy:
      - correct + fastest: 100
      - correct + others: 100 - (rank * 5), min 60
      - incorrect: 0
    """
    enriched = []
    for r in results:
        # The challenge is in the closure when called — but here we accept
        # pre-marked correctness (caller computed). If not present, default 0.
        enriched.append({**r, "score": 0, "rank": 0})

    correct = [r for r in enriched if r.get("correct")]
    incorrect = [r for r in enriched if not r.get("correct")]

    # Sort correct by elapsed_ms (faster wins)
    correct.sort(key=lambda r: r.get("elapsed_ms") or 10**12)
    for i, r in enumerate(correct):
        r["rank"] = i + 1
        r["score"] = max(60, 100 - i * 5)

    # Incorrect get rank after all correct
    for j, r in enumerate(incorrect):
        r["rank"] = len(correct) + j + 1
        r["score"] = 0

    # Restore original order (caller may want stable ordering by brain selection)
    by_id = {r["brain_id"]: r for r in correct + incorrect}
    return [by_id[r["brain_id"]] for r in enriched]
