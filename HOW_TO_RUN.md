# How to Run

.venv\Scripts\activate
python server.py

cd frontend
npm run dev

These commands are for Windows PowerShell. Run them in the project folder
(the one that has `server.py`).

## You need

- Python 3.12 or newer
- Node.js 20.19 or newer (for version 22, use 22.12 or newer)
- An OpenAI API key: https://platform.openai.com/api-keys
- A free SerpApi key: https://serpapi.com/users/sign_up

## First time only

**1. Install the Python packages**

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

**2. Add your API keys**

```powershell
Copy-Item .env.sample .env
notepad .env
```

Set these values in `.env`, then save it:

```text
DEMO_MODE=live
OPENAI_API_KEY=your-openai-key
SERPAPI_API_KEY=your-serpapi-key
```

If you already have a `.env` file, skip the `Copy-Item` command. It would replace your keys.

**3. Build the web page**

```powershell
cd frontend
npm install
npm run build
cd ..
```

## Every time

```powershell
.venv\Scripts\activate
python server.py
```

Open http://localhost:8000 in your browser. Press `Ctrl+C` in the terminal to stop.

## After changing the code

- **Python files:** stop the server with `Ctrl+C`, then run `python server.py` again.
- **React files:** build the page again, then refresh the browser:

```powershell
cd frontend
npm run build
cd ..
```

To see React changes as you save, keep `python server.py` running and use a second terminal:

```powershell
cd frontend
npm run dev
```

Open the address it shows, usually http://localhost:5173.

## Other ways to run

**In the terminal, without the web page**

```powershell
python main.py
python main.py --request "Plan a 3-day trip from Delhi to Dubai for one person, leaving 15 March 2027."
```

**Without API keys, using sample data**

```powershell
python main.py --demo-mode offline
```

**In the notebook**

```powershell
jupyter notebook notebook.ipynb
```

## If something goes wrong

| Problem | What to do |
|---|---|
| PowerShell blocks `activate` | Run `.venv\Scripts\python.exe server.py` instead |
| PowerShell blocks `npm` | Use `npm.cmd` instead of `npm` |
| `ModuleNotFoundError` | Activate `.venv`, then run `pip install -r requirements.txt` |
| `vite` is not recognized | Run `npm install` in the `frontend` folder |
| http://localhost:8000 shows "Not Found" | Build the web page (step 3), then restart the server |
| Port 8000 is already in use | Stop the other `python server.py` with `Ctrl+C` |
| "Could not reach the Python server" | Start `python server.py` |
| "Could not create the plan" | Look at the error in the server terminal, and check the keys in `.env` |

## macOS and Linux

Use these two commands instead. The others are the same.

```bash
source .venv/bin/activate
cp .env.sample .env
```
