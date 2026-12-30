"""Read-only proof for stock-neutral POS reversal/disposition lifecycle events.

Never rebuild recipe consumption from today's mapping, create stock movements
or treat a financial void/refund as a physical return. Bind the original
posted stock document, captured per-recipe movement allocation and Accounting
outbox evidence before accepting a new reversal/return. Accepted exact legacy
retries remain immutable.
"""
import json
import re
from decimal import Decimal
from hashlib import sha256
from uuid import UUID

from sqlalchemy import select

from app.models.inventory import StockDocument, StockMovement
from app.models.operations import IntegrationEvent
from app.models.production import PosSaleEvent
from app.schemas.production import PosSaleEventIn

KEY = 'inventory_reversal_evidence'
MAX_ROWS = 4000


def _require(condition):
    if not condition:
        raise ValueError('Original POS stock consumption evidence requires review')


def _decimal(value):
    _require(type(value) in (str, int, float, Decimal))
    result = Decimal(str(value))
    _require(result.is_finite())
    return result


def _single(db, statement):
    rows = db.scalars(statement.limit(2)).all()
    _require(len(rows) == 1)
    return rows[0]


def _canonical_uuid(identity):
    try:
        return isinstance(identity, str) and str(UUID(identity)) == identity
    except (ValueError, AttributeError, TypeError):
        return False


def source_identity(p):
    """New dedicated POS UUIDs use their actual immutable event identity."""
    if not _canonical_uuid(p.external_sale_id):
        return  # keep the documented historical non-UUID event contract
    prefix = f'pos:{p.external_sale_id}:{p.event_type}'
    if p.event_type == 'sale_returned':
        _require(p.external_event_id.startswith(prefix + ':')
                 and re.fullmatch(r'[1-9][0-9]{0,18}', p.external_event_id[len(prefix) + 1:]))
    else:
        _require(p.external_event_id == prefix)


def original_evidence(db, original):
    """Exact original inventory movement evidence, never a new cost estimate."""
    try:
        request = PosSaleEventIn.model_validate(original.payload)
        _require(original.pos_system == request.pos_system == 'hidden-oasis-pos'
                 and original.event_type == request.event_type == 'sale_completed'
                 and original.external_event_id == request.external_event_id
                 and original.external_sale_id == request.external_sale_id
                 and original.status == 'processed' and original.reversal_of_event_id is None
                 and original.stock_document_id)
        source_identity(request)
        doc = _single(db, select(StockDocument).where(StockDocument.id == original.stock_document_id))
        _require(doc.status == 'posted' and doc.document_type == 'pos_sale_consumption'
                 and doc.reference == original.external_sale_id
                 and doc.idempotency_key == f'pos:sale:{original.pos_system}:{original.external_sale_id}'
                 and doc.reversed_document_id is None
                 and isinstance(doc.request_fingerprint, str)
                 and re.fullmatch(r'[0-9a-f]{64}', doc.request_fingerprint)
                 and _single(db, select(PosSaleEvent).where(PosSaleEvent.stock_document_id == doc.id)).id == original.id
                 and not db.scalars(select(StockDocument.id).where(
                     StockDocument.reversed_document_id == doc.id).limit(1)).first())
        movements = db.scalars(select(StockMovement).where(StockMovement.document_id == doc.id)
                               .order_by(StockMovement.line_number).limit(MAX_ROWS + 1)).all()
        _require(0 < len(movements) <= MAX_ROWS)
        exact = {}
        for i, m in enumerate(movements, 1):
            qty, cost, value = _decimal(m.quantity), _decimal(m.unit_cost), _decimal(m.book_value_delta)
            _require(m.line_number == i and qty < 0 and cost > 0 and value == qty * cost
                     and m.reason == 'recipe consumption' and m.item_id and m.location_id)
            exact[i] = {'id': m.id, 'item_id': m.item_id, 'location_id': m.location_id,
                        'quantity': str(qty), 'unit_cost': str(cost), 'book_value_delta': str(value)}
        recipes = original.payload.get('resolved_recipes')
        _require(isinstance(recipes, list) and len(recipes) == len(request.lines))
        remaining = set(exact)
        total = Decimal('0')
        for line, resolved in zip(request.lines, recipes):
            _require(isinstance(resolved, dict) and resolved.get('external_product_id') == line.external_product_id
                     and _decimal(resolved.get('quantity')) == line.quantity
                     and resolved.get('inventory_modifier_keys') == line.inventory_modifier_keys
                     and resolved.get('mapping_id') and resolved.get('recipe_id')
                     and type(resolved.get('recipe_version')) is int and resolved['recipe_version'] > 0
                     and _decimal(resolved.get('yield_quantity')) > 0 and _decimal(resolved.get('quantity_multiplier')) > 0)
            lines = resolved.get('movement_lines')
            _require(isinstance(lines, list) and lines and all(type(i) is int for i in lines)
                     and len(set(lines)) == len(lines) and set(lines) <= remaining)
            remaining.difference_update(lines)
            _require(all(exact[i]['location_id'] == resolved.get('location_id') for i in lines))
            cost = -sum((_decimal(exact[i]['book_value_delta']) for i in lines), Decimal('0'))
            _require(cost > 0 and cost == _decimal(resolved.get('cost')))
            total += cost
        _require(not remaining)
        # The original Accounting outbox—not delivery success—must retain
        # the same authoritative consumption reference and exact cost facts.
        outbound = _single(db, select(IntegrationEvent).where(
            IntegrationEvent.aggregate_type == 'pos_sale_event', IntegrationEvent.aggregate_id == original.id,
            IntegrationEvent.event_type == 'inventory.pos_sale_consumed'))
        _require(outbound.idempotency_key == f'accounting-pos:{original.external_event_id}'
                 and outbound.source_system == 'inventory' and outbound.destination_system == 'accounting'
                 and outbound.direction == 'outbound' and isinstance(outbound.payload, dict)
                 and outbound.payload.get('sale_id') == original.external_sale_id
                 and outbound.payload.get('stock_document_id') == doc.id
                 and outbound.payload.get('lines') == recipes
                 and _decimal(outbound.payload.get('total_cost')) == total)
        proof = {'version': 1, 'original_event_id': original.id, 'original_external_event_id': original.external_event_id,
                 'original_stock_document_id': doc.id, 'stock_request_fingerprint': doc.request_fingerprint,
                 'consumed_outbox_id': outbound.id,
                 'fingerprint': sha256(json.dumps({'payload': original.payload, 'movements': exact,
                     'document_id': doc.id, 'stock_request_fingerprint': doc.request_fingerprint,
                     'consumed': outbound.payload}, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()}
        return proof
    except (AttributeError, TypeError, KeyError, ArithmeticError, RecursionError):
        raise ValueError('Original POS stock consumption evidence requires review') from None


def stock_neutral_reversal(db, p, original):
    """New reversal/return may consume no stock and produce no new COGS event."""
    source_identity(p)
    proof = original_evidence(db, original)
    if p.event_type == 'sale_voided':
        # A void records the exact entire original financial order. No
        # partial or substitute product becomes a sale-level void.
        original_request = PosSaleEventIn.model_validate(original.payload)
        before, after = {}, {}
        for line in original_request.lines:
            key = (line.external_product_id, tuple(sorted(line.inventory_modifier_keys)))
            before[key] = before.get(key, Decimal('0')) + line.quantity
        for line in p.lines:
            key = (line.external_product_id, tuple(sorted(line.inventory_modifier_keys)))
            after[key] = after.get(key, Decimal('0')) + line.quantity
        _require(before == after)
    return proof


def verify_replay(db, existing, p):
    """Check new versioned proof; never rewrite accepted historical rows."""
    marker = existing.payload.get(KEY) if isinstance(existing.payload, dict) else None
    if marker is None:
        return  # exact legacy accepted event keeps its original acknowledgement
    _require(existing.status == 'processed' and existing.stock_document_id is None
             and existing.reversal_of_event_id and p.event_type != 'sale_completed')
    original = _single(db, select(PosSaleEvent).where(PosSaleEvent.id == existing.reversal_of_event_id).with_for_update())
    _require(original.external_sale_id == p.external_sale_id and original.pos_system == p.pos_system)
    _require(stock_neutral_reversal(db, p, original) == marker)
