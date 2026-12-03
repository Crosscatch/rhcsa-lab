"""Isolated API/UI fixture with a stored attempt and no exam guests."""
import os
import sys
from pathlib import Path
import tempfile

import uvicorn

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.database.attempts import Attempts

root=Path(os.environ["RHCSA_STATE_DIR"])
if root.parent != Path(tempfile.gettempdir()) or not root.name.startswith("rhcsa-browser-"):
    raise RuntimeError("Expected isolated browser test state")
db=Attempts(root/"private/attempts.sqlite3")
ident=db.reserve("slice-01","mock")
db.activate(ident,180,{})
uvicorn.run("backend.api.app:app",host="127.0.0.1",port=8000,access_log=False,log_level="warning")
