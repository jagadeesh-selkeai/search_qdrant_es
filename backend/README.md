# Query Gateway (FastAPI) - Qdrant + Elasticsearch

This service exposes `/apis/*` endpoints to query:
- Qdrant payload fields (exact-first, then fuzzy-ish using Qdrant full-text token matching)
- Elasticsearch fields (`title`, `docid`, `date_of_issue_x`, `collection_name`)

It also provides a Slack slash-command endpoint to trigger queries quickly.

---

## 1) Prerequisites
- Python 3.10+
- Network access to:
  - Qdrant: `QDRANT_API_URL` (dev) / `QDRANT_URL` (prod)
  - Elasticsearch: `DEV_ES_URL` / `PROD_ES_HOST`

---

## 2) Setup
From repository root:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Your environment is loaded from the repo-root `.env`:
- `/apis/*` auth: `APIS_API_KEY` (optional; if empty -> auth disabled)
- Slack signing: `SLACK_SIGNING_SECRET` (optional; if empty -> signature verification skipped)
- Qdrant + Elastic dev/prod connection params

---

## 3) Run the API

```bash
cd backend
uvicorn app.main:app --reload --port 8000
```

Health:
```bash
curl -s http://localhost:8000/apis/health
```

---

## 4) `/apis/query` usage (Exact-first, then fuzzy)

### Request example
Search `title` + `docid` inside year 2025, across all logical collections:

```bash
curl -s -X POST http://localhost:8000/apis/query \
  -H "Content-Type: application/json" \
  -d '{
    "target_env": "dev",
    "mode": "auto",
    "year": 2025,
    "title": "Commercial Banks",
    "docid": "RBI/DOR/2025-26/165 DOR.STR.REC.84/21.04.048/2025-26",
    "limit": 5,
    "export": false
  }'
```

If you enabled `/apis/*` auth, add:
```bash
-H "X-API-Key: $APIS_API_KEY"
```

### “Added this year” (date-only)
If you want only “what got added in this year”, send only `year`:

```bash
curl -s -X POST http://localhost:8000/apis/query \
  -H "Content-Type: application/json" \
  -d '{
    "target_env": "dev",
    "mode": "auto",
    "year": 2025,
    "limit": 10
  }'
```

### Filter to a specific logical collection
Use `collection_name`:
```bash
{
  "collection_name": "master_direction"
}
```
Note: for Qdrant this maps to payload field `document_type`, and for Elasticsearch it maps to ES field `collection_name`.

---

## 5) Export results as a JSON file (download with API key)

### Query with export
```bash
curl -s -X POST http://localhost:8000/apis/query \
  -H "Content-Type: application/json" \
  -d '{
    "target_env": "dev",
    "mode": "auto",
    "year": 2025,
    "title": "Commercial Banks",
    "limit": 5,
    "export": true
  }'
```

The response returns:
- `export_id`
- `export_key`

### Download
```bash
curl -s \
  -H "X-API-Key: $APIS_API_KEY" \
  "http://localhost:8000/apis/exports/<export_id>?export_key=<export_key>"
```

---

## 6) Slack: line-by-line setup for slash command

### Goal
Enable a Slack slash command like:
`/rbiquery env=dev mode=auto year=2025 title="Commercial Banks" limit=5`

FastAPI will:
1. Receive the slash command at `POST /slack/slash-query`
2. Parse arguments
3. Call the `/apis/query` logic internally
4. Reply immediately in Slack (ephemeral message)

### Step-by-step
1. Go to Slack API dashboard: https://api.slack.com/
2. Create a new Slack App
3. Add a “Slash Command”
4. Set:
   - Command: `/rbiquery` (you can choose any)
   - Request URL: `https://<YOUR_PUBLIC_HOST>/slack/slash-query`
     - You must expose your FastAPI to the internet (examples: ngrok, Cloudflare Tunnel, etc.)
   - Short description: `Qdrant+Elastic query`
5. Install the app to your workspace
6. Copy the **Signing Secret** from the Slack App settings
7. Put it in your `.env`:
   - `SLACK_SIGNING_SECRET="<your-signing-secret>"`
8. Restart FastAPI

### Slash command examples
- Exact-first search by title/docid in a year:
  - `/rbiquery env=dev mode=auto year=2025 title="Commercial Banks" docid="RBI/DOR/2025-26/165 ..." limit=5`
- Fuzzy-ish doc number search (via Qdrant MatchText + Elastic wildcard):
  - `/rbiquery env=dev mode=fuzzy docid="RBI/DOR/2025-26/165" limit=5`
- Search using a single `q` (best-effort: searches both title + docid):
  - `/rbiquery env=dev mode=auto q="Commercial Banks 2025" limit=5`

---

## 7) Important notes (so it works the first time)
1. Qdrant fuzzy search here means:
   - `exact` => payload `match.value`
   - `fuzzy` => payload `match.text` (full-text token match, not edit-distance)
2. If Qdrant doesn’t have the right text indexing for `document_title` / `document_number`, fuzzy can be slow or behave like strict matching.
   - Tell me your Qdrant collection name and current indexes and I’ll help you tune the indexing.
3. Elasticsearch query uses:
   - exact docid => `term` on `docid` (keyword)
   - fuzzy docid => `wildcard contains` on `docid`

