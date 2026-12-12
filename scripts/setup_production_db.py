"""Create or update MediTrack's tables in a production PostgreSQL database (for example Vercel/Neon).

Run from the project folder:  .\\.venv\\Scripts\\python.exe scripts\\setup_production_db.py
Paste the database's *unpooled* connection string when asked. Typing is hidden, and the value is
used only by this run: it is not saved, printed or written to any file.
"""
from getpass import getpass
from pathlib import Path
import os
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent

url = getpass("Paste the database's unpooled connection string (hidden), then press Enter: ").strip()
if not url.startswith(("postgres://", "postgresql://")):
    sys.exit("That does not look like a PostgreSQL connection string (it should start with "
             "postgresql://). Nothing was changed.")

env = dict(os.environ, DATABASE_URL=url)
for label, args in (
    ("Creating and updating tables...", ["migrate", "--noinput"]),
    ("Creating the cache table used by the sign-in lockout...", ["createcachetable"]),
):
    print(label, flush=True)
    result = subprocess.run([sys.executable, str(ROOT / "manage.py"), *args], env=env, cwd=ROOT)
    if result.returncode != 0:
        sys.exit("Stopped: the step above failed. Check the message, then run this again.")
print("Done. The production database is ready.")
