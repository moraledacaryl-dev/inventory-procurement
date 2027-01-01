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
