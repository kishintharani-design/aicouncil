"""Prompt templates — curated quick-starts plus user-saved templates.

A template is a tuple (id, label, icon, mode, system, prompt_template,
recommended_brains, description). The prompt template can have placeholders
like {context} that the user fills in via the UI before dispatch.

Built-in templates ship with the app. User templates are stored in
~/.aicouncil/templates.json.
"""

from __future__ import annotations

from . import config

TEMPLATES_PATH = config.CONFIG_DIR / "templates.json"


BUILTIN: list[dict] = [
    {
        "id": "code_review",
        "label": "Code review",
        "icon": "</>",
        "mode": "analyze",
        "system": (
            "You are a senior staff engineer reviewing code. Identify bugs, "
            "security issues, performance problems, design smells, and "
            "maintainability concerns. Be specific with line references."
        ),
        "prompt_template": (
            "Review this code:\n\n```{language}\n{code}\n```\n\n"
            "Focus areas: correctness, security, performance, readability."
        ),
        "fields": [
            {"name": "language", "label": "Language", "default": "python"},
            {"name": "code", "label": "Code", "type": "textarea"},
        ],
        "description": "Multi-AI code review with synthesis.",
    },
    {
        "id": "decision",
        "label": "Business decision",
        "icon": "★",
        "mode": "debate",
        "system": (
            "You are advising on a business decision. Take a clear position "
            "with reasons. Engage with the user's specific constraints."
        ),
        "prompt_template": (
            "Decision: {decision}\n\nContext: {context}\n\n"
            "Constraints:\n{constraints}\n\n"
            "Give me your recommendation and reasoning."
        ),
        "fields": [
            {"name": "decision", "label": "Decision", "type": "input"},
            {"name": "context", "label": "Context", "type": "textarea"},
            {"name": "constraints", "label": "Constraints", "type": "textarea"},
        ],
        "description": "Council debates a business decision and surfaces dissent.",
    },
    {
        "id": "research_brief",
        "label": "Research brief",
        "icon": "?",
        "mode": "analyze",
        "system": (
            "Produce a structured research brief. Use citations where you "
            "have them; flag claims you cannot verify."
        ),
        "prompt_template": (
            "Topic: {topic}\n\nWhat I want to learn: {goal}\n\n"
            "Background I already know: {background}\n\n"
            "Produce a structured brief: key facts, open questions, "
            "recommended next sources."
        ),
        "fields": [
            {"name": "topic", "label": "Topic", "type": "input"},
            {"name": "goal", "label": "Learning goal", "type": "textarea"},
            {"name": "background", "label": "What you already know",
             "type": "textarea"},
        ],
        "description": "Multi-AI research with synthesized brief.",
    },
    {
        "id": "contract_review",
        "label": "Contract review",
        "icon": "§",
        "mode": "vote",
        "system": (
            "You are reviewing a contract clause. Vote YES if you would "
            "sign as-is, NO if there is a material risk to flag, "
            "UNCERTAIN if it depends on context. Always state the risk."
        ),
        "prompt_template": (
            "Clause:\n\n{clause}\n\nContext: {context}\n\n"
            "Vote and state the single biggest risk."
        ),
        "fields": [
            {"name": "clause", "label": "Clause", "type": "textarea"},
            {"name": "context", "label": "Context", "type": "textarea"},
        ],
        "description": "Council votes on whether you'd sign — flags risks.",
    },
    {
        "id": "investment_thesis",
        "label": "Investment thesis",
        "icon": "$",
        "mode": "cross_examine",
        "system": (
            "You are stress-testing an investment thesis. As the defender, "
            "make the strongest case. As prosecutors, attack the weakest "
            "assumptions."
        ),
        "prompt_template": (
            "Thesis: {thesis}\n\nKey assumptions: {assumptions}\n\n"
            "Time horizon: {horizon}\n\nDefend or attack as instructed."
        ),
        "fields": [
            {"name": "thesis", "label": "Investment thesis",
             "type": "textarea"},
            {"name": "assumptions", "label": "Key assumptions",
             "type": "textarea"},
            {"name": "horizon", "label": "Horizon (years)", "default": "3"},
        ],
        "description": "Cross-examine the investment thesis.",
    },
    {
        "id": "security_audit",
        "label": "Security audit",
        "icon": "⚷",
        "mode": "analyze",
        "system": (
            "You are a security engineer. Scan for OWASP Top 10 risks, "
            "auth/authz issues, secret handling problems, injection vectors, "
            "and supply chain risks. Be concrete."
        ),
        "prompt_template": (
            "Code or system to audit:\n\n```\n{target}\n```\n\n"
            "Threat model: {threat_model}"
        ),
        "fields": [
            {"name": "target", "label": "Target (code or system description)",
             "type": "textarea"},
            {"name": "threat_model", "label": "Threat model / attacker capability",
             "type": "textarea"},
        ],
        "description": "Multi-AI security audit, synthesized findings.",
    },
    {
        "id": "second_opinion",
        "label": "Medical second opinion",
        "icon": "+",
        "mode": "discuss",
        "system": (
            "You are NOT a doctor and this is NOT medical advice. You are "
            "helping the user understand their situation and prepare smart "
            "questions for their actual physician. Be careful, surface "
            "risks, never diagnose."
        ),
        "prompt_template": (
            "Situation: {situation}\n\nWhat the doctor said: {diagnosis}\n\n"
            "What I want to understand: {question}"
        ),
        "fields": [
            {"name": "situation", "label": "Situation (history + symptoms)",
             "type": "textarea"},
            {"name": "diagnosis", "label": "What the doctor said",
             "type": "textarea"},
            {"name": "question", "label": "What you want to understand",
             "type": "textarea"},
        ],
        "description": "Helps prepare informed questions; not medical advice.",
    },
    {
        "id": "pr_review",
        "label": "Pull request review",
        "icon": "⇄",
        "mode": "analyze",
        "system": (
            "You are reviewing a pull request. Comment on: correctness, "
            "tests, code style, naming, design choices, and edge cases. "
            "Use a constructive tone."
        ),
        "prompt_template": (
            "PR title: {title}\n\nDescription:\n{description}\n\n"
            "Diff:\n```diff\n{diff}\n```"
        ),
        "fields": [
            {"name": "title", "label": "PR title", "type": "input"},
            {"name": "description", "label": "Description", "type": "textarea"},
            {"name": "diff", "label": "Diff", "type": "textarea"},
        ],
        "description": "Council reviews a PR diff.",
    },
    {
        "id": "writing_feedback",
        "label": "Writing feedback",
        "icon": "✎",
        "mode": "analyze",
        "system": (
            "You are a strict editor. Comment on clarity, structure, voice, "
            "and pacing. Suggest cuts before additions."
        ),
        "prompt_template": (
            "Goal of the piece: {goal}\n\nAudience: {audience}\n\n"
            "Draft:\n\n{draft}"
        ),
        "fields": [
            {"name": "goal", "label": "Goal", "type": "input"},
            {"name": "audience", "label": "Audience", "type": "input"},
            {"name": "draft", "label": "Draft", "type": "textarea"},
        ],
        "description": "Multi-AI editorial review.",
    },
]


def list_templates() -> list[dict]:
    user = config._read_json(TEMPLATES_PATH, list)
    return BUILTIN + user


def get_user() -> list[dict]:
    return config._read_json(TEMPLATES_PATH, list)


def save_user_template(tpl: dict) -> dict:
    if not tpl.get("id") or not tpl.get("label") or not tpl.get("prompt_template"):
        raise ValueError("template needs id, label, prompt_template")
    user = get_user()
    user = [t for t in user if t.get("id") != tpl["id"]]
    user.append(tpl)
    config._write_json(TEMPLATES_PATH, user)
    return tpl


def delete_user_template(template_id: str) -> None:
    user = [t for t in get_user() if t.get("id") != template_id]
    config._write_json(TEMPLATES_PATH, user)


def render(tpl: dict, fields: dict) -> str:
    s = tpl.get("prompt_template", "")
    for k, v in fields.items():
        s = s.replace("{" + k + "}", str(v or ""))
    return s
