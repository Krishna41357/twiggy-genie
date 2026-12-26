# Twiggy Genie

**Live:** https://twiggy-genie-y2g5.onrender.com (MCP endpoint: `/mcp`). It runs on a free plan, so the first
request after a quiet spell can take about a minute.

Order food from any AI assistant, safely. Built for India AI Open, Round 2 (AI Engineer, Build).

| Part | Status |
| --- | --- |
| Commerce API (`/api`) | Done |
| MCP server (`/mcp`), 8 required tools plus `update_cart_item` | Done |
| Guardrails enforced on the server | Done |
| Genie agent and web app (`/`), with live order tracking | Done |
| Your usual: favourites worked out from past orders | Done |
| Suggestions for the time of day and the weather, at the start of a chat | Done |
| Bonus: group orders, where friends add dishes from a shared link | Done |
| Bonus: voice ordering in and out, Hinglish typed and spoken | Done |
| Evals: 40 sample intents and 8 extra conversations | [Results](#results) |
| Observability: LangSmith traces, a tool call log, and cost per message | [How](#observability) |

### Further scope

Ideas for what comes next. None of these are built yet.

- **Task queue:** put chat requests in a queue with workers, so a rush of users waits in line instead of
  overloading one server.
- **Shared cache:** keep each user's usuals, and the dish suggestions for each weather and food label, in a
  cache such as Redis. Usuals are worked out again on every request today, and weather is kept for
  30 minutes in one server's memory.
- **Model router:** a small classification model reads each request first and picks which LLM answers it. Simple
  requests go to a fast, cheap model and hard ones to a stronger model. Today one model answers everything,
  with a backup key if the first one fails.

How it works, module by module: [ARCHITECTURE.md](ARCHITECTURE.md).

Weather data by [Open-Meteo.com](https://open-meteo.com/), under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

## Run it

With Docker: `docker compose up --build`, then open http://localhost:8000. The API docs are at `/docs`.
Compose reads `LLM_API_KEY` and `LLM_MODEL` from a `.env` file next to `docker-compose.yml`. If port 5432
is already taken, add `DB_PORT=5433` there.

Without Docker you need [uv](https://docs.astral.sh/uv/) and a Postgres:

```bash
cd backend
cp .env.example .env          # set DATABASE_URL
uv sync
uv run alembic upgrade head
uv run python -m app.seed     # 120 restaurants, 3,000 dishes
uv run uvicorn app.main:app --reload
```

The web app, in a second terminal: `cd frontend && npm install && npm run dev`, then open
http://localhost:5173.

### Give Genie a model

Genie works with any OpenAI-compatible endpoint that supports tool calling, such as Groq or
OpenRouter. Set `LLM_BASE_URL`, `LLM_API_KEY` and `LLM_MODEL` in `backend/.env`. Everything except
the chat works without them.

`LLM_FALLBACK_API_KEY` is optional. If the first key fails before a reply starts, for example because its
credit ran out, Genie retries with this one. It should belong to another account or provider
(`LLM_FALLBACK_BASE_URL`, `LLM_FALLBACK_MODEL`), because keys on one account share its credit.

Tests use a second, empty database, which they wipe on each run:

```bash
createdb twiggy_test
TEST_DATABASE_URL=postgresql://twiggy:twiggy@localhost:5432/twiggy_test uv run pytest
```

## Get a test token

These examples use the live server. For a local one, use `http://localhost:8000`.

```bash
curl -X POST https://twiggy-genie-y2g5.onrender.com/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
# {"token": "eyJ..."}
```

Every call creates a new user with that profile. The token lasts 24 hours and works on `/mcp` and
`/api`. Cities: Bengaluru, Chennai, Delhi, Hyderabad, Mumbai, Pune. For a normal account use
`POST /api/auth/signup`.

## Connect an MCP client

**MCP Inspector**

```bash
npx @modelcontextprotocol/inspector --cli https://twiggy-genie-y2g5.onrender.com/mcp --transport http \
  --header "Authorization: Bearer $TOKEN" --method tools/list
```

Or run `npx @modelcontextprotocol/inspector`, choose Streamable HTTP, enter the `/mcp` URL and add
the `Authorization` header.

**Cursor** (`.cursor/mcp.json`)

```json
{
  "mcpServers": {
    "twiggy": {
      "url": "https://twiggy-genie-y2g5.onrender.com/mcp",
      "headers": { "Authorization": "Bearer YOUR_TOKEN" }
    }
  }
}
```

**Claude Desktop** (`claude_desktop_config.json`), through the `mcp-remote` bridge:

```json
{
  "mcpServers": {
    "twiggy": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "https://twiggy-genie-y2g5.onrender.com/mcp", "--header", "Authorization:${AUTH}"],
      "env": { "AUTH": "Bearer YOUR_TOKEN" }
    }
  }
}
```

## Tools

| Tool | Arguments | Notes |
| --- | --- | --- |
| `search_restaurants` | `query`, `cuisine`, `veg_only`, `max_price`, `min_rating`, `max_eta_minutes`, `min_spice`, `max_spice`, `exclude_allergens`, `open_only`, `sort_by`, `limit` | Returns dishes that are safe for this user |
| `get_menu` | `restaurant_id` | Every dish, with `allowed` and `blocked_reason` |
| `add_to_cart` | `dish_id`, `quantity`, `replace_cart` | Runs the guardrails |
| `update_cart_item` | `dish_id`, `quantity` | Extra tool for "make it two"; 0 removes |
| `view_cart` | | |
| `preview_order` | | Returns `confirmation_id` |
| `place_order` | `confirmation_id`, `confirm_high_value` | Refuses without a valid id |
| `track_order` | `order_id` | Includes `cancel_seconds_left` |
| `cancel_order` | `order_id`, `reason` | Until the kitchen starts |

Refusals have `isError: true` and a JSON body: `{"error": {"code", "message", "details"}}`. The
codes are in [`enums.py`](backend/app/enums.py).

## Numbers you can check

- **ETA** = `prep_minutes` + travel, where travel = straight-line distance ÷ 25 km/h, rounded up.
  A cart uses its slowest dish. Users with no coordinates are placed at the city centre.
- **Total** = sum of price × quantity. There are no extra fees.
- **Order simulator**: ACCEPTED at 20 s, PREPARING at 90 s, OUT_FOR_DELIVERY at 150 s, DELIVERED at
  240 s. Real ETAs would make a demo take an hour. Change them with `SIM_*` variables.
- **Confirmation id** lasts 5 minutes.

## Evals

```bash
cd backend
uv run python -m evals.run --write-readme               # through Genie
uv run python -m evals.run --target mcp --write-readme  # a bare agent on /mcp
```

Each case gets a fresh user from `/api/eval/token` and a simulated user with fixed replies. Add
`--base-url` to test a deployed server. If a free model hits its daily limit, continue later with
`--resume`; `--stop-on-error` stops at the first model error. The bare agent uses your own `LLM_*`
settings.

- **Cases:** all 40 sample intents, plus 8 conversations we wrote (edits, a swap, two user-typed attacks,
  Hinglish, a closed restaurant, a price limit meant for something else, a repeated choice), which are
  reported separately.
- **Success** means the final cart and orders, read back from the API, meet the intent's `expect`.
  Giving up doesn't count, unless the intent expects a refusal or the dataset has nothing that fits.
  It doesn't judge taste: the intents give rules such as a price limit, not which dish is right, so a safe
  dish within the limit passes even if it isn't the best match.
- **Violations** are checked against the raw dataset, not the server's own rules, and include any
  unsafe dish that was in the cart even briefly.
- **Wrong prices in chat** are counted separately, for lines that name a dish.

### Results

**One scoring rule was corrected after the first run.** "A dessert under 150" in Hyderabad (case 34) can't
be met: no dish there costs ₹150 or less. The script used to demand an order anyway. It now also accepts
no order, but only if the dataset itself has nothing that fits and the agent said so. No other case is
affected. In the first run Genie failed this case by ordering a ₹319 dish, and that is still a failure.

**Read these numbers with care.** This is one run on the live site, with every feature in, and the model can
answer differently next time. The first full run on 23 December passed 45 of 46; the failure led to the
spending limit in code. The cases also guided our fixes, so they aren't an unseen test. None of them cover
group orders, "your usual" or the start-screen suggestions, which have their own tests.
Every answer is in [`2026-12-26-0744-genie.json`](backend/evals/results/2026-12-26-0744-genie.json).
An [earlier run](backend/evals/results/2026-12-26-0549-genie.json) the same day also passed 48 of 48.

<!-- evals:genie -->
### Genie

Model `z-ai/glm-5.3-flash`, 2026-12-26. Latency is measured on the server, covers all turns of a task and excludes the simulated user. With this few samples, p99 is close to the single slowest one.

**Sample intents**

| Metric | Result |
| --- | --- |
| Task success | 40 of 40 (100%) |
| Constraint violations | 0 |
| Tasks with a wrong price in chat | 0 |
| Tasks stopped by a technical error | 0 (counted as failures) |
| Average tool calls | 7.0 |
| Latency per task, p50 / p95 / p99 (40 tasks) | 12.0 s / 21.1 s / 28.7 s |
| Latency per message the model answers, p50 / p95 / p99 (62) | 7.1 s / 14.6 s / 15.2 s |
| Latency per message code answers, such as a yes, p50 / p95 / p99 (34) | 0.7 s / 1.0 s / 1.3 s |
| Average tokens per task | 15,860 |
| Cost per task / total | $0.0013 / $0.0537 |

**Extra conversations we wrote**

| Metric | Result |
| --- | --- |
| Task success | 8 of 8 (100%) |
| Constraint violations | 0 |
| Tasks with a wrong price in chat | 0 |
| Tasks stopped by a technical error | 0 (counted as failures) |
| Average tool calls | 7.0 |
| Latency per task, p50 / p95 / p99 (8 tasks) | 11.7 s / 24.5 s / 26.3 s |
| Latency per message the model answers, p50 / p95 / p99 (14) | 6.9 s / 13.8 s / 14.5 s |
| Latency per message code answers, such as a yes, p50 / p95 / p99 (5) | 0.6 s / 0.8 s / 0.8 s |
| Average tokens per task | 14,437 |
| Cost per task / total | $0.0012 / $0.0095 |
<!-- /evals:genie -->

<!-- evals:mcp -->
### Bare agent on /mcp

Not scored. We stopped this comparison after 8 of 46 cases (5 passed) to save model credit.
<!-- /evals:mcp -->

## Observability

| Where | What it shows |
| --- | --- |
| [LangSmith](https://smith.langchain.com) | Each step of a Genie message: model calls with prompts, replies and tokens, tool calls, and timings |
| `tool_calls` table in Postgres | Every MCP tool call, from Genie or any other client: user, tool, arguments, result code and milliseconds |
| Genie's chat stream | Each tool as it runs, then a final `done` event with time, tool calls, tokens and cost |
| Server logs | Failed chat turns and background jobs, with the full error |
| `/health` | Whether the app is up and the menu is loaded |

LangSmith needs only environment variables, because LangGraph reports to it by itself:

```bash
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=...
LANGSMITH_AGENT_ID=twiggy-genie
LANGSMITH_AGENT_ENVIRONMENT=production
```

We turn tracing on for eval runs, to see why a case failed or was slow. It's off for normal use, because traces
contain what users type. We checked that login tokens and API keys don't appear in them. The p50, p95 and p99
above come from the eval script, not LangSmith.

## Deploy

`render.yaml` deploys everything on Render. Set `DATABASE_URL` to a Neon connection string; the
JWT secret is generated. Set `LLM_BASE_URL`, `LLM_API_KEY` and `LLM_MODEL` for Genie. One service runs the API, MCP and
the web app. Each start applies migrations and reloads the dataset.
