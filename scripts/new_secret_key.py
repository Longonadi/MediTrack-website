"""Generate a new random DJANGO_SECRET_KEY and copy it to the clipboard without printing it.

Run from the project folder:  .\\.venv\\Scripts\\python.exe scripts\\new_secret_key.py
Then paste it as the value of DJANGO_SECRET_KEY in your host's environment settings.
"""
import secrets
import subprocess
import sys

key = secrets.token_urlsafe(50)
if sys.platform == "win32":
    subprocess.run(["clip"], input=key.encode("utf-8"), check=True)
elif sys.platform == "darwin":
    subprocess.run(["pbcopy"], input=key.encode("utf-8"), check=True)
else:
    sys.exit("Clipboard copy is only set up for Windows and macOS. Nothing was printed.")
print("A new secret key is on your clipboard. Paste it as the value of DJANGO_SECRET_KEY.")
