import base64
import hashlib
import json
from sqlalchemy import select
from app.db.session import SessionLocal
from app.models.inventory import Item, StockDocument, StockMovement
from app.models.production import Recipe, RecipeLine
from app.models.user import User
from app.models.pass6 import OperationalAccessScope
from app.core.security import hash_password
from test_r14_count_readiness import context


def fixtures(client):
    owner, counter, location, ingredient, count_id = context(client)
    with SessionLocal() as db:
        original = db.get(Item, ingredient['id'])
        creator = db.scalar(select(User).where(User.email == 'owner@example.com'))
        output = Item(sku='READER-OUTPUT', name='Synthetic prepared output', category_id=original.category_id, base_unit_id=original.base_unit_id)
        db.add(output); db.flush()
        rows = []
        for status in ['approved', 'draft', 'retired']:
            recipe = Recipe(code='READER-' + status.upper(), name='Synthetic ' + status + ' recipe',
                            output_item_id=output.id, yield_quantity='4', version=2, status=status,
                            formulation_role='control' if status == 'approved' else 'trial',
                            notes='Synthetic preparation method: combine recorded fixture ingredients.',
                            source_reference=json.dumps({'source': 'Synthetic kitchen card', 'formula_key': 'FIXTURE-V2', 'menu_configurations': [{'price': 'DO-NOT-EXPORT'}]}),
                            created_by_user_id=creator.id)
            recipe.lines = [RecipeLine(ingredient_item_id=original.id, quantity='2.5', waste_factor='0.1')]
            db.add(recipe); db.flush(); rows.append(recipe.id)
        db.commit()
    return owner, counter, location, rows


def test_counter_reads_only_approved_references_without_costing_or_mutation(client):
    owner, counter, location, ids = fixtures(client)
    library = client.get('/api/v1/recipe-library', headers=counter).json()
    assert library['source_review_allowed'] is False
    assert [row['key'] for row in library['rows']] == ['live:' + ids[0]]
    result = client.get('/api/v1/recipe-library/live:' + ids[0], headers=counter)
    assert result.status_code == 200, result.text
    pack = result.json()
    assert set(pack) == {'schema_version', 'actor', 'recipe', 'sha256', 'saved_at'}
    assert set(pack['actor']) == {'id', 'label'}
    assert pack['recipe']['ingredients'][0]['quantity'] == '2.500000'
    assert pack['recipe']['yield']['quantity'] == '4.0000'
    assert 'DO-NOT-EXPORT' not in result.text and 'created_by_user_id' not in result.text and 'standard_cost' not in result.text
    assert pack['sha256'] == hashlib.sha256(json.dumps(pack['recipe'], sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()
    assert client.get('/api/v1/recipe-library/live:' + ids[1], headers=counter).status_code == 403
    assert client.get('/api/v1/recipe-library/live:' + ids[2], headers=counter).status_code == 410
    assert client.get('/api/v1/recipes', headers=counter).status_code == 403
    assert client.post('/api/v1/recipes/' + ids[1] + '/approve', headers=counter).status_code == 403
    assert client.get('/api/v1/recipe-library/source:M-GAR-01-V1', headers=counter).status_code == 403
    client.cookies.clear()
    assert client.get('/api/v1/recipe-library').status_code == 401


def test_original_trial_source_layout_and_release_holds_are_preserved_without_writes(client):
    owner, counter, location, ids = fixtures(client)
    with SessionLocal() as db:
        before = {model.__tablename__: db.query(model).count() for model in [Recipe, Item, StockDocument, StockMovement]}
    library = client.get('/api/v1/recipe-library', headers=owner).json()
    sources = [row for row in library['rows'] if row['kind'] == 'source']
    assert len(sources) == 200 and any(row['formulation_role'] == 'control_reference' for row in sources)
    assert all(row['status'] == 'source_reference' for row in sources)
    result = client.get('/api/v1/recipe-library/source:M-GAR-01-V1', headers=owner)
    assert result.status_code == 200, result.text
    recipe = result.json()['recipe']
    assert recipe['yield']['quantity'] is None and not recipe['yield']['verified']
    assert 'OWNER_KITCHEN_APPROVAL_REQUIRED' in recipe['release_blockers']
    assert recipe['ingredients'][0]['quantity'] == '500'
    source = recipe['source_evidence'][0]
    assert source['label'].endswith('PDF page 11') and 'Production / service' in source['text']
    assert 'NOT PRODUCTION APPROVED' in source['text']
    assert hashlib.sha256(base64.b64decode(source['image'].split(',', 1)[1])).hexdigest() == source['sha256']
    with SessionLocal() as db:
        assert {model.__tablename__: db.query(model).count() for model in [Recipe, Item, StockDocument, StockMovement]} == before
        assert db.get(Recipe, ids[1]).status == 'draft'


def test_global_source_review_scope_is_preserved(client):
    owner, counter, location, ids = fixtures(client)
    with SessionLocal() as db:
        user = User(email='reader-viewer@example.com', full_name='Synthetic scoped reader', password_hash=hash_password('synthetic-reader-password'), role='viewer')
        db.add(user); db.flush()
        db.add(OperationalAccessScope(user_id=user.id, location_id=location['id'], is_active=True, approval_limit='0')); db.commit()
    token = client.post('/api/v1/auth/login', json={'email': 'reader-viewer@example.com', 'password': 'synthetic-reader-password'}).json()['access_token']
    headers = {'Authorization': 'Bearer ' + token}
    result = client.get('/api/v1/recipe-library', headers=headers)
    assert result.status_code == 200 and not result.json()['source_review_allowed']
    assert not any(row['kind'] == 'source' for row in result.json()['rows'])
    assert client.get('/api/v1/recipe-library/source:M-GAR-01-V1', headers=headers).status_code == 403


def test_held_stock_dilutions_and_original_photographs_are_not_released(client):
    owner, counter, location, ids = fixtures(client)
    library = client.get('/api/v1/recipe-library', headers=owner).json()
    held = next(row for row in library['rows'] if row.get('source_status') == 'HOLD_DILUTION')
    recipe = client.get('/api/v1/recipe-library/' + held['key'], headers=owner).json()['recipe']
    assert 'HOLD_DILUTION' in recipe['release_blockers'] and recipe['yield']['quantity'] is None
    photo = next(row for row in library['rows'] if row.get('source_status') == 'CONTROL_REVIEW' and 'CAR' in row['code'])
    result = client.get('/api/v1/recipe-library/' + photo['key'], headers=owner)
    assert result.status_code == 200 and result.json()['recipe']['formulation_role'] == 'control_reference'
    assert result.json()['recipe']['source_evidence']


def test_missing_or_tampered_private_sources_fail_closed(client, tmp_path, monkeypatch):
    from app.core.config import settings
    owner, counter, location, ids = fixtures(client)
    monkeypatch.setattr(settings, 'recipe_reference_dir', str(tmp_path))
    url = '/api/v1/recipe-library/source:M-GAR-01-V1'
    assert client.get(url, headers=owner).status_code == 503
    (tmp_path / 'manifest.json').write_text(json.dumps({'files': {'r14-11.jpg': {'label': 'Source', 'sha256': '0' * 64}}}))
    (tmp_path / 'r14-11.jpg').write_bytes(b'Not the verified source')
    assert client.get(url, headers=owner).status_code == 503


def test_production_refuses_synthetic_acceptance_sources(client, monkeypatch):
    from app.core.config import settings
    owner, counter, location, ids = fixtures(client)
    monkeypatch.setattr(settings, 'app_env', 'production')
    result = client.get('/api/v1/recipe-library/source:M-GAR-01-V1', headers=owner)
    assert result.status_code == 503 and 'Synthetic recipe evidence' in result.text
