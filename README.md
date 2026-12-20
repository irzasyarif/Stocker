# Stocker

Flask web app that fetches tweets for a stock ticker, scores each tweet with a local Twitter RoBERTa sentiment model, and generates AI trading advice from the sentiment summary.

## Layout

- `app.py` - Flask entry point
- `templates/` - HTML templates
- `static/` - browser JavaScript and CSS

## Setup

1. Install dependencies from `requirements.txt`.
2. Set `STOCK_BLIPBIRD_API_KEY` in the server environment to opt into Blipbird search. Keep the key out of browser code and version control.
3. Run `python app.py` from the project root.

Open `http://localhost:3000/` in your browser.

TwitterAPI.io has discontinued search (HTTP 410). Both Flask and the Express route in `server/` use the new provider only with this dedicated key. Requests including additional pages may incur charges. Start without a cursor when switching providers. Unset the variable and restart to return to the legacy key file (Express also supports `TWITTERAPI_KEY`). This restores the old configuration, but the retired service will still fail.

Supported query params on `GET /api/tweets/stock`:

- `code` required
- `queryType` `Latest` or `Top`
- `since_time` (Unix seconds)
- `until_time` (Unix seconds)
- `cursor`

The response includes `sentimentSummary` and a `sentiment` object on each tweet. Sentiment labels come from `cardiffnlp/twitter-roberta-base-sentiment-latest`.

## AI Trading Advice

After sentiment analysis, the app uses Qwen2.5-0.5B-Instruct to provide trading advice based on the summary.

**Endpoint:** `POST /api/advice`

**Request body:**

```json
{
  "code": "AAPL",
  "sentimentSummary": {
    "total": 50,
    "positive": 30,
    "negative": 10,
    "neutral": 10
  }
}
```

**Response:**

```json
{
  "code": "AAPL",
  "sentimentSummary": { "total": 50, "positive": 30, "negative": 10, "neutral": 10 },
  "advice": "Based on the strong positive sentiment (60%), this stock appears to have bullish momentum. Consider entering a long position."
}
```
