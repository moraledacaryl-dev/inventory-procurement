"""Versioned cost/allergen review; unknown evidence remains visible."""
from decimal import Decimal
from sqlalchemy import select
from app.models.inventory import Item, StockBalance
from app.models.production import Recipe, RecipeLine
from app.services.inventory import InventoryError
from app.services.ingredient_identity_import import is_identity_only_item
from app.services.material_bom import selected_recipe


def dependency_review(db,recipe,location_id,stack=()):
    if recipe.id in stack:raise InventoryError('Circular selected recipe dependency')
    total=Decimal(0);contains=set();may=set();unknown=set();lines=[]
    for line in recipe.lines:
        item=db.get(Item,line.ingredient_item_id)
        if not item or not item.is_active:raise InventoryError('Unavailable recipe ingredient')
        quantity=Decimal(line.quantity)*(1+Decimal(line.waste_factor))
        balance=db.scalar(select(StockBalance).where(StockBalance.item_id==item.id,StockBalance.location_id==location_id))
        child=None
        if line.component_recipe_id:
            child=dependency_review(db,selected_recipe(db,line,allow_draft=True),location_id,(*stack,recipe.id))
        if balance and Decimal(balance.average_cost)>0:
            cost=Decimal(balance.average_cost);source='weighted_average'
        elif not item.track_stock and item.material_kind=='utility':
            cost=Decimal(item.standard_cost);source='non_stocked_utility_standard' if cost else 'utility_cost_not_allocated'
        elif child:
            cost=Decimal(child['cost_per_output_unit']);source='selected_recipe_estimate'
        else:
            cost=Decimal(item.standard_cost);source='standard' if cost else 'unknown'
        declaration=item.allergen_declaration or {}
        if declaration.get('verified') and declaration.get('supplier_or_batch_evidence'):
            contains.update(declaration.get('contains',[]));may.update(declaration.get('may_contain',[]))
        elif child and not item.track_stock:
            contains.update(child['allergens']['contains']);may.update(child['allergens']['may_contain'])
            unknown.update(child['allergens']['unverified_item_ids'])
        else:
            unknown.add(item.id)
            if child:
                contains.update(child['allergens']['contains']);may.update(child['allergens']['may_contain'])
                unknown.update(child['allergens']['unverified_item_ids'])
        unverified_identity_cost = (is_identity_only_item(item) and cost <= 0) or bool(source=='selected_recipe_estimate' and child and child.get('unverified_identity_cost_lines'))
        line_cost=quantity*cost;total+=line_cost
        lines.append({'item_id':item.id,'name':item.name,'material_kind':item.material_kind,'track_stock':item.track_stock,
            'base_unit_id':item.base_unit_id,'quantity':str(quantity),'cost_source':source,'unit_cost':str(cost),
            'line_cost':str(line_cost),'identity_cost_unverified':unverified_identity_cost,'selected_component_recipe_id':line.component_recipe_id,'upstream':child})
    primary_share=1-sum((Decimal(p['cost_share']) for p in recipe.co_products or []),Decimal(0))
    uses=db.execute(select(Recipe.id,Recipe.code,Recipe.version,Recipe.status).join(RecipeLine,RecipeLine.recipe_id==Recipe.id).where(
        RecipeLine.ingredient_item_id==recipe.output_item_id)).all()
    missing=sum(1 for row in lines if row['cost_source'] in {'unknown','utility_cost_not_allocated'} or row['upstream'] and row['upstream']['missing_cost_lines'])
    return {'recipe_id':recipe.id,'code':recipe.code,'version':recipe.version,'status':recipe.status,
        'formulation_role':recipe.formulation_role,'source_reference':recipe.source_reference,'release_blockers':recipe.release_blockers,
        'output_item_id':recipe.output_item_id,'yield_quantity':str(recipe.yield_quantity),'total_batch_cost':str(total),
        'primary_output_cost_share':str(primary_share),'cost_per_output_unit':str(total*primary_share/Decimal(recipe.yield_quantity)),
        'missing_cost_lines':missing,'unverified_identity_cost_lines':sum(1 for row in lines if row['identity_cost_unverified']),'allergens':{'contains':sorted(contains),'may_contain':sorted(may),
            'unverified_item_ids':sorted(unknown),'verified_complete':not unknown},'inputs':lines,
        'where_used':[{'recipe_id':i,'code':c,'version':v,'status':s} for i,c,v,s in uses]}
