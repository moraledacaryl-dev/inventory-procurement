"""Conservative staged catalogue matching. No fuzzy merges or unit rewrites."""
from decimal import Decimal
import re
import unicodedata
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from app.models.inventory import Item, UnitOfMeasure


def normalized_name(value: str) -> str:
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", value).casefold()))


def prepare_item_row(db: Session, row: dict, staged: list[dict]) -> dict:
    sku=(row.get("sku") or "").strip().upper()
    name=(row.get("name") or "").strip()
    category=(row.get("category") or "").strip()
    unit=(row.get("unit") or "").strip().upper()
    if not all((sku,name,category,unit)):
        raise ValueError("sku, name, category, and unit are required")
    if sku.startswith("REVIEW-"):
        raise ValueError("Review IDs are not production SKUs")
    if len(sku)>80 or len(name)>180 or len(category)>120 or len(unit)>20:
        raise ValueError("Catalogue field exceeds its maximum length")
    items=db.scalars(select(Item)).all()
    existing=next((item for item in items if item.sku.upper()==sku),None)
    supplied_id=(row.get("item_id") or "").strip()
    if supplied_id and (not existing or supplied_id!=existing.id):
        raise ValueError("Stable item ID does not match the supplied SKU")
    if existing and db.get(UnitOfMeasure,existing.base_unit_id).code.upper()!=unit:
        raise ValueError("Existing base unit cannot be changed by CSV; reconcile units separately")
    collisions=[item for item in items if normalized_name(item.name)==normalized_name(name) and item!=existing]
    if collisions or any(normalized_name(other['name'])==normalized_name(name) and other['sku']!=sku for other in staged):
        raise ValueError("Ambiguous duplicate name: review existing item ID, barcode and supplier pack")
    result={'sku':sku,'name':name,'category':category,'unit':unit,'item_id':existing.id if existing else None,
            'action':'update' if existing else 'create'}
    result['before']={'name':existing.name,'base_unit_id':existing.base_unit_id,
        'standard_cost':str(existing.standard_cost),'minimum_stock':str(existing.minimum_stock)} if existing else None
    for field in ('minimum_stock','standard_cost'):
        raw=row.get(field)
        if raw is None or str(raw).strip()=="":
            result[field]=None
        else:
            number=Decimal(str(raw))
            if not number.is_finite() or number<0 or number>=Decimal('100000000000000') or number!=number.quantize(Decimal('.0001')):
                raise ValueError(f'{field} must be finite, nonnegative and have at most four decimal places')
            result[field]=str(number)
    result['cost_status']='supplied' if result['standard_cost'] is not None else 'unknown/preserve existing'
    if not existing and result['standard_cost'] is None:
        raise ValueError('New item cost is unknown; verify it before CSV apply. Blank is not zero.')
    return result
