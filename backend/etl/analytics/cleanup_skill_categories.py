"""
One-Time / Reusable Skill Name & Category Cleanup (Zero OpenAI Tokens)

Applies the canonical skill name and 1-category-per-skill taxonomy rules from
`backend/etl/analytics/loader.py` directly onto existing `analytics.extracted_skills` rows.

Safety:
  - Dry-run by default (prints planned changes with zero DB writes).
  - Pass `--apply` to execute in a single atomic transaction.
  - Safely resolves `(job_id, skill_name)` UNIQUE conflicts by keeping the highest
    priority row (`required` > `preferred` > NULL, then non-null proficiency).
  - Never touches `raw.jobs`, `staging.jobs`, or `analytics.model_scans`.

Usage (from project root):
    python backend/etl/analytics/cleanup_skill_categories.py
    python backend/etl/analytics/cleanup_skill_categories.py --apply
"""

import argparse
import sys
from collections import Counter, defaultdict
from pathlib import Path

import psycopg2

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.etl.analytics.loader import (
    DB_CONFIG,
    canonicalise_skill_category,
    canonicalise_skill_name,
    truncate,
)

REQ_PRIORITY = {"required": 2, "preferred": 1}


def _row_sort_key(row: tuple) -> tuple:
    """Higher tuple wins when merging duplicate (job_id, skill_name) rows."""
    row_id, _job_id, _old_name, _old_cat, req_type, prof_level = row
    req_score = REQ_PRIORITY.get((req_type or "").lower(), 0)
    prof_score = 1 if prof_level else 0
    return (req_score, prof_score, -row_id)


def run_cleanup(apply: bool = False) -> None:
    conn = psycopg2.connect(**DB_CONFIG)
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT id, job_id, skill_name, skill_category, requirement_type, proficiency_level
                FROM analytics.extracted_skills
                ORDER BY job_id, id
            """)
            rows = cur.fetchall()

        # Pass 1: determine canonical names and tally category counts per canonical name
        prelim = []
        cat_counts: dict[str, Counter] = defaultdict(Counter)
        for row in rows:
            row_id, job_id, old_name, old_cat, req_type, prof_level = row
            new_name = truncate(canonicalise_skill_name(old_name), 255) or old_name
            canon_cat = canonicalise_skill_category(
                new_name, old_cat, live_registry=None
            )
            prelim.append(
                (row_id, job_id, old_name, old_cat, req_type, prof_level, new_name)
            )
            if canon_cat:
                cat_counts[new_name.lower()][canon_cat] += 1

        # Pick 1 deterministic winning category per skill (explicit rule or most frequent category)
        winning_cat: dict[str, str] = {}
        for name_key, counts in cat_counts.items():
            explicit = canonicalise_skill_category(name_key, None, live_registry=None)
            if explicit:
                winning_cat[name_key] = explicit
            else:
                winning_cat[name_key] = sorted(
                    counts.items(), key=lambda item: (-item[1], item[0])
                )[0][0]

        # Group rows per (job_id, new_name_lower) to resolve unique constraint collisions safely
        grouped: dict[tuple[int, str], list[tuple]] = defaultdict(list)
        for item in prelim:
            row_id, job_id, old_name, old_cat, req_type, prof_level, new_name = item
            grouped[(job_id, new_name.lower())].append(item)

        delete_ids: list[int] = []
        updates: list[tuple[int, str, str, str, str]] = []
        name_changes = []
        cat_changes = []

        for (_job_id, name_key), items in grouped.items():
            # Pick keeper by highest priority on raw tuple shape
            items_sorted = sorted(
                items,
                key=lambda it: _row_sort_key(it[:6]),
                reverse=True,
            )
            keeper = items_sorted[0]
            for dup in items_sorted[1:]:
                delete_ids.append(dup[0])

            row_id, _jid, old_name, old_cat, _req, _prof, new_name = keeper
            target_cat = winning_cat.get(name_key, old_cat)
            if old_name != new_name or old_cat != target_cat:
                updates.append((row_id, new_name, target_cat, old_name, old_cat))
                if old_name != new_name:
                    name_changes.append((old_name, new_name))
                if old_cat != target_cat:
                    cat_changes.append((new_name, old_cat, target_cat))

        print(f"Scanned {len(rows)} rows in analytics.extracted_skills.")
        print(f"  Duplicate rows to merge/delete : {len(delete_ids)}")
        print(f"  Surviving rows to update       : {len(updates)}")

        if name_changes:
            print("\nSkill Name Normalisations:")
            for old_n, new_n in sorted(set(name_changes)):
                cnt = sum(1 for a, b in name_changes if a == old_n and b == new_n)
                print(f"  {old_n!r} -> {new_n!r} ({cnt} rows)")

        if cat_changes:
            print("\nSkill Category Consolidations:")
            for sk, old_c, new_c in sorted(
                set(cat_changes), key=lambda x: (x[2] or "", x[0])
            ):
                cnt = sum(
                    1
                    for a, b, c in cat_changes
                    if a == sk and b == old_c and c == new_c
                )
                print(f"  {sk}: {old_c!r} -> {new_c!r} ({cnt} rows)")

        if not apply:
            print("\nDry-run complete (0 DB changes). Re-run with --apply to commit.")
            return

        with conn:
            with conn.cursor() as cur:
                if delete_ids:
                    cur.execute(
                        "DELETE FROM analytics.extracted_skills WHERE id = ANY(%s)",
                        (delete_ids,),
                    )
                for row_id, new_name, target_cat, _old_name, _old_cat in updates:
                    cur.execute(
                        """
                        UPDATE analytics.extracted_skills
                        SET skill_name = %s,
                            skill_category = %s
                        WHERE id = %s
                        """,
                        (new_name, target_cat, row_id),
                    )
                cur.execute("""
                    SELECT skill_name, array_agg(DISTINCT skill_category)
                    FROM analytics.extracted_skills
                    GROUP BY skill_name
                    HAVING count(DISTINCT skill_category) > 1
                """)
                remaining = cur.fetchall()
                cur.execute(
                    "SELECT count(*), count(DISTINCT skill_name) FROM analytics.extracted_skills"
                )
                total_after, distinct_after = cur.fetchone()

        print("\nApplied cleanly in a single transaction.")
        print(
            f"  Rows remaining       : {total_after} ({distinct_after} distinct skills)"
        )
        print(f"  Multi-category clashes: {len(remaining)}")
        if remaining:
            print("  Remaining clashes:", remaining)
    finally:
        conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Apply canonical skill name and 1-category-per-skill rules to analytics.extracted_skills."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Commit changes to PostgreSQL (default is dry-run preview).",
    )
    args = parser.parse_args()
    run_cleanup(apply=args.apply)
