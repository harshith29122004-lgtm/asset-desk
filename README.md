# Asset Desk

Asset Desk lets an IT team browse hardware, update device records, and review suggested data corrections. It starts with the 300 synthetic devices from the assignment. The original `devices_setA.csv` is included as `data/devices.csv`.

## Run it

From a clean clone with Docker and the Compose plugin installed:

```sh
docker compose up --build
```

Open [http://localhost:3000](http://localhost:3000). The first startup imports the CSV into SQLite. Subsequent startups use the same database, including edits and review decisions. Run `docker compose down` to stop the app. To reset the exercise to the original CSV, `docker compose down -v` deletes its local database volume.

### Try a correction

1. Search for `AD-1003` in **Inventory**. Open the device and check that its country is `DE`.
2. Open **Data quality**, find the country issue for `AD-1003`, and choose **Suggest a fix**. The card shows the suggested value, reason, and confidence.
3. Approve the suggestion and look up the device again. The country is now `Germany`. To try rejection, choose another suggestion and check that its original value stays in the inventory.
4. Open a serial or warranty issue and use the device form once you have verified the correct value against the original records.

### Use a live model

The default is `AI_MODE=mock`, which returns a deterministic suggestion and runs without a key. For live mode, copy `.env.example` to `.env`, set `AI_MODE=live`, and set `LLM_API_KEY` and `LLM_MODEL` for an OpenAI-compatible provider. The default base URL is OpenRouter. Choose a model that supports JSON responses and set `LLM_BASE_URL` if you use a different provider. Restart with `docker compose up -d` to pick up the new settings. The provider gets the field name, current label, and known canonical value.

## How it works

The Node service serves the browser UI and forwards same-origin API calls to FastAPI. FastAPI reads and writes SQLite. A named volume holds the database and the first-start import runs in a transaction. Filtering uses the stored values so variants such as `DE` are visible during review.

| API | What it does |
| --- | --- |
| `GET /api/devices` | Search, filter, sort, and paginate devices |
| `GET /api/devices/{tag}` | Show a device and its current revision |
| `PATCH /api/devices/{tag}` | Update supplied fields using the current revision |
| `GET /api/summary` | Count devices by status, country, and type |
| `GET /api/quality/issues` | Find inconsistent records and their review status |
| `POST /api/quality/{tag}/{field}/suggest` | Save a pending country or status suggestion |
| `POST /api/quality/suggestions/{id}/decision` | Approve or reject a pending suggestion |

The assistant validates the provider's JSON shape, reason, confidence range, and proposed value against the known mapping for the field. The request times out if the provider stalls. Approval checks the device revision and writes the correction and decision in one transaction. If a device was edited after the suggestion was generated, the reviewer needs a fresh suggestion. Missing and duplicate serials and inverted warranty dates are flagged for manual verification because the CSV cannot establish the right value.

## Tests

```sh
python -m pip install -r backend/requirements.txt pytest==9.2.0
python -m pytest -q backend
```

The suite uses temporary databases and the supplied CSV. Provider tests simulate a valid response, bad values, and a timeout. A local run without Docker is also possible with Python 3.12 and Node 22. Start `python -m uvicorn main:app --app-dir backend` and `node frontend/server.mjs` in separate terminals from the repository root.

## Trade-offs and time

SQLite and a small JavaScript frontend keep setup simple for a local reviewer. The project uses a single shared inventory and has no accounts. For a multi-user deployment, I would add authentication, reviewer identity, audit history for manual edits, and a paginated review queue.

The AI-assisted build and initial verification took approximately 10 minutes. I used ChatGPT Work to plan the implementation, draft and revise the code, build the tests, and edit this README. The application itself uses a language model only when live suggestions are enabled.
