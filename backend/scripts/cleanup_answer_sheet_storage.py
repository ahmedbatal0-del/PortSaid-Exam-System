"""Dry-run-first cleanup for answer-sheet files not referenced by PostgreSQL.

Run from the repository root:
  python -m backend.scripts.cleanup_answer_sheet_storage
  python -m backend.scripts.cleanup_answer_sheet_storage --apply

The script never deletes files unless --apply is explicitly supplied.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import psycopg

from backend.app.config import settings


def find_orphan_files(
    storage_root: Path, referenced_keys: set[str], older_than_epoch: float
) -> list[Path]:
    root = storage_root.resolve(strict=True)
    candidates: list[Path] = []
    for path in root.rglob("*"):
        try:
            if path.is_symlink() or not path.is_file():
                continue
            resolved = path.resolve(strict=True)
            if root not in resolved.parents:
                continue
            relative_key = path.relative_to(root).as_posix()
            if relative_key in referenced_keys:
                continue
            if path.stat().st_mtime <= older_than_epoch:
                candidates.append(path)
        except FileNotFoundError:
            continue
    return candidates


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply", action="store_true",
        help="Actually delete eligible orphan files (default is dry-run).",
    )
    parser.add_argument(
        "--older-than-hours", type=float, default=24.0,
        help="Minimum file age before cleanup; default: 24 hours.",
    )
    args = parser.parse_args()
    if args.older_than_hours < 1:
        parser.error("--older-than-hours must be at least 1")
    root = Path(settings.answer_sheet_storage_dir)
    if not root.exists():
        print(f"Storage directory does not exist; nothing to clean: {root}")
        return 0
    if root.is_symlink() or not root.is_dir():
        print("Refusing cleanup: storage root must be a real directory.", file=sys.stderr)
        return 2

    # Fail closed: do not inspect/delete anything if PostgreSQL cannot be queried.
    try:
        with psycopg.connect(settings.database_url, connect_timeout=5) as connection:
            rows = connection.execute(
                "SELECT image_storage_key FROM answer_sheets "
                "WHERE image_storage_key IS NOT NULL"
            ).fetchall()
        referenced = {row[0] for row in rows}
    except Exception as exc:
        print(f"Could not read referenced files from PostgreSQL; no files deleted: {exc}", file=sys.stderr)
        return 2

    cutoff = time.time() - args.older_than_hours * 3600
    candidates = find_orphan_files(root, referenced, cutoff)
    mode = "APPLY" if args.apply else "DRY-RUN"
    print(f"Mode: {mode}; candidates: {len(candidates)}; grace period: {args.older_than_hours:g}h")
    for path in candidates:
        print(path.relative_to(root).as_posix())
        if args.apply:
            try:
                path.unlink()
            except OSError as exc:
                print(f"Could not delete {path}: {exc}", file=sys.stderr)
                return 1
    if not args.apply:
        print("No files were deleted. Re-run with --apply only after reviewing the list.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
