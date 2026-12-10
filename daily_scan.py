#!/usr/bin/env python3
"""Standalone daily job scanner invoked by macOS LaunchAgent every morning."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.db import init_db
from backend.notifier import notify_after_scan
from backend.sources import run_full_scan


def main() -> int:
    init_db()
    summary = run_full_scan(trigger_type="scheduled")
    notif = notify_after_scan(summary)
    print(
        json.dumps(
            {
                "total_fetched": summary["total_fetched"],
                "new_jobs": summary["new_jobs"],
                "matched_jobs": summary["matched_jobs"],
                "excluded_jobs": summary["excluded_jobs"],
                "notifications": notif,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
