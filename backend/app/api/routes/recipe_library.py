"""Read-only kitchen references. Viewing or caching never releases a formula."""
import base64
import hashlib
import json
import re
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import require_permission
from app.core.roles import has_permission
from app.core.config import settings
from app.db.session import get_db
from app.models.inventory import Item, UnitOfMeasure
from app.models.production import Recipe
from app.models.user import User
from app.services.material_graph_review import analyze_graph
from app.services.operational_authorization import visible_location_ids

router = APIRouter(tags=['recipe-library'])
SOURCE = Path(__file__).resolve().parents[4] / 'docs/r15/source'


@lru_cache(maxsize=1)
def references():
    graph = json.loads((SOURCE / 'inventory_graph.json').read_text())
    report = analyze_graph(graph)
    items = {item['item_id']: item for item in graph['items']}
    return graph, report, items


def may_review_sources(db, user):
    # Preserve the existing global material-review boundary. Count-only staff
    # receive approved kitchen recipes, not draft/global reconciliation records.
    return has_permission(user.role, 'reports.read') and visible_location_ids(db, user) is None


def live_card(recipe):
    return {'key': f'live:{recipe.id}', 'code': recipe.code, 'name': recipe.name,
            'version': str(recipe.version), 'status': recipe.status,
            'formulation_role': recipe.formulation_role, 'kind': 'recipe'}


def source_card(formula, items):
    return {'key': 'source:' + formula['formula_id'], 'code': formula['formula_id'],
            'name': items.get(formula['output_item_id'], {}).get('name', formula['output_item_id']),
            'version': formula['formula_id'], 'status': 'source_reference',
            'source_status': formula['status'], 'kind': 'source',
            'formulation_role': 'control_reference' if formula['status'] == 'CONTROL_REVIEW' else 'trial_reference'}


@router.get('/recipe-library')
def library(db: Session = Depends(get_db), user: User = Depends(require_permission('recipes.read'))):
    stmt = select(Recipe).order_by(Recipe.name, Recipe.version)
    # Retired recipes are history, never current offline kitchen instructions.
    stmt = stmt.where(Recipe.status != 'retired')
    if not has_permission(user.role, 'inventory.read'):
        stmt = stmt.where(Recipe.status == 'approved')
    rows = [live_card(recipe) for recipe in db.scalars(stmt).all()]
    review = may_review_sources(db, user)
    if review:
        _, report, items = references()
        rows.extend(source_card(formula, items) for formula in report['formulas'])
    return {'actor': {'id': user.id, 'label': user.full_name}, 'rows': rows,
            'source_review_allowed': review}


def source_pages(source):
    result = []
    # References use physical PDF page positions. Never substitute printed
    # legacy page labels, which restart in older handbook editions.
    for match in re.finditer(r'(?:R14\s+p{1,2}|;\s*p)\s*([\d,;–\-]+)', source):
        for part in re.split(r'[,;]', match[1]):
            if not part:
                continue
            bounds = re.split(r'[–\-]', part)
            if len(bounds) == 2:
                result.extend(range(int(bounds[0]), int(bounds[1]) + 1))
            elif part:
                result.append(int(part))
    return sorted(set(result))


def source_evidence(formula):
    directory = Path(settings.recipe_reference_dir)
    manifest_file = directory / 'manifest.json'
    if not manifest_file.is_file():
        raise HTTPException(503, 'Original recipe pages are not installed. Ask the owner to prepare the private reference library.')
    try:
        manifest = json.loads(manifest_file.read_text())
    except (OSError, ValueError):
        raise HTTPException(503, 'Original recipe source manifest needs verification')
    if settings.app_env == 'production' and manifest.get('synthetic_fixture'):
        raise HTTPException(503, 'Synthetic recipe evidence cannot be used in production')
    names = [f'r14-{page}.jpg' for page in source_pages(formula['source'])]
    if 'Salad.pdf' in formula['source']:
        match = re.search(r'p{1,2}(\d+)(?:[–\-](\d+))?', formula['source'])
        if match:
            names += [f'salad-{page}.jpg' for page in range(int(match[1]), int(match[2] or match[1]) + 1)]
    photos = {'IMG_6383': 'IMG_6383.jpeg', 'IMG_6384': 'IMG_6384.jpeg', 'IMG_6385': 'IMG_6385.jpeg',
              'IMG_6386': 'IMG_6386.jpeg', 'IMG_6388': 'IMG_6388.jpeg', 'carbonara_preview': 'carbonara_preview.jpg'}
    names += [name for label, name in photos.items() if label in formula['source']]
    evidence = []
    for name in names:
        row = manifest.get('files', {}).get(name)
        if not row:
            continue
        try:
            data = (directory / name).read_bytes()
        except OSError:
            raise HTTPException(503, 'Original recipe source page is unavailable; ask the owner to verify the private bundle')
        if hashlib.sha256(data).hexdigest() != row['sha256']:
            raise HTTPException(503, 'Recipe source evidence needs verification')
        evidence.append({'label': row['label'], 'sha256': row['sha256'], 'text': row.get('text', ''),
                         'image': 'data:image/jpeg;base64,' + base64.b64encode(data).decode()})
    return evidence


@router.get('/recipe-library/{key}')
def detail(key: str, db: Session = Depends(get_db), user: User = Depends(require_permission('recipes.read'))):
    if key.startswith('source:'):
        if not may_review_sources(db, user):
            raise HTTPException(403, 'Draft source references require existing global recipe-review access')
        graph, report, items = references()
        formula = next((f for f in report['formulas'] if f['formula_id'] == key[7:]), None)
        if not formula:
            raise HTTPException(404, 'Recipe reference not found')
        recipe = {**source_card(formula, items), 'source': formula['source'],
                  'yield': {'quantity': None, 'unit': None, 'source': formula.get('output_yield_source', 'Not established'), 'verified': False},
                  'notes': formula.get('notes', ''), 'release_blockers': formula['blockers'],
                  'ingredients': [{'name': line['input_name'], 'quantity': line['source_quantity'],
                                   'unit': line['unit'], 'optional': False, 'issues': line['issues'],
                                   'component': None} for line in formula['inputs']],
                  'source_evidence': source_evidence(formula),
                  'allergen_note': 'Declarations are not verified. Check supplier labels and actual batch ingredients.',
                  'guidance': 'Draft source reference for review only. Not production approved. Original pages may include neighboring recipes and historical alternatives. Do not combine versions or treat storage trials as validated shelf life.'}
    elif key.startswith('live:'):
        row = db.scalar(select(Recipe).where(Recipe.id == key[5:]).options(selectinload(Recipe.lines)))
        if not row:
            raise HTTPException(404, 'Recipe not found')
        if row.status == 'retired':
            raise HTTPException(410, 'This recipe was retired. Remove its saved copy and use a current approved version.')
        if row.status != 'approved' and not has_permission(user.role, 'inventory.read'):
            raise HTTPException(403, 'Only approved recipes are available to this staff role')
        item_ids = {row.output_item_id, *(line.ingredient_item_id for line in row.lines)}
        items = {item.id: item for item in db.scalars(select(Item).where(Item.id.in_(item_ids))).all()}
        units = {unit.id: unit.code for unit in db.scalars(select(UnitOfMeasure)).all()}
        output = items[row.output_item_id]
        source = row.source_reference
        if source and source.lstrip().startswith('{'):
            try:
                reference = json.loads(source)
                source = ' · '.join(str(reference[field]) for field in ['formula_key', 'source'] if reference.get(field))
            except (ValueError, TypeError):
                source = 'Recorded source reference'
        recipe = {**live_card(row), 'source': source, 'notes': row.notes,
                  'release_blockers': row.release_blockers or [],
                  'yield': {'quantity': str(row.yield_quantity), 'unit': units.get(output.base_unit_id),
                            'source': 'Recorded recipe output', 'verified': row.status == 'approved'},
                  'ingredients': [{'name': items[line.ingredient_item_id].name, 'quantity': str(line.quantity),
                                   'unit': units.get(items[line.ingredient_item_id].base_unit_id),
                                   'optional': line.optional, 'issues': [],
                                   'waste_factor': str(line.waste_factor),
                                   'component': f'live:{line.component_recipe_id}' if line.component_recipe_id else None}
                                  for line in row.lines], 'source_evidence': [],
                  'allergen_note': 'Verify supplier declarations and the actual batch; this reference is not an allergen-free certification.',
                  'guidance': 'Read the recorded recipe notes and ingredient quantities. If the preparation method is missing, confirm it with the supervisor. Do not infer a missing method or shelf life.'}
    else:
        raise HTTPException(404, 'Recipe reference not found')
    encoded = json.dumps(recipe, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()
    return {'schema_version': 1, 'actor': {'id': user.id, 'label': user.full_name}, 'recipe': recipe,
            'sha256': hashlib.sha256(encoded).hexdigest(), 'saved_at': datetime.now(timezone.utc).isoformat()}
