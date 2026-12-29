from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from decimal import Decimal
import json
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import require_permission
from app.api.integration_auth import require_integration_actor
from app.db.session import get_db
from app.models.menu import MenuItem, MenuVariant
from app.models.kitchen_playbook import KitchenPlaybook
from app.services.kitchen_playbook import ticket_recipe_card
from app.models.inventory import Item, Location, StockBalance, StockMovement
from app.services.inventory import InventoryError
from app.services.material_bom import physical_requirements
from app.models.production import PosProductMapping, PosSaleEvent, Recipe, RecipeLine
from app.models.pos_rules import PosModifierTemplate, PosPricingRule
from app.models.user import User
from app.services.controls import add_audit
from app.services.operational_authorization import require_scoped_locations, visible_location_ids

router = APIRouter(tags=["pos-sync"])


def fail(status: int, message: str):
    raise HTTPException(status, message)


@router.get("/integrations/pos/catalog")
def pos_catalog_feed(
    db: Session = Depends(get_db),
    _: User = Depends(require_integration_actor("hidden-oasis-pos")),
):
    """Machine-readable selling catalog owned by Inventory & Procurement."""
    items = db.scalars(
        select(MenuItem)
        .options(selectinload(MenuItem.variants))
        .order_by(MenuItem.category, MenuItem.sort_order, MenuItem.display_name)
    ).unique().all()
    templates = {x.id: x for x in db.scalars(select(PosModifierTemplate).where(PosModifierTemplate.is_active.is_(True))).all()}
    pricing_rules = db.scalars(select(PosPricingRule).where(PosPricingRule.is_active.is_(True)).order_by(PosPricingRule.priority, PosPricingRule.name)).all()
    rows = []
    for item in items:
        inline_groups = json.loads(item.modifier_groups_json or "[]")
        template_groups = []
        for template_id in json.loads(item.modifier_template_ids_json or "[]"):
            template = templates.get(template_id)
            if template:
                template_groups.append(json.loads(template.config_json))
        resolved_groups = template_groups + inline_groups
        for variant in sorted(item.variants, key=lambda row: (row.sort_order, row.name)):
            rows.append({
                "menu_item_id": item.id,
                "variant_id": variant.id,
                "menu_item_name": item.name,
                "display_name": item.display_name or item.name,
                "variant_name": variant.name,
                "category": item.category,
                "prep_station": item.prep_station,
                "pricing_role": item.pricing_role,
                "pricing_tags": json.loads(item.pricing_tags_json or "[]"),
                "modifier_groups": resolved_groups,
                "modifier_template_ids": json.loads(item.modifier_template_ids_json or "[]"),
                "sort_order": item.sort_order,
                "sku": variant.sku,
                "barcode": variant.barcode,
                "price": str(variant.price),
                "with_drink_price": str(variant.with_drink_price) if variant.with_drink_price is not None else None,
                "conditional_prices": json.loads(variant.conditional_prices_json or "[]"),
                "is_active": bool(item.is_active and item.pos_visible and variant.is_active),
                "pos_visible": bool(item.pos_visible),
            })
    return {
        "source": "inventory-procurement",
        "items": rows,
        "count": len(rows),
        "pricing_rules": [
            {"id": x.id, "name": x.name, "qualifier_tag": x.qualifier_tag, "target_tag": x.target_tag, "priority": x.priority}
            for x in pricing_rules
        ],
    }


@router.get("/integrations/pos/kitchen-recipes/{variant_id}")
def pos_kitchen_recipe(
    variant_id: str, sku: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_integration_actor("hidden-oasis-pos")),
):
    variant = db.scalar(select(MenuVariant).join(MenuItem).where(
        MenuVariant.id == variant_id, MenuVariant.sku == sku,
        MenuVariant.is_active.is_(True), MenuItem.is_active.is_(True), MenuItem.pos_visible.is_(True),
    ))
    edition = db.get(KitchenPlaybook, 1) if variant else None
    return (ticket_recipe_card(edition.payload, edition.edition, variant.id, variant.sku) if edition else None) or {
        "availability": "unlinked",
    }


def _owner_mapping_review(db, mappings, recipes):
    """Check the same selected components as a sale, without creating or locking balances."""
    locations = {r.id: r for r in db.scalars(select(Location).where(
        Location.id.in_({m.location_id for m in mappings})))}
    published = set(db.scalars(select(MenuVariant.sku).join(MenuItem).where(
        MenuVariant.is_active.is_(True), MenuItem.is_active.is_(True), MenuItem.pos_visible.is_(True))))
    mapped = {m.external_product_id for m in mappings if m.pos_system == 'hidden-oasis-pos'}
    # Keep common ingredients in the session identity map while expanding each recipe once.
    item_ids = {line.ingredient_item_id for r in recipes.values() for line in r.lines}
    items = {item.id: item for item in db.scalars(select(Item).where(Item.id.in_(item_ids)))}
    components = {}
    for recipe in recipes.values():
        if recipe.status != 'approved' or recipe.release_blockers:
            continue
        try:
            components[recipe.id] = physical_requirements(db, recipe, recipe.yield_quantity, recipes=recipes)
        except (InventoryError, ArithmeticError):
            continue
    required = {i for group in components.values() for i in group}
    priced = set(db.execute(select(StockBalance.item_id, StockBalance.location_id).where(
        StockBalance.item_id.in_(required), StockBalance.location_id.in_(locations.keys()),
        StockBalance.average_cost > 0)).tuples())

    def issue(row):
        location = locations.get(row.location_id)
        if not location or not location.is_active:
            return {'reason': 'inactive_location'}
        for recipe_id in (row.recipe_id, *row.modifier_recipe_ids.values()):
            if not components.get(recipe_id):
                return {'reason': 'recipe', 'recipe_id': recipe_id}
            for item_id in components[recipe_id]:
                if (item_id, row.location_id) not in priced:
                    return {'reason': 'missing_cost', 'recipe_id': recipe_id,
                            'item_id': item_id, 'sku': items[item_id].sku}
        return None

    checks = {m.id: {'review': issue(m), 'location_code': locations[m.location_id].code
                     if m.location_id in locations else None} for m in mappings}
    return checks, sorted(published - mapped)


@router.get("/integrations/pos/workspace")
def pos_workspace(db: Session = Depends(get_db), user: User = Depends(require_permission("integrations.read"))):
    allowed = visible_location_ids(db, user)
    mapping_stmt = select(PosProductMapping).order_by(PosProductMapping.pos_system, PosProductMapping.external_product_id)
    event_stmt = select(PosSaleEvent)
    if allowed is not None:
        mapping_stmt = mapping_stmt.where(PosProductMapping.location_id.in_(allowed))
        # POS sale records lack a trusted location field. Only expose events
        # whose posted stock document has movements entirely within scope.
        # Unposted/failed events and cross-location events remain owner-only.
        visible_docs = (
            select(StockMovement.document_id)
            .group_by(StockMovement.document_id)
            .having(func.sum(case((StockMovement.location_id.in_(allowed), 0), else_=1)) == 0)
        )
        event_stmt = event_stmt.where(PosSaleEvent.stock_document_id.in_(visible_docs))
    mappings = db.scalars(mapping_stmt).all()
    events = db.scalars(event_stmt.order_by(PosSaleEvent.processed_at.desc()).limit(100)).all()
    counts = dict(db.execute(
        select(PosSaleEvent.status, func.count())
        .where(PosSaleEvent.stock_document_id.in_(visible_docs) if allowed is not None else True)
        .group_by(PosSaleEvent.status)
    ).all())
    inactive = sum(1 for row in mappings if not row.is_active)
    stale = 0
    mapping_rows = []
    # Resolve mapped recipes in one SQL query, avoiding N+1 lookups as the
    # catalogue grows while preserving authorization-scoped mapping rows.
    recipe_ids = {row.recipe_id for row in mappings} | {recipe_id for row in mappings for recipe_id in row.modifier_recipe_ids.values()}
    owner = user.role == "owner"
    recipe_query = select(Recipe).where(Recipe.id.in_(recipe_ids))
    if owner and recipe_ids:
        # UNION deduplicates shared and cyclic edges. The normal BOM checks still
        # reject cycles, invalid versions and unapproved components during expansion.
        tree = select(Recipe.id).where(Recipe.id.in_(recipe_ids)).cte("mapped_recipes", recursive=True)
        tree = tree.union(
            select(RecipeLine.component_recipe_id).select_from(tree)
            .join(RecipeLine, RecipeLine.recipe_id == tree.c.id)
            .join(Item, Item.id == RecipeLine.ingredient_item_id)
            .where(RecipeLine.component_recipe_id.is_not(None), Item.track_stock.is_(False))
        )
        recipe_query = select(Recipe).join(tree, Recipe.id == tree.c.id).options(selectinload(Recipe.lines))
    recipes = {r.id: r for r in db.scalars(recipe_query)} if recipe_ids else {}
    checks, missing = _owner_mapping_review(db, mappings, recipes) if owner else ({}, [])
    for row in mappings:
        recipe = recipes.get(row.recipe_id)
        selected=[recipes.get(recipe_id) for recipe_id in [row.recipe_id,*row.modifier_recipe_ids.values()]]
        healthy = bool(row.is_active and all(r and r.status=='approved' and not r.release_blockers for r in selected))
        if owner and checks[row.id]["review"]:
            healthy = False
        if row.is_active and not healthy:
            stale += 1
        mapping_rows.append({
            "id": row.id,
            "pos_system": row.pos_system,
            "external_product_id": row.external_product_id,
            "recipe_id": row.recipe_id,
            "location_id": row.location_id,
            "is_active": row.is_active,
            "recipe_status": recipe.status if recipe else "missing",
            "quantity_multiplier":row.quantity_multiplier,
            "modifier_recipe_ids":row.modifier_recipe_ids,
            "healthy": healthy,
            **checks.get(row.id, {}),
        })
    return {
        "summary": {
            "mapping_count": len(mappings),
            "active_mapping_count": len(mappings) - inactive,
            "inactive_mapping_count": inactive,
            "stale_mapping_count": stale,
            "processed_event_count": counts.get("processed", 0),
            "failed_event_count": counts.get("failed", 0),
        },
        "mappings": mapping_rows,
        **({"unmapped_skus": missing} if owner else {}),
        "events": [{
            "id": row.id,
            "external_event_id": row.external_event_id,
            "external_sale_id": row.external_sale_id,
            "pos_system": row.pos_system,
            "event_type": row.event_type,
            "status": row.status,
            "stock_document_id": row.stock_document_id,
            "reversal_of_event_id": row.reversal_of_event_id,
            "error": row.error,
            "processed_at": row.processed_at,
        } for row in events],
    }


@router.post("/pos-mappings/{mapping_id}/activate")
def activate_mapping(mapping_id: str, db: Session = Depends(get_db), user: User = Depends(require_permission("integrations.*"))):
    row = db.get(PosProductMapping, mapping_id)
    if not row:
        fail(404, "POS mapping not found")
    require_scoped_locations(db, user, {row.location_id})
    recipe = db.get(Recipe, row.recipe_id)
    if not recipe or recipe.status != "approved":
        fail(409, "Only mappings to approved recipes can be activated")
    for recipe_id in [row.recipe_id,*row.modifier_recipe_ids.values()]:
        selected=db.get(Recipe,recipe_id)
        if not selected or selected.status!='approved' or selected.release_blockers:fail(409,'Every selected modifier route requires a resolved approved recipe')
    row.is_active = True
    add_audit(db, actor_user_id=user.id, action="pos.mapping_activated", entity_type="pos_product_mapping", entity_id=row.id)
    db.commit()
    return {"id": row.id, "is_active": row.is_active}


@router.post("/pos-mappings/{mapping_id}/deactivate")
def deactivate_mapping(mapping_id: str, db: Session = Depends(get_db), user: User = Depends(require_permission("integrations.*"))):
    row = db.get(PosProductMapping, mapping_id)
    if not row:
        fail(404, "POS mapping not found")
    require_scoped_locations(db, user, {row.location_id})
    row.is_active = False
    add_audit(db, actor_user_id=user.id, action="pos.mapping_deactivated", entity_type="pos_product_mapping", entity_id=row.id)
    db.commit()
    return {"id": row.id, "is_active": row.is_active}


class MappingRecipeRevision(BaseModel):
    expected_recipe_id:str
    recipe_id:str
    quantity_multiplier:Decimal=Field(gt=0,le=1000)
    reason:str=Field(min_length=5,max_length=1000)


@router.patch('/pos-mappings/{mapping_id}/recipe')
def revise_mapping(mapping_id:str,payload:MappingRecipeRevision,db:Session=Depends(get_db),user:User=Depends(require_permission('integrations.*'))):
    row=db.scalar(select(PosProductMapping).where(PosProductMapping.id==mapping_id).with_for_update())
    if not row:fail(404,'POS mapping not found')
    require_scoped_locations(db,user,{row.location_id})
    if row.recipe_id!=payload.expected_recipe_id:fail(409,'Mapping changed; reload before reviewing the replacement')
    replacement=db.get(Recipe,payload.recipe_id)
    if not replacement or replacement.status!='approved' or replacement.release_blockers:fail(422,'Select a resolved approved replacement recipe')
    previous={'recipe_id':row.recipe_id,'quantity_multiplier':str(row.quantity_multiplier)}
    row.recipe_id=replacement.id;row.quantity_multiplier=payload.quantity_multiplier
    add_audit(db,actor_user_id=user.id,action='pos.mapping_recipe_revised',entity_type='pos_product_mapping',entity_id=row.id,
        details={'previous':previous,'replacement_recipe_id':replacement.id,'quantity_multiplier':str(payload.quantity_multiplier),'reason':payload.reason})
    db.commit();return {'id':row.id,'recipe_id':row.recipe_id,'quantity_multiplier':row.quantity_multiplier,'historical_sales_reprocessed':False}
