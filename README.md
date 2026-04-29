# AI Council

A local web app to run a council of up to 10 LLMs side-by-side. Plug in your API keys, pick brains, and ask anything. The council can answer in parallel, debate, vote, cross-examine, run a tournament, take the witness stand, and more.

> **Local-first.** Your keys live at `~/.aicouncil/keys.json` (chmod 600). They are sent only to the AI provider they belong to. No telemetry, no cloud, no account.

## Why this and not Poe / OpenRouter / ChatHub

Most multi-AI tools just fan out a prompt and show responses side-by-side. AI Council is built around **structured multi-AI reasoning**:

- **10 council modes** — not just chat. Ask, Vote, Debate, Analyze (with synthesis), Discuss, Cross-examine, Roundtable, Tournament bracket, Research (structured findings briefs), and **One Answer** (silent deliberation → single unified reply).
- **Honesty directive** — global preset injected into every brain on every call: no flattery, no hedging, no lazy boilerplate, admit when you don't know. Editable in Settings.
- **Brain Profiles** — give each brain a one-line persona ("optimist", "skeptic", "pragmatist") that gets prepended to every system prompt for that brain. Always-on per brain.
- **Agent Roles** — distinct from profiles: assign each brain a structured job for THIS query (Researcher, Critic, Synthesizer, Editor, Devil's Advocate, Strategist, Implementer, Domain Expert, Skeptic, Translator, Quant, Mediator, plus your own custom roles). Profile + role can stack.
- **Custom slots** — 6 fixed brand slots (ChatGPT, Gemini, Perplexity, DeepSeek, Qwen, Kimi) plus 4 user-configurable slots that speak OpenAI-, Anthropic-, or Gemini-compatible APIs (Claude, OpenRouter, Ollama, LM Studio, Together, Groq, etc.).
- **Persistent sessions** with full transcripts, search, cost tracking.
- **Live cost meter** — running token + USD total per session, computed from each provider's current pricing.
- **Templates library** — 10 curated prompts (code review, contract review, business decision, red-team-my-idea, security audit, investment thesis, etc.) plus user-saved templates.
- **Command palette** (`⌘K`) — fast keyboard-first navigation.

## The 10 modes

| Mode | What it does |
|---|---|
| **Ask** | Parallel answer from every selected brain. |
| **Vote** | YES / NO / UNCERTAIN with one-line reasons; auto-tallied. |
| **Debate** | Brains answer, then critique each other (each brain only sees the OTHERS' answers) and revise across N rounds. |
| **Analyze** | Parallel answers + a synthesizer brain that extracts agreements/disagreements. |
| **Discuss** | Multi-turn chat where every selected brain replies each turn. |
| **Cross-examine** | One brain defends; the others ask one challenging question each. Defender rebuts. |
| **Roundtable** | Each brain speaks in turn, building on what previous brains said. |
| **Tournament** | 1v1 elimination bracket. A judge brain picks the winner of each match. |
| **Research** | Each brain produces a structured findings brief (Background, Findings, Sources, Open Questions, Confidence). A synthesizer merges them into a unified council report with consensus/disputed/unique sections. |
| **One Answer** | All selected brains deliberate **silently** behind the scenes, then a synthesizer brain produces ONE unified response. You don't see the individual replies — just the council's collective voice. |

## Agent Roles

Click **⚑ Assign roles** above the composer to assign each selected brain a job for this query. Roles compose with the mode — e.g., in **Debate** mode, a brain assigned the **Critic** role will lead with the most aggressive critique; in **Research** mode, brains default to **Researcher** but you can override one to **Critic** to get a contrarian's brief.

12 built-in roles ship with the app:

| Role | Job |
|---|---|
| Researcher | Gather facts, cite sources, flag uncertain claims |
| Critic | Find flaws and weak reasoning |
| Synthesizer | Merge multiple inputs into one coherent output |
| Editor | Refine for clarity, voice, structure, pacing |
| Devil's Advocate | Argue the opposite of the apparent answer |
| Strategist | Long-horizon, second-order thinking |
| Implementer | What can ship next week — concrete, no theory |
| Domain Expert | Deep technical knowledge in a specific field |
| Skeptic | Demand evidence; assume claims are wrong |
| Translator | Explain technical content to non-experts |
| Quant | Numbers, probabilities, expected value |
| Mediator | Find common ground between conflicting positions |

Define your own custom roles in **Settings → Agent roles**. Save current assignments as your default for those brains, or assign per-query.

## Quick start

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Run
./run.sh
# or:
python -m aicouncil

# 3. Browser opens at http://127.0.0.1:4747/
# 4. Click Settings, paste at least one API key, return, ask anything.
```

## Supported brains (out of the box)

| Brand | Default model | Get a key |
|---|---|---|
| ChatGPT | `gpt-4o-mini` | https://platform.openai.com/api-keys |
| Gemini | `gemini-2.5-flash` | https://aistudio.google.com/apikey |
| Perplexity | `sonar` | https://www.perplexity.ai/settings/api |
| DeepSeek | `deepseek-chat` | https://platform.deepseek.com/api_keys |
| Qwen | `qwen-plus` | https://dashscope.console.aliyun.com/apiKey |
| Kimi | `moonshot-v1-8k` | https://platform.moonshot.ai/console/api-keys |

Plus 4 custom slots that accept any **OpenAI-compatible**, **Anthropic-compatible**, or **Gemini-compatible** endpoint. Common picks:
- **Claude** — Anthropic-compatible, `https://api.anthropic.com/v1/messages`, model `claude-sonnet-4-5`
- **OpenRouter** — OpenAI-compatible, `https://openrouter.ai/api/v1/chat/completions`, any of their models
- **Ollama** — OpenAI-compatible, `http://localhost:11434/v1/chat/completions`, e.g. `llama3.1:8b`
- **LM Studio** — OpenAI-compatible, `http://localhost:1234/v1/chat/completions`

## Storage

Everything is local under `~/.aicouncil/`:

- `keys.json` — API keys for the 6 fixed slots (chmod 600)
- `custom_slots.json` — your 4 custom slots, with their URLs/models/keys (chmod 600)
- `profiles.json` — brain personas
- `roles.json` — your custom agent roles
- `prefs.json` — UI preferences, model overrides, default role assignments, debate rounds, theme
- `history.db` — SQLite database of all sessions and turns
- `templates.json` — your saved custom templates

## Keyboard shortcuts

| Shortcut | Action |
|---|---|
| `⌘↵` / `Ctrl↵` | Send |
| `⌘K` | Command palette |
| `⌘N` | New session |
| `⌘T` | Open templates |
| `⌘E` | Export latest turn |
| `Esc` | Close any drawer/modal/palette |

## Cost tracking

The footer of the sidebar shows your **all-time** session/token/cost totals. The topbar shows your **current session** running cost. Per-turn cost appears beside each turn. Per-brain cost appears in each response card.

Pricing is best-effort — provider prices drift. We use whatever the provider returns in `usage` if present, otherwise estimate from chars/4. Treat the dashboard as an estimate, not an audit.

## Built with consultation from a real AI council

This product was designed in part by polling Claude, ChatGPT, DeepSeek, Perplexity, Kimi, Qwen, and Gemini directly about what would make a multi-AI tool actually valuable. The killer ideas — **session forking**, **brain personas**, **vote weighting**, **claim-by-claim verification**, **tournament brackets**, **Socratic probing** — came from the brains themselves.

## Free vs Pro

**Free** — fully functional. Every mode, every brain (6 fixed + 4 custom slots),
multi-modal upload, sessions, search, profiles, the honesty directive,
and all 12 built-in roles + 9 built-in templates.

**Pro ($20 lifetime, via Gumroad)** unlocks:
- **Custom agent roles** — define your own (e.g. "Pessimistic Lawyer", "VC Partner")
- **Custom prompt templates** — save your own
- **AI Arena** — head-to-head games (Riddles, Trivia, Speed Math) with persistent leaderboard
- (planned) Cloud sync between devices
- Priority email support

**[Buy Pro — $20 →](https://kishin1.gumroad.com/l/zqfoj)**

The license check hits Gumroad's `/v2/licenses/verify` endpoint and
caches the result locally for 7 days. Settings → License lets you
activate, deactivate, or re-validate.

### For developers running locally

Set `AICOUNCIL_LICENSE_BYPASS=true` to treat your install as Pro without
a license key:

```bash
AICOUNCIL_LICENSE_BYPASS=true python -m aicouncil
```

### Setting up your storefront (if forking)

1. Create a Gumroad account and a "License" product priced at $20
2. After publishing, note the product permalink (the slug after `/l/` in the
   buy URL — e.g. `zqfoj` in `kishin1.gumroad.com/l/zqfoj`)
3. Set the `GUMROAD_PRODUCT_ID` env var to that permalink, and
   `GUMROAD_BUY_URL` to the full buy URL
4. Customers buy → Gumroad emails the auto-generated license key →
   they paste into Settings → License

## License (the legal one)

MIT.
