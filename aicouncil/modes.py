"""Council modes — how the brains interact for a single user query.

Every mode is an async generator over events:
  - chunk:      {"type":"chunk","brain_id":..., "text":"..."}
  - done:       {"type":"done","brain_id":..., "elapsed_ms": int}
  - error:      {"type":"error","brain_id":..., "message":"..."}
  - phase:      {"type":"phase","name":..., "label":"..."}
  - synth:      {"type":"synth","brain_id":..., "text":"..."}
  - synth_done: {"type":"synth_done","brain_id":...}
  - tally:      {"type":"tally","tally":{"YES":n,...},"votes":{brain_id:vote}}
  - cost:       {"type":"cost","brain_id":..., "cost_cents":int, "tokens_in":int, "tokens_out":int}
  - final:      {"type":"final"}
"""

from __future__ import annotations

import asyncio
import contextvars
import time
from typing import AsyncIterator

from . import attachments as att
from . import config
from . import cost as cost_mod
from . import profiles
from . import provider_info
from . import roles as roles_mod
from .providers import BrainSpec, stream_spec


# Per-request context: role assignments {brain_id: role_id}. Set by the
# council request handler; read inside _drain. Survives across asyncio
# task spawns because asyncio copies the current Context.
ROLE_CTX: contextvars.ContextVar[dict[str, str] | None] = \
    contextvars.ContextVar("role_assignments", default=None)

# Per-request context: parsed attachments for this query.
ATTACH_CTX: contextvars.ContextVar[list[att.Attachment] | None] = \
    contextvars.ContextVar("attachments", default=None)


# ---------------------------------------------------------------------------
# Drain helpers
# ---------------------------------------------------------------------------
def _inject_provider_hint(spec: BrainSpec, messages: list[dict]) -> list[dict]:
    """Auto-prepend provider-specific hints (like 'respond in English' for
    DeepSeek/Kimi/Qwen) so each brain behaves consistently regardless of
    its training-language bias."""
    hint = provider_info.get_hint(spec.id)
    if not hint:
        return messages
    msgs = list(messages)
    if msgs and msgs[0].get("role") == "system":
        existing = msgs[0]["content"]
        if isinstance(existing, str) and hint not in existing:
            msgs[0] = {"role": "system", "content": f"{hint}\n\n{existing}"}
    else:
        msgs.insert(0, {"role": "system", "content": hint})
    return msgs


def _inject_honesty(messages: list[dict]) -> list[dict]:
    """Prepend the global honesty / anti-appeasement directive. Reads from
    user prefs each call so users can edit/disable in Settings without
    restart. This sits at the TOP of the final system prompt — most
    prominent — so brains don't drift into sycophancy or laziness."""
    directive = provider_info.get_honesty_directive(config.get_prefs())
    if not directive:
        return messages
    msgs = list(messages)
    if msgs and msgs[0].get("role") == "system":
        existing = msgs[0]["content"]
        if isinstance(existing, str) and directive not in existing:
            msgs[0] = {"role": "system", "content": f"{directive}\n\n{existing}"}
    else:
        msgs.insert(0, {"role": "system", "content": directive})
    return msgs


def _inject_persona(spec: BrainSpec, messages: list[dict]) -> list[dict]:
    persona = profiles.get(spec.id)
    if not persona:
        return messages
    msgs = list(messages)
    line = f"PERSONA ({spec.label}): {persona}"
    if msgs and msgs[0].get("role") == "system":
        msgs[0] = {"role": "system",
                   "content": f"{line}\n\n{msgs[0]['content']}"}
    else:
        msgs.insert(0, {"role": "system", "content": line})
    return msgs


def _inject_role(spec: BrainSpec, messages: list[dict],
                  role_assignments: dict[str, str] | None) -> list[dict]:
    if not role_assignments:
        return messages
    role_id = role_assignments.get(spec.id)
    if not role_id:
        return messages
    role = roles_mod.get(role_id)
    if not role:
        return messages
    msgs = list(messages)
    addendum = f"ROLE ({role['label']}): {role['system_prompt']}"
    if msgs and msgs[0].get("role") == "system":
        msgs[0] = {"role": "system",
                   "content": f"{msgs[0]['content']}\n\n{addendum}"}
    else:
        msgs.insert(0, {"role": "system", "content": addendum})
    return msgs


def _inject_attachments(spec: BrainSpec, messages: list[dict]) -> list[dict]:
    """Splice attachments into the last user message in the right shape for
    this brain's API. Documents are appended as a text block (all brains).
    Images are added as a content-array entry only for vision-capable brains.
    """
    atts = ATTACH_CTX.get()
    if not atts:
        return messages
    msgs = list(messages)
    # Find last user message
    last_user_idx = None
    for i in range(len(msgs) - 1, -1, -1):
        if msgs[i].get("role") == "user":
            last_user_idx = i
            break
    if last_user_idx is None:
        return msgs
    base_text = msgs[last_user_idx].get("content", "")
    if isinstance(base_text, list):
        # Already restructured upstream — bail rather than double-process
        return msgs
    doc_block = att.docs_text_block(atts)
    if doc_block:
        base_text = f"{base_text}\n\n{doc_block}".strip()

    if spec.endpoint_type == "openai":
        new_content = att.openai_user_content(base_text, atts, spec.vision)
    elif spec.endpoint_type == "anthropic":
        new_content = att.anthropic_user_content(base_text, atts, spec.vision)
    elif spec.endpoint_type == "gemini":
        # Gemini streamer detects list content as raw parts.
        new_content = att.gemini_user_parts(base_text, atts, spec.vision)
    else:
        new_content = base_text

    msgs[last_user_idx] = {"role": "user", "content": new_content}
    return msgs


async def _drain(spec: BrainSpec, messages: list[dict], queue: asyncio.Queue,
                 capture: dict | None = None, temperature: float = 0.7) -> None:
    started = time.monotonic()
    full_text: list[str] = []
    # Injection order — final system prompt reads top-to-bottom:
    #   honesty directive → persona → language hint → mode system → role
    # _inject_role appends; the rest prepend. So the LAST prepend wins
    # the top spot — that's the honesty directive.
    messages = _inject_role(spec, messages, ROLE_CTX.get())
    messages = _inject_provider_hint(spec, messages)
    messages = _inject_persona(spec, messages)
    messages = _inject_honesty(messages)
    messages = _inject_attachments(spec, messages)
    try:
        async for chunk in stream_spec(spec, messages, temperature=temperature):
            await queue.put({"type": "chunk", "brain_id": spec.id, "text": chunk})
            full_text.append(chunk)
        elapsed_ms = int((time.monotonic() - started) * 1000)
        completion = "".join(full_text)
        prompt_text = "\n".join(m.get("content", "") for m in messages)
        cc = cost_mod.compute(spec.model, prompt_text, completion)
        if capture is not None:
            capture[spec.id] = completion
        await queue.put({"type": "cost", "brain_id": spec.id,
                         "cost_cents": cc.cost_cents,
                         "tokens_in": cc.tokens_in, "tokens_out": cc.tokens_out})
        await queue.put({"type": "done", "brain_id": spec.id,
                         "elapsed_ms": elapsed_ms,
                         "cost_cents": cc.cost_cents,
                         "tokens_in": cc.tokens_in, "tokens_out": cc.tokens_out})
    except asyncio.CancelledError:
        await queue.put({"type": "cancelled", "brain_id": spec.id})
        raise
    except Exception as e:
        msg = str(e)[:300]
        # Enrich 401 / auth errors with provider-specific guidance
        if "401" in msg or "authentication" in msg.lower() or "invalid" in msg.lower():
            hint = provider_info.diagnose_401(spec.id, spec.api_key)
            if hint:
                msg = f"{msg}\n\n→ {hint}"
        await queue.put({"type": "error", "brain_id": spec.id, "message": msg})


async def _run_parallel(specs: list[BrainSpec], messages: list[dict],
                        capture: dict | None = None, temperature: float = 0.7
                        ) -> AsyncIterator[dict]:
    queue: asyncio.Queue = asyncio.Queue()
    workers = [
        asyncio.create_task(_drain(s, messages, queue, capture=capture,
                                   temperature=temperature))
        for s in specs
    ]
    pending = len(workers)
    while pending > 0:
        ev = await queue.get()
        yield ev
        # Any terminal event for a worker decrements pending — without
        # "cancelled" the loop would hang forever if a stream got aborted.
        if ev["type"] in ("done", "error", "cancelled"):
            pending -= 1
    await asyncio.gather(*workers, return_exceptions=True)


def _user_msgs(prompt: str, system: str = "",
               history: list[dict] | None = None,
               brain_id: str = "") -> list[dict]:
    """Build the message list. Persona injection happens later in `_drain`,
    so we don't need brain_id here, but we accept it for legacy callers."""
    msgs: list[dict] = []
    if system:
        msgs.append({"role": "system", "content": system})
    if history:
        msgs.extend(history)
    msgs.append({"role": "user", "content": prompt})
    return msgs


async def _run_brain(spec: BrainSpec, prompt: str, system: str,
                     queue: asyncio.Queue, capture: dict,
                     temperature: float = 0.7,
                     history: list[dict] | None = None) -> None:
    msgs = _user_msgs(prompt, system=system, history=history,
                       brain_id=spec.id)
    await _drain(spec, msgs, queue, capture=capture, temperature=temperature)


async def _run_parallel_with_persona(specs: list[BrainSpec], prompt: str,
                                     system: str, capture: dict | None = None,
                                     temperature: float = 0.7,
                                     history: list[dict] | None = None
                                     ) -> AsyncIterator[dict]:
    queue: asyncio.Queue = asyncio.Queue()
    workers = [
        asyncio.create_task(_run_brain(s, prompt, system, queue,
                                       capture if capture is not None else {},
                                       temperature=temperature,
                                       history=history))
        for s in specs
    ]
    pending = len(workers)
    while pending > 0:
        ev = await queue.get()
        yield ev
        if ev["type"] in ("done", "error", "cancelled"):
            pending -= 1
    await asyncio.gather(*workers, return_exceptions=True)


def _brain_label(specs: list[BrainSpec], brain_id: str) -> str:
    for s in specs:
        if s.id == brain_id:
            return s.label
    return brain_id


# ---------------------------------------------------------------------------
# ASK
# ---------------------------------------------------------------------------
async def mode_ask(prompt: str, specs: list[BrainSpec],
                   history: list[dict] | None = None, **_) -> AsyncIterator[dict]:
    yield {"type": "phase", "name": "answers", "label": "Answers"}
    msgs = _user_msgs(prompt, history=history)
    async for ev in _run_parallel(specs, msgs):
        yield ev
    yield {"type": "final"}


# ---------------------------------------------------------------------------
# VOTE
# ---------------------------------------------------------------------------
VOTE_SYSTEM = (
    "You are voting on a binary question. Reply in EXACTLY this format:\n"
    "VOTE: <YES|NO|UNCERTAIN>\n"
    "REASON: <one sentence>\n"
    "Do not write anything else."
)


async def mode_vote(prompt: str, specs: list[BrainSpec], **_) -> AsyncIterator[dict]:
    yield {"type": "phase", "name": "voting", "label": "Voting"}
    capture: dict[str, str] = {}
    msgs = _user_msgs(prompt, system=VOTE_SYSTEM)
    async for ev in _run_parallel(specs, msgs, capture=capture, temperature=0.3):
        yield ev
    tally = {"YES": 0, "NO": 0, "UNCERTAIN": 0}
    votes: dict[str, str] = {}
    for bid, txt in capture.items():
        v = "UNCERTAIN"
        for line in txt.splitlines():
            up = line.strip().upper()
            if up.startswith("VOTE:"):
                raw = up.split(":", 1)[1].strip()
                if raw.startswith("YES"):
                    v = "YES"
                elif raw.startswith("NO"):
                    v = "NO"
                else:
                    v = "UNCERTAIN"
                break
        tally[v] += 1
        votes[bid] = v
    yield {"type": "tally", "tally": tally, "votes": votes}
    yield {"type": "final"}


# ---------------------------------------------------------------------------
# DEBATE
# ---------------------------------------------------------------------------
DEBATE_R1_SYSTEM = (
    "Answer the user's question concisely (3-6 sentences). "
    "Take a clear position. State your reasoning. "
    "Do not hedge unless genuinely uncertain."
)
DEBATE_RN_SYSTEM = (
    "You previously answered a question. Below are the other AIs' answers. "
    "Critique their reasoning, identify the strongest opposing point, and "
    "either revise your position or defend it. Be direct, no hedging. "
    "3-6 sentences."
)


async def mode_debate(prompt: str, specs: list[BrainSpec], rounds: int = 2, **_
                      ) -> AsyncIterator[dict]:
    transcripts: dict[str, list[str]] = {s.id: [] for s in specs}

    yield {"type": "phase", "name": "round1", "label": "Round 1: Initial positions"}
    capture: dict[str, str] = {}
    async for ev in _run_parallel(
        specs, _user_msgs(prompt, system=DEBATE_R1_SYSTEM),
        capture=capture, temperature=0.6,
    ):
        yield ev
    for bid, txt in capture.items():
        transcripts[bid].append(txt)

    for r in range(2, rounds + 1):
        yield {"type": "phase", "name": f"round{r}",
               "label": f"Round {r}: Critique & revise"}
        # Build a per-brain critique prompt — without filtering each brain
        # only sees OTHER brains' answers, every brain would see its own
        # previous answer in the "Other AIs' answers" block and end up
        # critiquing itself.
        capture: dict[str, str] = {}
        queue: asyncio.Queue = asyncio.Queue()
        workers = []
        for spec in specs:
            others = []
            for bid, replies in transcripts.items():
                if bid == spec.id or not replies:
                    continue
                others.append(f"### {_brain_label(specs, bid)}\n{replies[-1].strip()}")
            critique_prompt = (
                f"Original question: {prompt}\n\n"
                f"Other AIs' answers:\n\n"
                + "\n\n".join(others)
                + "\n\nNow critique these and revise or defend your position."
            )
            msgs = _user_msgs(critique_prompt, system=DEBATE_RN_SYSTEM)
            workers.append(asyncio.create_task(
                _drain(spec, msgs, queue, capture=capture, temperature=0.6)
            ))
        pending = len(workers)
        while pending > 0:
            ev = await queue.get()
            yield ev
            if ev["type"] in ("done", "error", "cancelled"):
                pending -= 1
        await asyncio.gather(*workers, return_exceptions=True)
        for bid, txt in capture.items():
            transcripts[bid].append(txt)

    yield {"type": "final"}


# ---------------------------------------------------------------------------
# ANALYZE
# ---------------------------------------------------------------------------
SYNTH_SYSTEM = (
    "You are a neutral synthesizer. Given multiple AIs' answers to one "
    "question, produce a structured summary in markdown:\n\n"
    "## Points of agreement\n- ...\n\n"
    "## Points of disagreement\n- **Topic:** AI-X says ..., AI-Y says ...\n\n"
    "## Unique claims (only one AI made these)\n- AI-X: ...\n\n"
    "## Bottom line\nOne paragraph: what should the user actually believe?\n\n"
    "Be specific, no fluff."
)


async def mode_analyze(prompt: str, specs: list[BrainSpec],
                       synth_brain: str | None = None, **_
                       ) -> AsyncIterator[dict]:
    yield {"type": "phase", "name": "answers", "label": "Answers"}
    capture: dict[str, str] = {}
    async for ev in _run_parallel(
        specs, _user_msgs(prompt), capture=capture, temperature=0.7,
    ):
        yield ev

    eligible = [(s, capture.get(s.id, "")) for s in specs if capture.get(s.id)]
    if not eligible:
        yield {"type": "final"}
        return

    sp = next((s for s in specs if s.id == synth_brain), None) or eligible[0][0]
    synth_input = "\n\n".join(
        f"### {s.label}\n{txt.strip()}" for s, txt in eligible
    )
    synth_prompt = (
        f"Question:\n{prompt}\n\n"
        f"Answers from {len(eligible)} AIs:\n\n{synth_input}\n\n"
        "Now produce the structured summary."
    )
    yield {"type": "phase", "name": "synthesis",
           "label": f"Synthesis (by {sp.label})"}
    msgs = [
        {"role": "system", "content": SYNTH_SYSTEM},
        {"role": "user", "content": synth_prompt},
    ]
    try:
        async for chunk in stream_spec(sp, msgs, temperature=0.4):
            yield {"type": "synth", "brain_id": sp.id, "text": chunk}
        yield {"type": "synth_done", "brain_id": sp.id}
    except Exception as e:
        yield {"type": "error", "brain_id": sp.id, "message": str(e)[:300]}
    yield {"type": "final"}


# ---------------------------------------------------------------------------
# DISCUSS — multi-turn
# ---------------------------------------------------------------------------
async def mode_discuss(prompt: str, specs: list[BrainSpec],
                       history: list[dict] | None = None, **_
                       ) -> AsyncIterator[dict]:
    yield {"type": "phase", "name": "replies", "label": "Replies"}
    msgs = _user_msgs(prompt, history=history)
    async for ev in _run_parallel(specs, msgs):
        yield ev
    yield {"type": "final"}


# ---------------------------------------------------------------------------
# CROSS-EXAMINE
# ---------------------------------------------------------------------------
DEFENDER_SYSTEM = (
    "Answer the user's question with a clear position. 4-7 sentences. "
    "Be ready to defend it under cross-examination."
)
PROSECUTOR_SYSTEM = (
    "You are cross-examining another AI's answer. Read the answer below and "
    "produce ONE sharp, specific challenging question that probes its weakest "
    "claim. Just the question, no preamble. One sentence."
)
REBUTTAL_SYSTEM = (
    "You are defending your earlier answer. The other AIs each asked you a "
    "challenging question. Address each in turn, briefly. Concede where they "
    "are right; defend where they are wrong. 4-8 sentences total."
)


async def mode_cross_examine(prompt: str, specs: list[BrainSpec],
                             defender_id: str | None = None, **_
                             ) -> AsyncIterator[dict]:
    if len(specs) < 2:
        yield {"type": "error", "brain_id": "council",
               "message": "Need at least 2 configured brains."}
        yield {"type": "final"}
        return
    defender = next((s for s in specs if s.id == defender_id), None) or specs[0]
    prosecutors = [s for s in specs if s.id != defender.id]

    yield {"type": "phase", "name": "defender",
           "label": f"Defender: {defender.label}"}
    capture: dict[str, str] = {}
    async for ev in _run_parallel(
        [defender], _user_msgs(prompt, system=DEFENDER_SYSTEM),
        capture=capture, temperature=0.6,
    ):
        yield ev
    defender_answer = capture.get(defender.id, "")
    if not defender_answer:
        yield {"type": "final"}
        return

    yield {"type": "phase", "name": "questions", "label": "Cross-examination"}
    qprompt = (
        f"User's question: {prompt}\n\n"
        f"{defender.label}'s answer:\n{defender_answer.strip()}\n\n"
        "Now ask one challenging question."
    )
    qcap: dict[str, str] = {}
    async for ev in _run_parallel(
        prosecutors, _user_msgs(qprompt, system=PROSECUTOR_SYSTEM),
        capture=qcap, temperature=0.7,
    ):
        yield ev

    yield {"type": "phase", "name": "rebuttal",
           "label": f"Rebuttal: {defender.label}"}
    questions_block = "\n\n".join(
        f"**{p.label}** asks: {qcap.get(p.id, '').strip()}"
        for p in prosecutors if qcap.get(p.id)
    )
    rprompt = (
        f"Original question: {prompt}\n\n"
        f"Your answer: {defender_answer.strip()}\n\n"
        f"Cross-examination questions:\n\n{questions_block}\n\n"
        "Now respond to each."
    )
    async for ev in _run_parallel(
        [defender], _user_msgs(rprompt, system=REBUTTAL_SYSTEM),
        temperature=0.6,
    ):
        yield ev
    yield {"type": "final"}


# ---------------------------------------------------------------------------
# ROUNDTABLE — each brain speaks in turn, sees previous brains' contributions
# ---------------------------------------------------------------------------
ROUNDTABLE_SYSTEM = (
    "You are at a roundtable. Read what previous speakers have said and "
    "build on it — agree, disagree, extend, or change the angle. Don't "
    "repeat what's already been said. 3-5 sentences."
)


async def mode_roundtable(prompt: str, specs: list[BrainSpec], **_
                          ) -> AsyncIterator[dict]:
    """Sequential: each brain reads the conversation so far before speaking."""
    transcript: list[tuple[str, str]] = []
    yield {"type": "phase", "name": "roundtable", "label": "Roundtable"}
    for spec in specs:
        ctx_lines = ["Question: " + prompt, ""]
        if transcript:
            ctx_lines.append("Speakers so far:")
            for label, text in transcript:
                ctx_lines.append(f"\n### {label}\n{text.strip()}")
            ctx_lines.append("")
            ctx_lines.append(f"You are {spec.label}. Now you speak.")
        else:
            ctx_lines.append(f"You are {spec.label}, the first speaker.")
        their_prompt = "\n".join(ctx_lines)
        capture: dict[str, str] = {}
        async for ev in _run_parallel_with_persona(
            [spec], their_prompt, ROUNDTABLE_SYSTEM,
            capture=capture, temperature=0.6,
        ):
            yield ev
        text = capture.get(spec.id, "")
        if text:
            transcript.append((spec.label, text))
    yield {"type": "final"}


# ---------------------------------------------------------------------------
# SOCRATIC — one brain probes another with "why?" chains
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# TOURNAMENT — pairwise 1v1 elimination judged by another brain
# ---------------------------------------------------------------------------
TOURNAMENT_ANSWER_SYSTEM = (
    "Answer the user's question with your best take. 4-8 sentences. Be "
    "specific and confident. You are competing against other AIs."
)
TOURNAMENT_JUDGE_SYSTEM = (
    "You are judging two answers to the same question. Pick the BETTER one "
    "and explain in one sentence WHY. Output exactly:\n"
    "WINNER: <A|B>\n"
    "REASON: <one sentence>"
)


async def mode_tournament(prompt: str, specs: list[BrainSpec],
                          judge_id: str | None = None, **_
                          ) -> AsyncIterator[dict]:
    if len(specs) < 3:
        yield {"type": "error", "brain_id": "council",
               "message": "Need at least 3 brains for a tournament (judge + 2 competitors)."}
        yield {"type": "final"}
        return
    judge = next((s for s in specs if s.id == judge_id), None) or specs[-1]
    competitors = [s for s in specs if s.id != judge.id]

    yield {"type": "phase", "name": "answers",
           "label": f"Initial answers (judge: {judge.label})"}
    capture: dict[str, str] = {}
    async for ev in _run_parallel_with_persona(
        competitors, prompt, TOURNAMENT_ANSWER_SYSTEM,
        capture=capture, temperature=0.7,
    ):
        yield ev

    bracket = [(s, capture.get(s.id, "")) for s in competitors
               if capture.get(s.id)]
    if len(bracket) < 2:
        yield {"type": "final"}
        return

    round_num = 1
    while len(bracket) > 1:
        yield {"type": "phase", "name": f"round_{round_num}",
               "label": f"Bracket round {round_num} — {len(bracket)} competitors"}
        next_round: list[tuple[BrainSpec, str]] = []
        for i in range(0, len(bracket), 2):
            if i + 1 >= len(bracket):
                # bye
                next_round.append(bracket[i])
                continue
            a_spec, a_text = bracket[i]
            b_spec, b_text = bracket[i + 1]
            judge_prompt = (
                f"Question: {prompt}\n\n"
                f"### Answer A (by {a_spec.label})\n{a_text.strip()}\n\n"
                f"### Answer B (by {b_spec.label})\n{b_text.strip()}\n\n"
                "Pick the winner."
            )
            jcap: dict[str, str] = {}
            yield {"type": "phase", "name": f"r{round_num}_match",
                   "label": f"{a_spec.label} vs {b_spec.label} → judged by {judge.label}"}
            async for ev in _run_parallel_with_persona(
                [judge], judge_prompt, TOURNAMENT_JUDGE_SYSTEM,
                capture=jcap, temperature=0.3,
            ):
                yield ev
            verdict = jcap.get(judge.id, "")
            winner_letter = "A"
            for line in verdict.splitlines():
                up = line.strip().upper()
                if up.startswith("WINNER:"):
                    raw = up.split(":", 1)[1].strip()
                    winner_letter = "B" if raw.startswith("B") else "A"
                    break
            winner = (a_spec, a_text) if winner_letter == "A" else (b_spec, b_text)
            yield {"type": "tournament_match",
                   "a": a_spec.id, "b": b_spec.id,
                   "winner": winner[0].id, "verdict": verdict}
            next_round.append(winner)
        bracket = next_round
        round_num += 1

    if bracket:
        champion_spec, champion_text = bracket[0]
        yield {"type": "tournament_champion",
               "brain_id": champion_spec.id, "label": champion_spec.label}
    yield {"type": "final"}


# ---------------------------------------------------------------------------
# RESEARCH — each brain produces a structured findings brief, with synthesis
# ---------------------------------------------------------------------------
RESEARCH_SYSTEM = (
    "You are part of a research council. Produce a structured research brief "
    "in markdown with these EXACT headings:\n\n"
    "## Background\n"
    "One or two sentences setting context.\n\n"
    "## Key findings\n"
    "Bullet list of specific, checkable facts. Each bullet stands alone.\n\n"
    "## Sources\n"
    "List sources you used or recommend. Prefix with `?` and explain when "
    "you cannot verify a source. NEVER invent a citation.\n\n"
    "## Open questions\n"
    "What remains unanswered or contested.\n\n"
    "## Confidence\n"
    "State HIGH, MEDIUM, or LOW and why in one sentence.\n\n"
    "Be specific. Quantify where possible. If a brain has assigned you a "
    "different ROLE below, follow that role within this format."
)

RESEARCH_SYNTH_SYSTEM = (
    "You are the lead synthesizer of a research council. You have multiple "
    "brains' research briefs. Produce a unified report in markdown:\n\n"
    "## Consensus findings\n"
    "Facts ≥2 brains agree on. Cite which brains.\n\n"
    "## Disputed findings\n"
    "Where the briefs disagree. Name the dispute, then each side's claim.\n\n"
    "## Unique contributions\n"
    "Findings only one brain raised that seem worth keeping.\n\n"
    "## Open questions\n"
    "Merged from all briefs, deduplicated.\n\n"
    "## Recommended next reading\n"
    "Top 3 sources or directions, only if they came from the briefs.\n\n"
    "## Bottom line\n"
    "One short paragraph: what should the user actually believe right now? "
    "Where is the council confident, where is it not?"
)


async def mode_research(prompt: str, specs: list[BrainSpec],
                        synth_brain: str | None = None,
                        skip_synthesis: bool = False, **_
                        ) -> AsyncIterator[dict]:
    """Each brain produces a structured findings brief, then a synthesizer
    brain merges them. Respects per-brain role assignments (e.g., a brain
    assigned 'critic' will critique during research)."""
    yield {"type": "phase", "name": "research", "label": "Research briefs"}
    capture: dict[str, str] = {}

    # Auto-assign Researcher role to any brain that doesn't have an explicit
    # assignment, so user gets structured output without ceremony. Existing
    # role assignments win.
    existing = ROLE_CTX.get() or {}
    augmented = dict(existing)
    for s in specs:
        augmented.setdefault(s.id, "researcher")
    token = ROLE_CTX.set(augmented)
    try:
        async for ev in _run_parallel_with_persona(
            specs, prompt, RESEARCH_SYSTEM, capture=capture, temperature=0.5,
        ):
            yield ev
    finally:
        ROLE_CTX.reset(token)

    if skip_synthesis:
        yield {"type": "final"}
        return

    eligible = [(s, capture.get(s.id, "")) for s in specs if capture.get(s.id)]
    if len(eligible) < 2:
        yield {"type": "final"}
        return

    # Pick synthesizer: explicit param > brain assigned 'synthesizer' role > first
    sp: BrainSpec | None = None
    if synth_brain:
        sp = next((s for s in specs if s.id == synth_brain), None)
    if sp is None:
        sp = next((s for s in specs
                   if (existing.get(s.id) == "synthesizer")), None)
    if sp is None:
        sp = eligible[0][0]

    synth_input = "\n\n".join(
        f"### {s.label}'s brief\n{txt.strip()}"
        for s, txt in eligible
    )
    synth_prompt = (
        f"Original research question:\n{prompt}\n\n"
        f"Research briefs from {len(eligible)} brains:\n\n{synth_input}\n\n"
        "Now produce the unified report."
    )
    yield {"type": "phase", "name": "synthesis",
           "label": f"Council report (by {sp.label})"}
    msgs = [
        {"role": "system", "content": RESEARCH_SYNTH_SYSTEM},
        {"role": "user", "content": synth_prompt},
    ]
    msgs = _inject_persona(sp, msgs)
    # Force synthesizer role for the synth step
    synth_token = ROLE_CTX.set({sp.id: "synthesizer"})
    try:
        msgs = _inject_role(sp, msgs, ROLE_CTX.get())
        try:
            full = []
            async for chunk in stream_spec(sp, msgs, temperature=0.4):
                yield {"type": "synth", "brain_id": sp.id, "text": chunk}
                full.append(chunk)
            yield {"type": "synth_done", "brain_id": sp.id}
            # Cost for the synth call
            joined_in = "\n".join(m.get("content", "") for m in msgs)
            cc = cost_mod.compute(sp.model, joined_in, "".join(full))
            yield {"type": "cost", "brain_id": sp.id,
                   "cost_cents": cc.cost_cents,
                   "tokens_in": cc.tokens_in, "tokens_out": cc.tokens_out}
        except Exception as e:
            yield {"type": "error", "brain_id": sp.id, "message": str(e)[:300]}
    finally:
        ROLE_CTX.reset(synth_token)
    yield {"type": "final"}


# ---------------------------------------------------------------------------
# ONE ANSWER — all brains deliberate internally; user gets ONE unified reply
# ---------------------------------------------------------------------------
ONE_ANSWER_DELIB_SYSTEM = (
    "Answer the user's question directly and concisely. Other AIs will be "
    "answering the same question in parallel — your reply will be merged "
    "into a single council response. Be specific and useful. Don't preface "
    "with 'I think' or 'as an AI' — just answer."
)

ONE_ANSWER_SYNTH_SYSTEM = (
    "You are the voice of an AI council. Several council members have "
    "already answered the user's question independently — their replies are "
    "given to you below. Produce ONE single answer for the user. "
    "\n\n"
    "Rules:\n"
    "- Speak with the council's collective voice. Don't enumerate who said "
    "what. Don't write 'AI A says X, AI B says Y'.\n"
    "- If the council substantially agrees, give the consensus answer.\n"
    "- If the council disagrees on a meaningful point, briefly note the "
    "disagreement in one sentence, then take the most defensible position.\n"
    "- Match the user's expected length: short questions get short answers.\n"
    "- Don't mention that this is a synthesis or that multiple AIs were involved."
)


async def mode_one_answer(prompt: str, specs: list[BrainSpec],
                          synth_brain: str | None = None,
                          history: list[dict] | None = None, **_
                          ) -> AsyncIterator[dict]:
    """Internal council deliberation, then a single unified answer.

    Phase 1: every selected brain answers in parallel. We CAPTURE their
    replies but suppress chunk events so the user doesn't see the individual
    answers stream — only that deliberation is happening.

    Phase 2: a synthesizer brain merges all replies into one answer, which
    streams to the user as the final response."""
    yield {"type": "phase", "name": "deliberating",
           "label": f"Council deliberating ({len(specs)} brain{'s' if len(specs) > 1 else ''})…"}

    capture: dict[str, str] = {}
    queue: asyncio.Queue = asyncio.Queue()
    workers = []
    msgs_base = _user_msgs(prompt, system=ONE_ANSWER_DELIB_SYSTEM,
                            history=history)
    for s in specs:
        workers.append(asyncio.create_task(
            _drain(s, msgs_base, queue, capture=capture, temperature=0.6)
        ))
    pending = len(workers)
    completed = 0
    while pending > 0:
        ev = await queue.get()
        # Suppress chunk + done events from individual brains — user only
        # sees the unified answer. But still forward cost (so the meter
        # updates) and errors (so failures aren't silent).
        if ev["type"] == "chunk":
            pass  # silently capture
        elif ev["type"] == "done":
            completed += 1
            yield {"type": "deliberation_progress",
                   "brain_id": ev["brain_id"],
                   "label": _brain_label(specs, ev["brain_id"]),
                   "completed": completed, "total": len(specs)}
        elif ev["type"] == "error":
            yield ev
        elif ev["type"] == "cost":
            yield ev
        if ev["type"] in ("done", "error", "cancelled"):
            pending -= 1
    await asyncio.gather(*workers, return_exceptions=True)

    eligible = [(s, capture[s.id]) for s in specs if capture.get(s.id)]
    if not eligible:
        yield {"type": "error", "brain_id": "council",
               "message": "No brains responded — check your API keys."}
        yield {"type": "final"}
        return

    # Pick synthesizer: explicit param > brain assigned 'synthesizer' role >
    # first eligible brain.
    sp: BrainSpec | None = None
    if synth_brain:
        sp = next((s for s in specs if s.id == synth_brain), None)
    if sp is None:
        existing_roles = ROLE_CTX.get() or {}
        sp = next((s for s in specs
                   if existing_roles.get(s.id) == "synthesizer"), None)
    if sp is None:
        sp = eligible[0][0]

    yield {"type": "phase", "name": "answer", "label": "Council answer"}

    synth_input = "\n\n".join(
        f"### Member {i+1}\n{txt.strip()}"
        for i, (s, txt) in enumerate(eligible)
    )
    synth_user = (
        f"User's question:\n{prompt}\n\n"
        f"Council members' independent replies:\n\n{synth_input}\n\n"
        "Now give the user one unified answer."
    )
    msgs = [
        {"role": "system", "content": ONE_ANSWER_SYNTH_SYSTEM},
        {"role": "user", "content": synth_user},
    ]
    msgs = _inject_persona(sp, msgs)

    try:
        full: list[str] = []
        async for chunk in stream_spec(sp, msgs, temperature=0.4):
            yield {"type": "synth", "brain_id": sp.id, "text": chunk}
            full.append(chunk)
        yield {"type": "synth_done", "brain_id": sp.id}
        joined_in = "\n".join(m.get("content", "") for m in msgs)
        cc = cost_mod.compute(sp.model, joined_in, "".join(full))
        yield {"type": "cost", "brain_id": sp.id,
               "cost_cents": cc.cost_cents,
               "tokens_in": cc.tokens_in, "tokens_out": cc.tokens_out}
    except Exception as e:
        yield {"type": "error", "brain_id": sp.id, "message": str(e)[:300]}
    yield {"type": "final"}


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------
MODES = {
    "ask": {"fn": mode_ask, "label": "Ask",
            "description": "Parallel answer from every selected brain."},
    "vote": {"fn": mode_vote, "label": "Vote",
             "description": "YES / NO / UNCERTAIN with one-line reasons; auto-tallied."},
    "debate": {"fn": mode_debate, "label": "Debate",
               "description": "Brains answer, then critique each other and revise."},
    "analyze": {"fn": mode_analyze, "label": "Analyze",
                "description": "Parallel answers + synthesis (agreement/disagreement)."},
    "discuss": {"fn": mode_discuss, "label": "Discuss",
                "description": "Multi-turn chat; every selected brain replies each turn."},
    "cross_examine": {"fn": mode_cross_examine, "label": "Cross-examine",
                      "description": "One brain defends; others prosecute. Catches hallucinations."},
    "roundtable": {"fn": mode_roundtable, "label": "Roundtable",
                   "description": "Each brain speaks in turn, building on the prior speakers."},
    "tournament": {"fn": mode_tournament, "label": "Tournament",
                   "description": "1v1 bracket; a judge brain picks the winner each round."},
    "research": {"fn": mode_research, "label": "Research",
                 "description": "Each brain produces a structured findings brief; a synthesizer merges them into a council report."},
    "one_answer": {"fn": mode_one_answer, "label": "One answer",
                   "description": "All brains deliberate internally; you get a single, unified response."},
}


def list_modes() -> list[dict]:
    return [
        {"id": k, "label": v["label"], "description": v["description"]}
        for k, v in MODES.items()
    ]
