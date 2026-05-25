"""conftest.py — make tools/ + listener/ importable for pytest under tools/.

Lets `cd tools && pytest tests/` work without an explicit `pip install -e .`
on the tools side.
"""
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "listener"))
sys.path.insert(0, str(_ROOT))
