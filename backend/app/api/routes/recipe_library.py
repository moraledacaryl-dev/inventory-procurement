"""Read-only kitchen references. Viewing or caching never releases a formula."""
import base64
import hashlib
import json
import re
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.api.deps import require_permission
from app.core.roles import has_permission
from app.core.config import settings
from app.db.session import get_db
from app.models.inventory import Item, UnitOfMeasure
from app.models.audit_log import AuditLog
from app.models.kitchen_playbook import KitchenPlaybook
from app.models.menu import MenuItem, MenuVariant
from app.services.kitchen_playbook import KitchenTicketLink, PlaybookEdition, payload_sha, playbook_card, playbook_rows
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
    edition = db.get(KitchenPlaybook, 1)
    if edition:
        rows = playbook_rows(edition) + rows
    return {'actor': actor_identity(user), 'rows': rows,
            'source_review_allowed': review, 'playbook_manage_allowed': user.role == 'owner'}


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


def actor_identity(user):
    return {'id': user.id, 'label': user.full_name}


def snapshot(recipe, user, timestamp=None):
    return {'schema_version': 1, 'actor': actor_identity(user), 'recipe': recipe,
            'sha256': payload_sha(recipe), 'saved_at': timestamp or datetime.now(timezone.utc).isoformat()}


@router.get('/recipe-library/playbook')
def playbook_bundle(db: Session = Depends(get_db), user: User = Depends(require_permission('recipes.read'))):
    edition = db.get(KitchenPlaybook, 1)
    if not edition:
        raise HTTPException(404, 'No kitchen playbook has been published.')
    refs = {ref['page']: ref['jpeg'] for ref in edition.payload['references']}
    timestamp = datetime.now(timezone.utc).isoformat()
    return {'actor': actor_identity(user), 'edition': edition.edition,
            'copies': [snapshot(playbook_card(row, edition.edition, refs), user, timestamp)
                       for row in edition.payload['cards']]}


@router.put('/recipe-library/playbook')
async def publish_playbook(request: Request, db: Session = Depends(get_db),
                           user: User = Depends(require_permission('users.*'))):
    # The body is private and must never appear in validation errors or audit details.
    buffer = bytearray()
    async for chunk in request.stream():
        if len(buffer) + len(chunk) > 9_000_000:
            raise HTTPException(413, 'The private playbook package must be under 9 MB.')
        buffer.extend(chunk)
    try:
        edition = PlaybookEdition.model_validate_json(buffer)
    except ValidationError as exc:
        first = exc.errors(include_input=False, include_context=False, include_url=False)[0]
        # Do not echo property names or values taken from the file.
        where = first['loc'][0] if first['loc'] and first['loc'][0] in (
            'schema_version', 'edition', 'cards', 'references') else 'edition'
        raise HTTPException(422, f'Invalid private playbook package in {where}. Ask for a fresh export.') from None
    if edition.ticket_links:
        variants = dict(db.execute(select(MenuVariant.id, MenuVariant.sku).where(
            MenuVariant.id.in_([link.variant_id for link in edition.ticket_links])
        )).all())
        if any(variants.get(link.variant_id) != link.sku for link in edition.ticket_links):
            raise HTTPException(422, 'A ticket recipe link does not match an Inventory variant and SKU.')
    current = db.scalar(select(KitchenPlaybook).where(KitchenPlaybook.id == 1).with_for_update())
    payload = edition.model_dump(mode='json')
    if current and current.payload.get('ticket_links') and 'ticket_links' not in edition.model_fields_set:
        raise HTTPException(409, 'This package omits existing ticket recipe links. Export those links or explicitly replace them.')
    checksum = payload_sha(payload)
    if current and current.payload == payload:
        return {'edition': edition.edition, 'count': len(edition.cards)}
    if current:
        current.edition = edition.edition
        current.payload = payload
    else:
        db.add(KitchenPlaybook(id=1, edition=edition.edition, payload=payload))
    db.add(AuditLog(actor_user_id=user.id, action='publish', entity_type='kitchen_playbook', entity_id='1',
                    details={'edition': edition.edition, 'cards': len(edition.cards), 'sha256': checksum}))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, 'Another upload finished first. Refresh and verify the current edition.') from None
    return {'edition': edition.edition, 'count': len(edition.cards)}


@router.get('/recipe-library/ticket-links')
def ticket_links(db: Session = Depends(get_db), user: User = Depends(require_permission('users.*'))):
    edition = db.get(KitchenPlaybook, 1)
    if not edition:
        raise HTTPException(404, 'Publish the Kitchen Playbook first.')
    variants = db.execute(select(MenuVariant, MenuItem.display_name).join(MenuItem).where(
        MenuVariant.is_active.is_(True), MenuItem.is_active.is_(True), MenuItem.pos_visible.is_(True),
    ).order_by(MenuItem.display_name, MenuVariant.name)).all()
    return {
        'revision': payload_sha(edition.payload),
        'variants': [{'id': variant.id, 'sku': variant.sku, 'name': name, 'size': variant.name}
                     for variant, name in variants],
        'cards': [{'code': card['code'], 'name': card['name'], 'label': card['label'],
                   'groups': [group[0] for group in card['ingredients']], 'bases': card.get('portion_bases'),
                   'methods': [section[0] for section in card['method']]} for card in edition.payload['cards']],
        'links': edition.payload.get('ticket_links', []),
    }


@router.put('/recipe-library/ticket-links/{variant_id}')
def link_ticket(variant_id: str, payload: KitchenTicketLink, request: Request,
                db: Session = Depends(get_db), user: User = Depends(require_permission('users.*'))):
    edition = db.scalar(select(KitchenPlaybook).where(KitchenPlaybook.id == 1).with_for_update())
    if not edition or request.headers.get('if-match') != payload_sha(edition.payload):
        raise HTTPException(409, 'The playbook changed. Reload the recipe links and try again.')
    variant = db.scalar(select(MenuVariant).join(MenuItem).where(
        MenuVariant.id == variant_id, MenuVariant.is_active.is_(True),
        MenuItem.is_active.is_(True), MenuItem.pos_visible.is_(True),
    ))
    if not variant or variant_id != payload.variant_id or variant.sku != payload.sku:
        raise HTTPException(422, 'Select the exact active Inventory item and size.')
    links = [row for row in edition.payload.get('ticket_links', []) if row['variant_id'] != variant_id]
    try:
        updated = PlaybookEdition.model_validate(
            {**edition.payload, 'ticket_links': [*links, payload.model_dump(mode='json')]}
        ).model_dump(mode='json')
    except ValidationError:
        raise HTTPException(422, 'Choose verified per-order ingredients and matching service sections.') from None
    edition.payload = updated
    db.add(AuditLog(actor_user_id=user.id, action='link', entity_type='kitchen_ticket_recipe', entity_id=variant_id,
                    details={'sku': variant.sku, 'service_code': payload.service_code, 'prep_code': payload.prep_code}))
    db.commit()
    return {'revision': payload_sha(updated)}


@router.delete('/recipe-library/ticket-links/{variant_id}')
def unlink_ticket(variant_id: str, request: Request,
                  db: Session = Depends(get_db), user: User = Depends(require_permission('users.*'))):
    edition = db.scalar(select(KitchenPlaybook).where(KitchenPlaybook.id == 1).with_for_update())
    if not edition or request.headers.get('if-match') != payload_sha(edition.payload):
        raise HTTPException(409, 'The playbook changed. Reload the recipe links and try again.')
    existing = edition.payload.get('ticket_links', [])
    retained = [row for row in existing if row['variant_id'] != variant_id]
    if len(retained) != len(existing):
        edition.payload = {**edition.payload, 'ticket_links': retained}
        db.add(AuditLog(actor_user_id=user.id, action='unlink', entity_type='kitchen_ticket_recipe',
                        entity_id=variant_id, details={}))
        db.commit()
    return {'revision': payload_sha(edition.payload)}


@router.get('/recipe-library/{key}')
def detail(key: str, db: Session = Depends(get_db), user: User = Depends(require_permission('recipes.read'))):
    if key.startswith('playbook:'):
        edition = db.get(KitchenPlaybook, 1)
        row = next((r for r in edition.payload['cards'] if r['code'] == key[9:]), None) if edition else None
        if row is None:
            raise HTTPException(404, 'Cook card not found in the current edition.')
        refs = {ref['page']: ref['jpeg'] for ref in edition.payload['references']}
        recipe = playbook_card(row, edition.edition, refs)
    elif key.startswith('source:'):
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
    return snapshot(recipe, user)
