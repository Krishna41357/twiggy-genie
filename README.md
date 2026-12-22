# Twiggy Genie

Order food from any AI assistant, safely. Built for India AI Open, Round 2 (AI Engineer, Build).

| Part | Status |
| --- | --- |
| Commerce API (`/api`) | Done |
| MCP server (`/mcp`), 8 required tools plus `update_cart_item` | Done |
| Guardrails enforced on the server | Done |
| Genie agent and web app (`/`), with live order tracking | Done |
| Evals | Next |

How it works, module by module: [ARCHITECTURE.md](ARCHITECTURE.md).

## Run it

With Docker: `docker compose up --build`, then open http://localhost:8000. The API docs are at `/docs`.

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

Tests use a second, empty database, which they wipe on each run:

```bash
createdb twiggy_test
TEST_DATABASE_URL=postgresql://twiggy:twiggy@localhost:5432/twiggy_test uv run pytest
```

## Get a test token

```bash
curl -X POST http://localhost:8000/api/eval/token \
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
npx @modelcontextprotocol/inspector --cli http://localhost:8000/mcp --transport http \
  --header "Authorization: Bearer $TOKEN" --method tools/list
```

Or run `npx @modelcontextprotocol/inspector`, choose Streamable HTTP, enter the `/mcp` URL and add
the `Authorization` header.

**Cursor** (`.cursor/mcp.json`)

```json
{
  "mcpServers": {
    "twiggy": {
      "url": "http://localhost:8000/mcp",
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
      "args": ["-y", "mcp-remote", "http://localhost:8000/mcp", "--header", "Authorization:${AUTH}"],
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
| `track_order` | `order_id` | |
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

## Deploy

`render.yaml` deploys everything on Render. Set `DATABASE_URL` to a Neon connection string; the
JWT secret is generated. Set the three `LLM_*` values for Genie. One service runs the API, MCP and
the web app. Each start applies migrations and reloads the dataset.
