"""Count-only names from R15 and newer trial names, never canonical stock IDs.

These names help staff identify physical products before SKU/unit reconciliation.
No formula, source quantity, cost or assumed pack conversion is exposed.
"""
from collections import Counter
from functools import lru_cache
import hashlib
import json
from pathlib import Path

from .count_checklist_defaults import COUNT_DEFAULT_BY_KEY


PHYSICAL_KINDS = {"RAW_PURCHASED", "STOCKED_SEMI", "PACKAGING"}


# Dec 6 Playbook trial names. These review-only keys must never be reused as
# canonical SKU IDs. A physical package, unit, and SKU still need verification.
TRIAL_NAMES = (
    ("OBS-D06-01", "Dry pancit canton noodles", "Flour & grains"),
    ("OBS-D06-02", "Cabbage", "Produce"),
    ("OBS-D06-03", "Cauliflower", "Produce"),
    ("OBS-D06-04", "Lakatan bananas", "Produce"),
    ("OBS-D06-05", "Chocolate ice cream", "Dairy & eggs"),
    ("OBS-D06-06", "Strawberry ice cream", "Dairy & eggs"),
    ("OBS-D06-07", "Chocolate syrup", "Sauces & oils"),
    ("OBS-D06-08", "Strawberry dessert sauce", "Sauces & oils"),
    ("OBS-D06-09", "Whipped cream / topping (verify actual product)", "Dairy & eggs"),
)
CHECKLIST_VERSION = "R15+DEC06+COUNT-MODES"


@lru_cache(maxsize=1)
def _checklist_data():
    source = Path(__file__).resolve().parents[3] / "docs/r15/source/inventory_graph.json"
    raw = source.read_bytes()
    graph = json.loads(raw)
    rows = [
        {"review_key": row["item_id"], "name": row["name"],
         "kind": row["kind"], "category": row["category"]}
        for row in graph["items"] if row["kind"] in PHYSICAL_KINDS
    ]
    legacy_digest = hashlib.sha256(raw).hexdigest()
    legacy_keys = frozenset(row["review_key"] for row in rows)
    new_rows = [
        {"review_key": key, "name": name, "kind": "RAW_PURCHASED", "category": category}
        for key, name, category in TRIAL_NAMES
    ]
    rows.extend(new_rows)
    assert len({row["review_key"] for row in rows}) == len(rows)
    prior_extension = json.dumps(["R15+DEC06", new_rows], ensure_ascii=False, sort_keys=True,
                                 separators=(",", ":")).encode("utf-8")
    prior_digest = hashlib.sha256(raw + b"\x00" + prior_extension).hexdigest()
    assert {row["review_key"] for row in rows} == COUNT_DEFAULT_BY_KEY.keys()
    rows = [{**row, "count_default": COUNT_DEFAULT_BY_KEY[row["review_key"]]} for row in rows]
    # Include counting defaults in the issued reference hash.
    extension = json.dumps([CHECKLIST_VERSION, rows], ensure_ascii=False, sort_keys=True,
                           separators=(",", ":")).encode("utf-8")
    result = {"version": CHECKLIST_VERSION, "sha256": hashlib.sha256(raw + b"\x00" + extension).hexdigest(),
              "total": len(rows), "counts": dict(Counter(row["kind"] for row in rows)),
              "rows": rows}
    return result, legacy_digest, legacy_keys, prior_digest


def ingredient_checklist():
    return _checklist_data()[0]


def verify_checklist_reference(review_key, digest):
    catalogue, legacy_digest, legacy_keys, prior_digest = _checklist_data()
    if digest == legacy_digest and review_key in legacy_keys:
        return
    if digest in (catalogue["sha256"], prior_digest) and any(
        row["review_key"] == review_key for row in catalogue["rows"]
    ):
        return
    raise ValueError("This checklist reference changed; reload the ingredient list")
