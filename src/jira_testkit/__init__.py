import os
from pathlib import Path

__all__ = ["__version__"]

__version__ = "0.1.0"

# Convenience for scripts run without pytest's pythonpath setting.
if str(Path(__file__).resolve().parents[1]) not in os.sys.path:  # pragma: no cover
    os.sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
