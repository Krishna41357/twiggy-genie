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
| Bonus: voice ordering in and out, Hinglish typed and spoken | Done |
| Evals: 40 sample intents and 8 extra conversations | [Results](#results) |

How it works, module by module: [ARCHITECTURE.md](ARCHITECTURE.md).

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

<!-- evals:genie -->
Not run yet.
<!-- /evals:genie -->

<!-- evals:mcp -->
Not run yet.
<!-- /evals:mcp -->

## Deploy

`render.yaml` deploys everything on Render. Set `DATABASE_URL` to a Neon connection string; the
JWT secret is generated. Set `LLM_BASE_URL`, `LLM_API_KEY` and `LLM_MODEL` for Genie. One service runs the API, MCP and
the web app. Each start applies migrations and reloads the dataset.
