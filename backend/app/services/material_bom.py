"""Selected-version expansion; stocked components stop physical consumption.

Planning may expand stocked components after consuming available stock. A sale
never consumes a stocked semi and its raw ingredients together.
"""
from collections import defaultdict
from decimal import Decimal
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from app.models.inventory import Item, StockBalance
from app.models.production import Recipe, RecipeLine
from app.services.inventory import InventoryError, active_reserved_quantity


def selected_recipe(db, line, *, allow_draft=False, recipes=None):
    if recipes is not None:
        recipe = recipes.get(line.component_recipe_id)
    else:
        recipe = db.scalar(select(Recipe).where(Recipe.id == line.component_recipe_id).options(selectinload(Recipe.lines))) if line.component_recipe_id else None
    if not recipe or recipe.output_item_id != line.ingredient_item_id:
        raise InventoryError('Select an explicit recipe version for this non-stocked component')
    if (not allow_draft and (recipe.status != 'approved' or recipe.release_blockers)) or recipe.status not in {'draft','approved'}:
        raise InventoryError('Selected component recipe is not approved and resolved')
    return recipe


def validate_formulation(db, output_item_id, role, lines, *, exclude_recipe_id=None, require_approved_components=False):
    """Never pool actual control and experimental output in the same SKU."""
    if role in {'legacy','control','trial'}:
        opposite = Recipe.formulation_role != 'trial' if role == 'trial' else Recipe.formulation_role == 'trial'
        stmt = select(Recipe.id).where(Recipe.output_item_id == output_item_id, opposite)
        if exclude_recipe_id:
            stmt = stmt.where(Recipe.id != exclude_recipe_id)
        if db.scalar(stmt.limit(1)):
            raise InventoryError('Control and trial formulations require separate physical output items')
    for line in lines:
        item = db.get(Item, line.ingredient_item_id)
        if not item or not item.is_active:
            raise InventoryError('Ingredient must be an active item')
        if not item.track_stock and item.material_kind=='utility':
            continue
        if not item.track_stock:
            selected_recipe(db, line,allow_draft=not require_approved_components)
        elif line.component_recipe_id:
            selected_recipe(db, line,allow_draft=not require_approved_components)  # pins planning version, never double-issues stock


def physical_requirements(db, recipe, output_quantity, *, stack=(), recipes=None):
    if recipe.id in stack:
        raise InventoryError('Circular selected recipe dependency')
    factor = Decimal(output_quantity) / Decimal(recipe.yield_quantity)
    required = defaultdict(Decimal)
    for line in recipe.lines:
        quantity = Decimal(line.quantity) * factor * (1 + Decimal(line.waste_factor))
        item = db.get(Item, line.ingredient_item_id)
        if not item or not item.is_active:
            raise InventoryError('Recipe contains an unavailable item')
        if item.track_stock:
            required[item.id] += quantity
        elif item.material_kind=='utility':
            continue
        else:
            component = selected_recipe(db, line, recipes=recipes)
            for item_id, amount in physical_requirements(
                db, component, quantity, stack=(*stack, recipe.id), recipes=recipes
            ).items():
                required[item_id] += amount
    return dict(required)


def production_plan(db, recipe, quantity, location_id):
    """Net stock and reservations once across the full graph, aggregating leaves.

    Missing explicit production routes remain visible shortages, never zero.
    Does not post, reserve, select trial versions, or infer measured yields.
    """
    available = {}
    used = defaultdict(Decimal)
    leaves = defaultdict(Decimal)
    unresolved = []
    def expand(current, target, stack):
        if current.id in stack:
            raise InventoryError('Circular selected recipe dependency')
        factor = target / Decimal(current.yield_quantity)
        for line in current.lines:
            amount = Decimal(line.quantity) * factor * (1 + Decimal(line.waste_factor))
            item = db.get(Item, line.ingredient_item_id)
            if not item or not item.is_active:
                raise InventoryError('Recipe contains an unavailable item')
            if not item.track_stock and item.material_kind == 'utility':
                continue  # non-stocked water/energy is an explicit costing exclusion
            remaining = amount
            if item.track_stock:
                if item.id not in available:
                    balance = db.scalar(select(StockBalance).where(StockBalance.item_id == item.id, StockBalance.location_id == location_id))
                    available[item.id] = max(Decimal(balance.quantity) - active_reserved_quantity(db,item.id,location_id), Decimal(0)) if balance else Decimal(0)
                take = min(available[item.id], amount)
                available[item.id] -= take
                used[item.id] += take
                remaining -= take
            if not remaining:
                continue
            if line.component_recipe_id:
                expand(selected_recipe(db,line), remaining, (*stack,current.id))
            elif not item.track_stock:
                selected_recipe(db,line)  # fail visibly rather than omitting demand
            else:
                leaves[item.id] += remaining
                if item.material_kind == 'semi_finished':
                    unresolved.append({'item_id':item.id,'reason':'Select its approved production recipe version','quantity':str(remaining)})
    expand(recipe, Decimal(quantity), ())
    return {'recipe_id':recipe.id,'recipe_version':recipe.version,'target_output_quantity':str(quantity),
            'existing_stock_used':[{'item_id':i,'quantity':str(q)} for i,q in sorted(used.items()) if q],
            'net_requirements':[{'item_id':i,'quantity':str(q)} for i,q in sorted(leaves.items())],
            'unresolved':unresolved,'stock_posted':False}
