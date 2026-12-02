"""Count-only names from the supplied R15 catalogue, never canonical stock IDs.

These names help staff identify physical products before SKU/unit reconciliation.
No formula, source quantity, cost or assumed pack conversion is exposed.
"""
from collections import Counter
from functools import lru_cache
import hashlib
import json
from pathlib import Path


PHYSICAL_KINDS = {"RAW_PURCHASED", "STOCKED_SEMI", "PACKAGING"}


@lru_cache(maxsize=1)
def ingredient_checklist():
    source = Path(__file__).resolve().parents[3] / "docs/r15/source/inventory_graph.json"
    raw = source.read_bytes()
    graph = json.loads(raw)
    rows = [
        {"review_key": row["item_id"], "name": row["name"],
         "kind": row["kind"], "category": row["category"]}
        for row in graph["items"] if row["kind"] in PHYSICAL_KINDS
    ]
    assert len({row["review_key"] for row in rows}) == len(rows)
    return {"version": "R15", "sha256": hashlib.sha256(raw).hexdigest(),
            "total": len(rows), "counts": dict(Counter(row["kind"] for row in rows)),
            "rows": rows}


def verify_checklist_reference(review_key, digest):
    catalogue = ingredient_checklist()
    if digest != catalogue["sha256"] or not any(
        row["review_key"] == review_key for row in catalogue["rows"]
    ):
        raise ValueError("This checklist reference changed; reload the ingredient list")
