### Step 1 — Install Python (one-time)
   1. Open this site: https://www.python.org/downloads/
   2. Click the yellow Download Python button.
   3. Run the installer.
   4. Important: at the bottom of the first screen, tick Add python.exe to PATH.
   5. Click Install Now, wait, then Close.
    
To check it worked: press the Windows key, type cmd, open Command Prompt, and type:
        `python --version`
You should see something like Python 3.12.x. If you see a Microsoft Store window instead, Python is not on PATH — reinstall and tick Add python.exe to PATH.

Step 2 — Open the project folder
In the same Command Prompt, paste this and press Enter:


cd C:\Users\MTPC-359\Desktop\Project\meta-trader
This only moves you into the app folder.

Step 3 — Create a small private Python folder (one-time)
Still in that window, paste these one line at a time, press Enter after each:


python -m venv .venv

.venv\Scripts\activate
When it works, the line will start with (.venv). That means you are inside the app’s Python box.

Step 4 — Install the app’s libraries (one-time)

pip install -r requirements.txt
Wait until it finishes (it may take a minute). If you see errors about MetaTrader5, you are not on Windows or Python did not install correctly.

Step 5 — Start the app

python run.py
Leave this window open. Do not close it while you use the app.

You should see text like: Uvicorn running on http://127.0.0.1:8000

Step 6 — Open it in the browser
Open Chrome (or Edge) and go to:

http://127.0.0.1:8000

You should see the Relay screen (Add master, Start copier).

Every time you use it later
You only do the long install once. Next time:

Open Command Prompt
Run:

cd C:\Users\MTPC-359\Desktop\Project\meta-trader
.venv\Scripts\activate
python run.py
Open http://127.0.0.1:8000
To stop the app: click in the Command Prompt window and press Ctrl + C.

Before copying real trades
Open MetaTrader 5 for the master account (keep it logged in).
Open a second MetaTrader 5 install for the slave account, turn Algo Trading ON.
In the website: Add master → Test connection → Add slave → map symbols → keep Dry run on → Start copier.
If you get stuck, tell me the exact error text from the black Command Prompt window.