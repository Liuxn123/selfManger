"""Console-free source entry point for the Windows desktop shortcut."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from selfManger.app import main

raise SystemExit(main())
