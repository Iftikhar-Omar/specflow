# File: launch_demo.py
# Directory: specflow-reference/
"""Run a disposable demonstration without touching an existing project."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
demo = Path(tempfile.mkdtemp(prefix="specflow-demo-"))
shutil.copytree(here / "demo", demo, dirs_exist_ok=True)
for args in (["init"], ["add", "."], ["-c", "user.name=Demo", "-c", "user.email=demo@invalid",
             "-c", "commit.gpgsign=false", "commit", "-m", "Demo baseline with whitespace bug"]):
    subprocess.run(["git", "-c", "core.hooksPath=" + str(here / "empty-hooks"), *args],
                   cwd=demo, check=True, stdout=subprocess.DEVNULL)
print("Disposable demo repository:", demo, flush=True)
subprocess.run([sys.executable, str(here / "studio.py"), "--repo", str(demo)], check=False)
