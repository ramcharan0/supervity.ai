# Discord Stock Request Bot

This bot listens to one Discord channel and forwards stock ticker/company requests to a workflow API (for example, Supervity Operator API or n8n webhook).

## What it does

- Watches one channel name (default: `ticker-req`)
- Extracts likely ticker symbols (example: `$AAPL`, `TSLA`)
- Accepts company names and verifies they are stock-market listed
- Sends request payload to your workflow endpoint

## Setup

1. Create a Discord application and bot in the Discord Developer Portal.
2. Enable **Message Content Intent** for the bot.
3. Invite the bot to your server with `Read Messages`, `Read Message History`, `Send Messages`, and `Add Reactions` permissions.
4. Install dependencies:

```bash
pip install -r requirements.txt
```

5. Create/update `.env`:

```env
DISCORD_BOT_TOKEN=your_discord_bot_token
WATCH_CHANNEL_NAME=ticker-req
WORKFLOW_WEBHOOK_URL=https://auto-workflow-api.supervity.ai/api/v1/workflow-runs/execute/stream
WORKFLOW_REQUEST_MODE=multipart
WORKFLOW_AUTH_BEARER_TOKEN=your_keycloak_access_token
WORKFLOW_X_SOURCE=v1
WORKFLOW_ID=your_workflow_id
WORKFLOW_PAYLOAD_FIELD=
WORKFLOW_API_KEY=
LOG_LEVEL=INFO
```

6. Run:

```bash
python bot.py
```

## Example request payload content

```json
{
  "event": "stock_ticker_request",
  "timestamp": "2026-03-29T12:34:56.123456+00:00",
  "guild_id": "1234567890",
  "guild_name": "My Server",
  "channel_id": "1234567890",
  "channel_name": "request-ticker",
  "message_id": "1234567890",
  "author_id": "1234567890",
  "author_name": "user#0001",
  "content": "Can you analyze Apple and $AAPL?",
  "entities": {
    "input": {
      "tickers": ["AAPL"],
      "company_names": ["Apple"]
    },
    "validated": {
      "listed_entities": [
        {
          "ticker": "AAPL",
          "company_name": "Apple Inc.",
          "exchange": "NasdaqGS",
          "source_query": "AAPL"
        }
      ],
      "unmatched_tickers": [],
      "unmatched_company_names": []
    }
  }
}
```

## Supervity workflow input mapping

When `WORKFLOW_REQUEST_MODE=multipart`, the bot sends form fields in this format:

- `workflowId`
- `inputs[ticker_list]` (comma-separated tickers, e.g. `AAPL, AMZN, GOOGL`)
- `inputs[message]`
- `inputs[tickers]` (JSON array string)
- `inputs[company_names]` (JSON array string)
- `inputs[channel_name]`
- `inputs[author_name]`
- `inputs[author_id]`
- `inputs[guild_name]`

Equivalent cURL pattern:

```bash
curl -X POST "$WORKFLOW_WEBHOOK_URL" \
  -H "Authorization: Bearer $SUPERVITY_TOKEN" \
  -H "x-source: v1" \
  -F "workflowId=$WORKFLOW_ID" \
  -F "inputs[ticker_list]=ORCL, AMZN" \
  -F "inputs[message]=Analyze ORCL Oracle" \
  -F "inputs[tickers]=[\"ORCL\"]" \
  -F "inputs[company_names]=[\"Oracle Corporation\"]"
```

## Notes

- Channel name matching is case-insensitive and normalizes spaces/underscores to hyphens.
- If forwarding succeeds, the bot reacts with ✅. On failure, it reacts with ❌.
- If no workflow URL is configured, it still replies in Discord but does not forward.
- In multipart mode, only `workflowId` is sent by default. Set `WORKFLOW_PAYLOAD_FIELD` only if your operator expects a JSON payload field.
