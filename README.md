# Mini-Project Sprint: Multi-Agent Travel Planner

Build a manager-worker travel-planning agent that delegates to flight, hotel, and activity workers, drafts an itinerary, critiques it with Reflexion, and produces a refined final travel plan.

## Prerequisites

- Python 3.12 or newer
- VS Code, JupyterLab, or Jupyter Notebook
- OpenAI API key only if running `DEMO_MODE=live`
- SerpApi key (free plan) for live travel data in `DEMO_MODE=live`
- LangSmith account only if enabling tracing

The default `offline` mode runs without paid APIs using deterministic classroom-safe logic and local sample data.

## Setup

Download or clone this folder, then open a terminal inside the project root.

### Option A: venv

```bash
python -m venv .venv
```

Windows:

```bash
.venv\Scripts\activate
```

macOS/Linux:

```bash
source .venv/bin/activate
```

Install dependencies:

```bash
pip install -r requirements.txt
```

### Option B: conda

```bash
conda create -n travel-planner-agent python=3.12
conda activate travel-planner-agent
pip install -r requirements.txt
```

### Configure environment

```bash
cp .env.sample .env
```

For the first run, keep:

```text
DEMO_MODE=offline
```

For live OpenAI calls, update `.env`:

```text
DEMO_MODE=live
OPENAI_API_KEY=sk-your-key-here
OPENAI_MODEL=gpt-4o-mini
SERPAPI_API_KEY=your-serpapi-key-here
```

### Data sources

| Agent | `offline` | `live` |
|---|---|---|
| Flight | Sample JSON | Google Flights through SerpApi |
| Hotel | Sample JSON | Google Hotels through SerpApi |
| Activity | Sample JSON | Google Maps through SerpApi |

Live mode never uses the sample files. If an API call fails, that part of the plan is left
empty and a warning is shown.

A live plan usually uses 3 or 4 of SerpApi's 250 free monthly searches: 1 for flights, 1 for
hotels (2 if nothing fits the budget), and 1 or 2 for activities. Places are saved in `.cache` for
7 days, so another trip to the same city with the same interests uses about 2. Repeating the same
flight or hotel search within an hour is free.

Include a departure date in live requests, such as "leaving 15 March 2027". Without one, the
manager assumes 30 days from today and lists that as an assumption. Activity ticket prices are
not available from Google Maps, so they are left out of the budget.

## How to run

### Guided teaching notebook

```bash
jupyter notebook notebook.ipynb
```

Run cells from top to bottom. The notebook starts in offline mode unless `.env` says otherwise.

### Web page (React)

Needs Node.js 20.19 or newer. Build the page once:

```bash
cd frontend
npm install
npm run build
cd ..
```

Then start the app and open http://localhost:8000:

```bash
python server.py
```

To edit the page with live reload, keep `python server.py` running, run `npm run dev` in
`frontend` in a second terminal, and open the address it prints.

### Command-line demo

```bash
python main.py
```

Print the complete manager-worker trace:

```bash
python main.py --show-trace
```

Use a custom request:

```bash
python main.py --request "Plan a 3-day Singapore trip from Mumbai for one person. Focus on food and culture, avoid premium hotels."
```

Force live mode for a run:

```bash
python main.py --demo-mode live
```

## What each file does

- `notebook.ipynb` — guided practical walkthrough for live teaching
- `server.py` — web API used by the React page
- `frontend/src/App.jsx` — the React page
- `frontend/src/AgentScreen.jsx` — mini screen that shows the agents' steps live
- `frontend/src/PlaceInput.jsx` and `places.js` — city suggestions from the free Open-Meteo API (non-commercial use)
- `frontend/src/TripOptions.jsx` — the options form, which builds a prompt from its fields
- `main.py` — command-line runner for the complete pipeline
- `agents/manager.py` — manager agent that extracts requirements, delegates, synthesises, and refines
- `agents/workers.py` — flight, hotel, and activity worker agents
- `agents/critic.py` — Reflexion-style critic
- `tools/flight_search.py` — live flight search through SerpApi
- `tools/hotel_search.py` — live hotel search through SerpApi
- `tools/activity_search.py` — live activity search through SerpApi
- `tools/serpapi_client.py` — shared API client and error handling
- `tools/travel_tools.py` — local deterministic search tools over sample data
- `utils.py` — environment loading, OpenAI wrapper, JSON helpers
- `data/sample_flights.json` — simulated flight inventory
- `data/sample_hotels.json` — simulated hotel inventory
- `data/sample_activities.json` — simulated activity inventory
- `data/demo_requests.json` — sample classroom prompts
- `prompts/prompt_contracts.md` — agent input/output contracts
- `outputs/sample_run_offline.md` — expected output shape
- `.env.sample` — environment variable template
- `trainer_guide.md` — trainer flow, timing, questions, and troubleshooting

## Expected output

A successful run prints:

1. A structured requirement extraction
2. Worker outputs with ReAct-style traces
3. A draft itinerary
4. A critic report
5. A refined final itinerary
6. Changes made after critique

Offline mode gives deterministic results. Live mode may produce different wording and ranking explanations while staying grounded in the worker data.

## Estimated API cost

Offline mode costs ₹0.

Live mode uses approximately 5–7 compact OpenAI calls over small search results. With `gpt-4o-mini`, a full demo run is designed to remain well below the session target cost. Keep sample data small during class to avoid unnecessary token usage.

## Troubleshooting

### `OPENAI_API_KEY is missing`

Either add a valid key to `.env` or set:

```text
DEMO_MODE=offline
```

### `ModuleNotFoundError`

Confirm the virtual environment is activated and dependencies are installed:

```bash
pip install -r requirements.txt
```

### No matching flights or hotels

In offline mode, the local dataset is intentionally small. Use one of the included demo requests or add new records to the JSON files.

### LangSmith traces not appearing

Check that:

```text
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=...
LANGSMITH_PROJECT=...
```

Then run in `DEMO_MODE=live`.

## Further reading

- OpenAI Python SDK documentation: https://github.com/openai/openai-python
- LangSmith tracing documentation: https://docs.smith.langchain.com/
- ReAct prompting paper: https://arxiv.org/abs/2210.03629
- Reflexion paper: https://arxiv.org/abs/2303.11366
- Expedia in ChatGPT product page: https://www.expedia.com/product/expedia-in-chatgpt/
- Booking.com and OpenAI case study: https://openai.com/index/booking-com/
