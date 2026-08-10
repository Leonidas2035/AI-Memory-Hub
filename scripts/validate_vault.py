#!/usr/bin/env python3
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ai_memory_hub.cli import main
sys.argv = ["aimemory", "--vault", str(Path(__file__).resolve().parents[1]), "validate"]
main()
