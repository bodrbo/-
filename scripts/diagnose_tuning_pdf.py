#!/usr/bin/env python3
"""Run with the same Python executable that Passenger uses for the application."""
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from modules.pdf_diagnostics import diagnose
if __name__ == '__main__':
    result=diagnose()
    print(json.dumps(result,ensure_ascii=False,indent=2))
    sys.exit(0 if result['ok'] else 1)
