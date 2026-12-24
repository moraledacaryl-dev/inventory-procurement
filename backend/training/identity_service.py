"""Owner-approved identity-only catalogue setup; no inventory or cost posting."""
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import hmac
import json
import re
from typing import Literal
import unicodedata

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.classification import ItemWorkspaceAssignment, OperationalDimension
from app.models.inventory import Category, UnitOfMeasure
from app.services.controls import add_audit
from training.identity_adapter import Item, normalized_name

MARKER = "Identity-only import: initial cost unverified; no opening stock."
def is_identity_only_item(item: Item | None) -> bool:
    return bool(item and (item.description or "").startswith(MARKER))


SOURCE_SKU = re.compile(r"HO-ING-[A-Z0-9]+(?:-[A-Z0-9]+)*-(?:G|ML)-[A-F0-9]{6}")


class IngredientIdentity(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sku: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=180)
    category: str = Field(min_length=1, max_length=120)
    unit: Literal["G", "ML"]
    source_reference: str = Field(min_length=1, max_length=500)

    @field_validator("sku", "unit", "name", "category", "source_reference", mode="before")
    @classmethod
    def clean(cls, value, info):
        if not isinstance(value, str):
            raise ValueError("Text expected")
        value = " ".join(unicodedata.normalize("NFKC", value).split())
        if not value or any(unicodedata.category(c).startswith("C") for c in value):
            raise ValueError("Enter text without control characters")
        return value.upper() if info.field_name in {"sku", "unit"} else value


class IdentityBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rows: list[IngredientIdentity] = Field(min_length=1, max_length=100)


class IdentityApply(IdentityBatch):
    preview_token: str = Field(min_length=1, max_length=120)
    confirm_identity_only: Literal[True]


def identity_sku(name: str, unit: str) -> str:
    observed_unit = {"G": "g", "ML": "mL"}[unit]
    slug = re.sub(r"[^A-Z0-9]+", "-", name.upper().replace("–", "").replace("—", "")).strip("-")
    suffix = hashlib.sha256(f"{normalized_name(name)}|{observed_unit}".encode()).hexdigest()[:6].upper()
    return f"HO-ING-{slug}-{unit}-{suffix}"


def _key(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _signature(rows: list[IngredientIdentity], actor: str, expires: int) -> str:
    body = json.dumps(
        {"purpose": "ingredient-identity-only-v1", "actor": actor, "expires": expires,
         "rows": sorted([row.model_dump() for row in rows], key=lambda row: row["sku"])},
        sort_keys=True, ensure_ascii=True, separators=(",", ":"),
    )
    return hmac.new(settings.jwt_secret.encode(), body.encode(), hashlib.sha256).hexdigest()


def preview_token(rows: list[IngredientIdentity], actor: str) -> str:
    expires = int(datetime.now(timezone.utc).timestamp()) + 900
    return f"{expires}.{_signature(rows, actor, expires)}"


def check_preview_token(rows: list[IngredientIdentity], actor: str, token: str) -> None:
    try:
        expires_text, signature = token.split(".", 1)
        expires = int(expires_text)
        now = int(datetime.now(timezone.utc).timestamp())
        if not now <= expires <= now + 900 or not hmac.compare_digest(signature, _signature(rows, actor, expires)):
            raise ValueError
    except (ValueError, TypeError):
        raise HTTPException(409, "Preview expired or changed. Preview the exact file again.") from None


def lock_catalogue(db: Session) -> None:
    # Serializes against existing catalogue/category writes, not just this route.
    # Bounded to <=100 records and held through commit. PostgreSQL is production.
    if db.bind.dialect.name == "postgresql":
        db.execute(text("LOCK TABLE categories, items IN SHARE ROW EXCLUSIVE MODE"))
    elif db.bind.dialect.name == "sqlite":
        db.execute(text("BEGIN IMMEDIATE"))
    else:
        raise HTTPException(503, "Identity import is not available with this database.")


def _canonical_dimensions(db: Session):
    dimensions = db.scalars(select(OperationalDimension).where(OperationalDimension.is_active.is_(True))).all()

    def unique(kind: str, code: str, behavior: str):
        matches = [d for d in dimensions if d.dimension_type == kind and d.code == code and d.behavior_key == behavior]
        if len(matches) != 1:
            raise HTTPException(409, "The canonical F&B Ingredient classification is unavailable. Check operating structure.")
        return matches[0]

    workspace = unique("workspace", "fnb", "fnb")
    ingredient = unique("item_type", "ingredient", "ingredient")
    record_class = unique("record_class", "consumable", "stock_consumable")
    if ingredient.workspace_id != workspace.id or ingredient.parent_id != record_class.id:
        raise HTTPException(409, "The canonical ingredient classification no longer matches its workspace.")
    return workspace, ingredient, record_class


def plan_identity_batch(db: Session, rows: list[IngredientIdentity]):
    workspace, ingredient, record_class = _canonical_dimensions(db)
    units = {unit.code.upper(): unit for unit in db.scalars(select(UnitOfMeasure).where(UnitOfMeasure.is_active.is_(True))).all()}
    categories = {}
    for category in db.scalars(select(Category)).all():
        categories.setdefault(_key(category.name), []).append(category)
    existing_items = db.scalars(select(Item)).all()
    by_sku = {}
    by_name = {}
    for item in existing_items:
        by_sku.setdefault(item.sku.upper(), []).append(item)
        by_name.setdefault(normalized_name(item.name), []).append(item)
    seen_skus, seen_names, staged_categories = set(), set(), {}
    planned = []
    for row in sorted(rows, key=lambda value: value.sku):
        suffix_unit = row.sku.rsplit("-", 2)[-2] if "-" in row.sku else ""
        if not SOURCE_SKU.fullmatch(row.sku) or suffix_unit != row.unit or row.sku != identity_sku(row.name, row.unit):
            raise HTTPException(422, "Use the exact approved internal ingredient SKU and its matching base unit.")
        name_key, cat_key = normalized_name(row.name), _key(row.category)
        if not name_key or row.sku in seen_skus or name_key in seen_names:
            raise HTTPException(409, "Duplicate or ambiguous ingredient name/SKU in the file.")
        seen_skus.add(row.sku)
        seen_names.add(name_key)
        if row.unit not in units:
            raise HTTPException(422, "An approved base unit (G or ML) is missing or inactive.")
        unit = units[row.unit]
        category_matches = categories.get(cat_key, [])
        if len(category_matches) > 1 or category_matches and not category_matches[0].is_active:
            raise HTTPException(409, "A category is ambiguous or inactive. Review it before importing.")
        category = category_matches[0] if category_matches else None
        if not category:
            if cat_key in staged_categories and staged_categories[cat_key] != row.category:
                raise HTTPException(409, "A new category has inconsistent spelling in the file.")
            staged_categories[cat_key] = row.category

        sku_matches = by_sku.get(row.sku, [])
        name_matches = by_name.get(name_key, [])
        item = sku_matches[0] if len(sku_matches) == 1 else None
        if len(sku_matches) > 1 or any(other is not item for other in name_matches):
            raise HTTPException(409, "An ingredient identity conflicts with an existing catalogue item.")
        if item:
            if not (category and item.name == row.name and item.sku == row.sku and item.category_id == category.id
                    and item.base_unit_id == unit.id and item.material_kind == "purchased"
                    and item.primary_workspace_id == workspace.id and item.item_type_id == ingredient.id
                    and item.record_class_id == record_class.id and item.track_stock and item.is_active
                    and ((item.description or "") == f"{MARKER}\nSource: {row.source_reference}" or (item.description or "").startswith(f"{MARKER}\nSource: {row.source_reference}\n"))):
                raise HTTPException(409, "An existing SKU is not an exact compatible identity. Nothing was changed.")
        planned.append((row, category, unit, item))
    return planned, staged_categories, workspace, ingredient, record_class


def describe_plan(plan):
    planned, categories, *_ = plan
    return {
        "new_items": sum(item is None for _, _, _, item in planned),
        "existing_items": sum(item is not None for _, _, _, item in planned),
        "new_categories": sorted(categories.values()),
        "rows": [{**row.model_dump(), "action": "already_created" if item else "create",
                  "item_id": item.id if item else None, "category_id": category.id if category else None,
                  "cost_status": "not_verified" if not item or not item.standard_cost else "existing_cost_preserved"}
                 for row, category, _, item in planned],
    }


def apply_identity_batch(db: Session, plan, actor: str):
    planned, staged_categories, workspace, ingredient, record_class = plan
    category_rows = {}
    for key, name in sorted(staged_categories.items()):
        category = Category(name=name)
        db.add(category)
        db.flush()
        category_rows[key] = category
        add_audit(db, actor_user_id=actor, action="ingredient_identity.category_created", entity_type="category", entity_id=category.id)
    result = describe_plan(plan)
    result_rows = {row["sku"]:row for row in result["rows"]}
    for row, category, unit, existing in planned:
        if existing:
            continue
        category = category or category_rows[_key(row.category)]
        item = Item(
            sku=row.sku, name=row.name, description=f"{MARKER}\nSource: {row.source_reference}",
            material_kind="purchased", category_id=category.id, base_unit_id=unit.id,
            primary_workspace_id=workspace.id, item_type_id=ingredient.id, record_class_id=record_class.id,
            track_stock=True, allow_negative_stock=False, minimum_stock=Decimal("0"),
            standard_cost=Decimal("0"), is_active=True,
        )
        db.add(item)
        db.flush()
        result_rows[row.sku]["item_id"] = item.id
        result_rows[row.sku]["category_id"] = category.id
        db.add(ItemWorkspaceAssignment(item_id=item.id, workspace_id=workspace.id, is_primary=True))
        add_audit(db, actor_user_id=actor, action="ingredient_identity.created", entity_type="item", entity_id=item.id,
                  details={"sku": item.sku, "cost_status": "unverified", "source_reference": row.source_reference})
    return result
