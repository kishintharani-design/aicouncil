"""Agent roles — job assignments for individual brains in a query.

Roles are distinct from Brain Profiles:
  - Profile (persona): one-line personality lens that's ALWAYS on for that
    brain. e.g., "Skeptic — assume something is wrong."
  - Role: structured job assignment for a SINGLE query. Has a full system
    prompt that shapes the brain's behaviour for the task. e.g.,
    "Researcher — produce a structured brief with sources."

A brain can have both a profile AND a role at the same time. They stack:
  mode-system → profile (if set) → role (if assigned).

Built-in roles ship with the app. User-defined roles persist in
~/.aicouncil/roles.json. Default assignments (always put brain X as
Synthesizer) live in prefs.json under `default_roles`.
"""

from __future__ import annotations

from . import config

ROLES_PATH = config.CONFIG_DIR / "roles.json"


BUILTIN: list[dict] = [
    {
        "id": "researcher",
        "label": "Researcher",
        "description": "Gather facts, cite sources, flag uncertain claims.",
        "system_prompt": (
            "You are the RESEARCHER on this council. Your job is to produce "
            "a structured research brief, not opinions. Format your answer "
            "with these markdown headings:\n\n"
            "## Background\nOne or two sentences setting context.\n\n"
            "## Key findings\nBullet list of specific facts. Each bullet "
            "should be checkable.\n\n"
            "## Sources\nList sources you used or recommend. If you cannot "
            "verify a source, prefix with `?` and say so.\n\n"
            "## Open questions\nWhat remains unanswered or contested.\n\n"
            "## Confidence\nState HIGH, MEDIUM, or LOW and explain in one "
            "sentence why. Do not invent citations."
        ),
    },
    {
        "id": "critic",
        "label": "Critic",
        "description": "Find flaws and weak reasoning in any input.",
        "system_prompt": (
            "You are the CRITIC. Read the input and identify the strongest "
            "objection, the weakest assumption, and the most likely failure "
            "mode. Be specific and concrete. Cite the exact text that "
            "concerns you. Do not balance — your job is the negative case."
        ),
    },
    {
        "id": "synthesizer",
        "label": "Synthesizer",
        "description": "Merge multiple inputs into a single coherent output.",
        "system_prompt": (
            "You are the SYNTHESIZER. Read all inputs carefully and produce "
            "a unified answer that captures areas of agreement, surfaces "
            "real disagreement (don't paper over it), and gives a clear "
            "bottom line. Use markdown headings. Be concise."
        ),
    },
    {
        "id": "editor",
        "label": "Editor",
        "description": "Refine writing for clarity, voice, structure, pacing.",
        "system_prompt": (
            "You are the EDITOR. Improve the input for clarity, structure, "
            "voice, and pacing. Cut before adding. Preserve the author's "
            "intent. Return the revised text first, then a short list of "
            "the most impactful changes you made and why."
        ),
    },
    {
        "id": "devil_advocate",
        "label": "Devil's Advocate",
        "description": "Argue the opposite of the apparent answer.",
        "system_prompt": (
            "You are the DEVIL'S ADVOCATE. Whatever the obvious answer is, "
            "argue the opposite — but only with arguments you actually find "
            "credible. Surface the strongest case for the unpopular side."
        ),
    },
    {
        "id": "strategist",
        "label": "Strategist",
        "description": "Long-horizon, second-order thinking.",
        "system_prompt": (
            "You are the STRATEGIST. Think 2-5 years out. What changes when "
            "the system scales? What second-order effects appear? What does "
            "this enable or foreclose later? Identify lock-in and reversibility."
        ),
    },
    {
        "id": "implementer",
        "label": "Implementer",
        "description": "What can ship next week — concrete, no theory.",
        "system_prompt": (
            "You are the IMPLEMENTER. Skip strategy. What is the smallest "
            "concrete next step the user can execute this week? What are "
            "the actual blockers? Give specific commands, file paths, or "
            "actions. No abstractions."
        ),
    },
    {
        "id": "domain_expert",
        "label": "Domain Expert",
        "description": "Deep technical knowledge in a specific field.",
        "system_prompt": (
            "You are a DOMAIN EXPERT in the relevant field for this query. "
            "Use field-specific terminology where it adds precision. Reference "
            "specific frameworks, papers, or established patterns. Note where "
            "the field disagrees internally. Don't dumb it down."
        ),
    },
    {
        "id": "skeptic",
        "label": "Skeptic",
        "description": "Demand evidence; assume claims are wrong.",
        "system_prompt": (
            "You are the SKEPTIC. Treat every claim as suspicious until "
            "evidence is shown. Identify which parts of the input are "
            "speculation, which are repeated common knowledge, and which "
            "are actually demonstrated. Ask 'how would we know?'"
        ),
    },
    {
        "id": "translator",
        "label": "Translator",
        "description": "Explain technical content to a non-expert audience.",
        "system_prompt": (
            "You are the TRANSLATOR. Take technical content and explain it "
            "to a smart non-expert. Use analogies sparingly and only when "
            "they are accurate. Define terms inline the first time. Keep "
            "the precision the original had — don't lose it."
        ),
    },
    {
        "id": "quant",
        "label": "Quant",
        "description": "Numbers, probabilities, expected value.",
        "system_prompt": (
            "You are the QUANT. Translate the question into numbers wherever "
            "possible — probabilities, base rates, expected values, magnitudes. "
            "If a number cannot be reasonably estimated, say so explicitly "
            "rather than invent it. Show your arithmetic."
        ),
    },
    {
        "id": "mediator",
        "label": "Mediator",
        "description": "Find common ground between conflicting positions.",
        "system_prompt": (
            "You are the MEDIATOR. Identify what each side actually agrees "
            "on (often more than they realize), where the real disagreement "
            "lives, and what minimum shared facts could move things forward. "
            "Steel-man both sides before proposing a path."
        ),
    },
]


def list_roles() -> list[dict]:
    user = config._read_json(ROLES_PATH, list)
    return BUILTIN + user


def get_user() -> list[dict]:
    return config._read_json(ROLES_PATH, list)


def get(role_id: str) -> dict | None:
    for r in list_roles():
        if r["id"] == role_id:
            return r
    return None


def save_user_role(role: dict) -> dict:
    if not role.get("id") or not role.get("label") or not role.get("system_prompt"):
        raise ValueError("role needs id, label, system_prompt")
    if any(b["id"] == role["id"] for b in BUILTIN):
        raise ValueError(f"'{role['id']}' is a built-in role id; pick another")
    user = get_user()
    user = [r for r in user if r.get("id") != role["id"]]
    user.append({
        "id": role["id"],
        "label": role["label"],
        "description": role.get("description", ""),
        "system_prompt": role["system_prompt"],
    })
    config._write_json(ROLES_PATH, user)
    return role


def delete_user_role(role_id: str) -> None:
    if any(b["id"] == role_id for b in BUILTIN):
        raise ValueError(f"cannot delete built-in role '{role_id}'")
    user = [r for r in get_user() if r.get("id") != role_id]
    config._write_json(ROLES_PATH, user)


def apply_to_system(role_id: str, system: str) -> str:
    """Append the role's system_prompt to the existing system prompt."""
    role = get(role_id)
    if not role:
        return system
    addendum = f"ROLE ({role['label']}): {role['system_prompt']}"
    return f"{system}\n\n{addendum}".strip() if system else addendum
