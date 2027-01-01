"""Explicit reviewed identity and immutable submission evidence for continuation."""
import json
import os
import uuid
from fastapi import HTTPException
from sqlalchemy import select
from app.models.staff_identity import StaffIdentity
from app.models.audit_log import AuditLog

SCOPE_ENV = 'INVENTORY_STOCK_REQUEST_RESUME_LINKS_JSON'


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate mapping key')
        result[key] = value
    return result


def reviewed_links(raw):
    """Strict pre-reviewed local-user → Operations-user and canonical Staff crosswalk.

    This is not an authorization grant, login mapping, or automatic reference sync.
    Missing or ambiguous configuration disables the continuation route.
    """
    if not isinstance(raw, str) or not raw.strip() or len(raw) > 32768:
        return {}
    try:
        links = json.loads(raw, object_pairs_hook=_unique_object)
        if not isinstance(links, dict) or len(links) > 200:
            return {}
        operations_ids, staff_ids = set(), set()
        for local_id, link in links.items():
            if str(uuid.UUID(local_id)) != local_id or not isinstance(link, dict) or set(link) != {'operations_user_id','source_staff_id'}:
                return {}
            ops, staff = link['operations_user_id'], link['source_staff_id']
            if type(ops) is not int or not 0 < ops < 2**31 or type(staff) is not int or not 0 < staff < 2**63:
                return {}
            if ops in operations_ids or staff in staff_ids:
                return {}
            operations_ids.add(ops); staff_ids.add(staff)
        return links
    except (ValueError, TypeError, AttributeError, RecursionError):
        return {}



def submission_staff_id(db, operations_user_id, department, verify):
    # Existing submissions remain available without a reviewed linkage.
    if department != 'Front Desk':
        return None
    links = reviewed_links(os.getenv(SCOPE_ENV))
    link = next((entry for entry in links.values() if entry['operations_user_id'] == operations_user_id), None)
    if not link:
        return None
    staff_id = link['source_staff_id']
    if not db.scalar(select(StaffIdentity.id).where(StaffIdentity.source_staff_id == staff_id, StaffIdentity.is_active.is_(True))):
        return None
    try:
        proof = verify(f'{operations_user_id}/canonical-verify')
    except HTTPException:
        # The existing named request can still be submitted; its cross-app
        # continuation remains unavailable without contemporaneous proof.
        return None
    if (isinstance(proof, dict) and type(proof.get('operations_user_id')) is int and proof['operations_user_id'] == operations_user_id
            and type(proof.get('source_staff_id')) is int and proof['source_staff_id'] == staff_id
            and 'Front Desk' in proof.get('departments', [])):
        return staff_id
    return None


def original_identity_matches(db, row, staff_id):
    events = db.scalars(select(AuditLog).where(
        AuditLog.action == 'requisition.submitted',
        AuditLog.entity_type == 'purchase_requisition',
        AuditLog.entity_id == row.id,
    ).limit(2)).all()
    if len(events) != 1 or events[0].actor_user_id is not None:
        return False
    proof = events[0].details or {}
    return (
        proof.get('source') == 'operations' and type(proof.get('source_staff_id')) is int
        and proof['source_staff_id'] == staff_id and proof.get('operations_user_id') == row.operations_requester_id
        and proof.get('location_id') == row.location_id and proof.get('grant_revision') == row.operations_grant_revision
    )


# Native-origin continuation is separate and default-off. It does not change the
# existing native deterministic id, row ownership, manager queue or legacy retry.
NATIVE_ENABLED = 'INVENTORY_NATIVE_STOCK_REQUEST_RESUME_ENABLED'


def native_binding(db, user, location_id, verify):
    from app.core.roles import has_permission
    from app.models.inventory import Location
    from app.models.ops_stock_request import OperationsStockRequestGrant
    from app.services.staff_stock_requests import staff_departments
    if (os.getenv(NATIVE_ENABLED) != 'true' or not user or not user.is_active
            or user.password_change_required or user.role == 'owner'
            or not has_permission(user.role, 'stock.request')):
        return None
    links = reviewed_links(os.getenv(SCOPE_ENV))
    link = links.get(str(user.id))
    loc = db.get(Location, location_id)
    if not link or not loc or not loc.is_active or 'Front Desk' not in staff_departments(db, user, location_id):
        return None
    ops_id, staff_id = link['operations_user_id'], link['source_staff_id']
    staff = db.scalar(select(StaffIdentity).where(StaffIdentity.source_staff_id == staff_id,
                     StaffIdentity.is_active.is_(True)))
    if not staff or not staff.employee_code.strip():
        return None
    grant = db.scalar(select(OperationsStockRequestGrant).where(
        OperationsStockRequestGrant.operations_user_id == ops_id,
        OperationsStockRequestGrant.location_id == location_id,
        OperationsStockRequestGrant.department_name == 'Front Desk',
        OperationsStockRequestGrant.enabled.is_(True)))
    if not grant:
        return None
    try:
        proof = verify(f'{ops_id}/canonical-verify')
    except HTTPException:
        return None
    if (not isinstance(proof, dict) or type(proof.get('operations_user_id')) is not int
            or proof['operations_user_id'] != ops_id or type(proof.get('source_staff_id')) is not int
            or proof['source_staff_id'] != staff_id or 'Front Desk' not in proof.get('departments', [])):
        return None
    return {'operations_user_id': ops_id, 'source_staff_id': staff_id,
            'staff_reference_id': staff.id, 'staff_employee_code': staff.employee_code,
            'location_id': location_id, 'operations_grant_revision': grant.revision}


def native_original_proof(row, client_reference, binding):
    from decimal import Decimal
    from app.services.staff_stock_requests import request_id
    if (not row or not row.requested_by_user_id or row.operations_requester_id is not None
            or row.department != 'Front Desk' or row.requisition_number != f'PR-SR-{row.id}'
            or request_id(row.requested_by_user_id, client_reference) != row.id or len(row.lines) != 1):
        return None
    line = row.lines[0]
    return {**binding, 'local_user_id': row.requested_by_user_id, 'request_id': row.id,
            'client_reference': str(client_reference), 'item_id': line.item_id,
            'quantity': str(Decimal(line.quantity).normalize()), 'note': row.justification or ''}


def check_native_original(db, row, user, verify):
    binding = native_binding(db, user, row.location_id, verify)
    if not binding or row.requested_by_user_id != user.id:
        return None
    events = db.scalars(select(AuditLog).where(AuditLog.action == 'requisition.submitted',
            AuditLog.entity_type == 'purchase_requisition', AuditLog.entity_id == row.id).limit(2)).all()
    if len(events) != 1 or events[0].actor_user_id != user.id:
        return None
    details = events[0].details or {}
    original = details.get('native_continuation')
    if details.get('source') != 'staff_stock_request' or not isinstance(original, dict):
        return None
    try:
        reference = uuid.UUID(original['client_reference'])
        expected = native_original_proof(row, reference, binding)
    except (KeyError, ValueError, TypeError, AttributeError):
        return None
    return binding if expected and original == expected else None
