import os, sys, time, subprocess, signal
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "backend"))
from tests.ephemeral_postgres import ephemeral_test_database

cm = ephemeral_test_database()
ctx = cm.__enter__()
url = os.environ["TEST_DATABASE_URL"]
print("TEST_DATABASE_URL=" + url, flush=True)
# start uvicorn
proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8010"], cwd=os.path.join(os.path.dirname(__file__), "..", "..", "backend"), env=os.environ)
print("BACKEND_PID=" + str(proc.pid), flush=True)
try:
    proc.wait()
except KeyboardInterrupt:
    proc.terminate()
    proc.wait()
cm.__exit__(None, None, None)
