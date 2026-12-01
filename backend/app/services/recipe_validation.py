"""Validate new draft graphs without changing approved recipe consumption."""
from sqlalchemy import select,text
from sqlalchemy.orm import Session
from app.models.production import Recipe,RecipeLine


def assert_acyclic_recipe(db:Session,output_item_id:str,ingredient_ids:list[str]):
    if db.bind.dialect.name=='postgresql':
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext('recipe-definition'))"))
    graph={}
    for output,ingredient in db.execute(select(Recipe.output_item_id,RecipeLine.ingredient_item_id).join(
        RecipeLine,RecipeLine.recipe_id==Recipe.id)).all():
        graph.setdefault(output,set()).add(ingredient)
    graph.setdefault(output_item_id,set()).update(ingredient_ids)
    def reaches_output(node,visited):
        if node==output_item_id:return True
        if node in visited:return False
        visited.add(node)
        return any(reaches_output(child,visited) for child in graph.get(node,()))
    if any(reaches_output(ingredient,set()) for ingredient in ingredient_ids):
        raise ValueError('Recipe would create a circular intermediate dependency')
