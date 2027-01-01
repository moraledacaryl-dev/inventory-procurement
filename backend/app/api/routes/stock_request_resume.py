"""Read-only continuation of one canonical Reception request submitted in Operations."""
import os
import uuid
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.api.deps import require_permission
from app.api.routes import ops_stock_requests as bridge
from app.db.session import get_db
from app.models.inventory import Location
from app.models.ops_stock_request import OperationsStockRequestGrant
from app.models.procurement import PurchaseRequisition
from app.models.staff_identity import StaffIdentity
from app.models.user import User
from app.services.staff_stock_requests import staff_departments

router = APIRouter(tags=['stock-request-resume'])
from app.services.stock_request_continuation import SCOPE_ENV, reviewed_links, original_identity_matches

class ResumeInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    client_reference: uuid.UUID


@router.post('/staff-stock-requests/resume-operations')
def resume_operations_request(
    p: ResumeInput, db: Session=Depends(get_db),
    user: User=Depends(require_permission('stock.request')),
    expected_actor: str | None=Header(default=None, alias='X-Inventory-Request-Actor'),
):
    # No legacy omission for this new cross-app path. Never accept an actor ID
    # from a form, a request URL, a display name or an existing Staff ref alone.
    if expected_actor != str(user.id):
        raise HTTPException(409, 'Your signed-in account changed. Reopen Request stock before continuing.')
    links = reviewed_links(os.getenv(SCOPE_ENV))
    link = links.get(str(user.id))
    if not link or not user.is_active or user.password_change_required or user.role == 'owner':
        raise HTTPException(403, 'Reviewed Reception request identity required.')
    ops_id, staff_id = link['operations_user_id'], link['source_staff_id']
    staff = db.scalar(select(StaffIdentity).where(StaffIdentity.source_staff_id == staff_id, StaffIdentity.is_active.is_(True)))
    if not staff:
        raise HTTPException(403, 'Reviewed Reception request identity required.')
    proof = bridge.ops_call(f'{ops_id}/canonical-verify')
    if (not isinstance(proof, dict) or type(proof.get('operations_user_id')) is not int
            or proof['operations_user_id'] != ops_id or type(proof.get('source_staff_id')) is not int
            or proof['source_staff_id'] != staff_id or 'Front Desk' not in proof.get('departments', [])):
        raise HTTPException(403, 'Reviewed Reception request identity required.')

    # The immutable reference and the proven original Operations actor
    # reproduce the authoritative original PR identity. No write or new PR.
    identifier = str(uuid.uuid5(uuid.NAMESPACE_URL, f'hidden-oasis/operations-stock-request/{ops_id}/{p.client_reference}'))
    row = db.get(PurchaseRequisition, identifier)
    if (not row or row.operations_requester_id != ops_id or row.requested_by_user_id is not None
            or row.department != 'Front Desk' or row.requisition_number != f'PR-OP-{identifier}'):
        raise HTTPException(404, 'Original request not found. Retry the original Operations request; do not create another.')
    if not original_identity_matches(db, row, staff_id):
        raise HTTPException(403, 'Original request has no matching reviewed Staff identity. Retry in Operations.')
    loc = db.get(Location, row.location_id)
    if not loc or not loc.is_active or 'Front Desk' not in staff_departments(db, user, loc.id):
        raise HTTPException(403, 'Your Reception store is not assigned.')
    grant = db.scalar(select(OperationsStockRequestGrant).where(
        OperationsStockRequestGrant.operations_user_id == ops_id,
        OperationsStockRequestGrant.location_id == loc.id,
        OperationsStockRequestGrant.department_name == 'Front Desk',
        OperationsStockRequestGrant.enabled.is_(True),
        OperationsStockRequestGrant.revision == row.operations_grant_revision,
    ))
    if not grant:
        raise HTTPException(403, 'Original store assignment changed; ask your manager to review.')
    return bridge.public_view(db,row)


class NativeLinkInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_id: uuid.UUID | None = None
    client_reference: uuid.UUID | None = None


class NativeResumeInput(bridge.Actor):
    request_id: uuid.UUID


@router.post('/staff-stock-requests/native-resume-link')
def native_resume_link(p: NativeLinkInput, db: Session=Depends(get_db),
        user: User=Depends(require_permission('stock.request')),
        expected_actor: str | None=Header(default=None, alias='X-Inventory-Request-Actor')):
    from app.services.stock_request_continuation import NATIVE_ENABLED, check_native_original
    from app.services.staff_stock_requests import request_id
    if expected_actor != str(user.id):
        raise HTTPException(409, 'Your signed-in account changed. Reopen Request stock before continuing.')
    if os.getenv(NATIVE_ENABLED) != 'true':
        raise HTTPException(404, 'Request continuation is not enabled.')
    if (p.request_id is None) == (p.client_reference is None):
        raise HTTPException(422, 'Choose one original request reference.')
    identifier = str(p.request_id) if p.request_id else request_id(user.id, p.client_reference)
    row = db.get(PurchaseRequisition, identifier)
    if not row or row.requested_by_user_id != user.id:
        raise HTTPException(404, 'Original request not confirmed. Retry the original without changing it.')
    if not check_native_original(db, row, user, bridge.ops_call):
        raise HTTPException(403, 'The original request has no current reviewed cross-app scope.')
    return {'url': f'https://operations.hiddenoasis.app/stock-requests/resume?ref={row.id}'}


@router.post('/integrations/stock-requests/resume-native')
def resume_native(p: NativeResumeInput, db: Session=Depends(get_db), _=Depends(bridge.command_auth)):
    from app.services.stock_request_continuation import NATIVE_ENABLED, check_native_original
    if os.getenv(NATIVE_ENABLED) != 'true':
        raise HTTPException(404, 'Request continuation is not enabled.')
    # Resolve exact reverse mapping only. Never accept a local user from the
    # request body, use the caller's name, or assume a Staff import grants access.
    links = reviewed_links(os.getenv(SCOPE_ENV))
    locals_ = [local for local, entry in links.items() if entry['operations_user_id'] == p.operations_user_id]
    if len(locals_) != 1:
        raise HTTPException(403, 'Reviewed Reception request identity required.')
    user = db.get(User, locals_[0])
    row = db.get(PurchaseRequisition, str(p.request_id))
    if not row or not user or row.requested_by_user_id != user.id:
        raise HTTPException(404, 'Original request not found.')
    binding = check_native_original(db, row, user, bridge.ops_call)
    if not binding or binding['operations_user_id'] != p.operations_user_id:
        raise HTTPException(403, 'The original request has no current reviewed cross-app scope.')
    return bridge.public_view(db, row)


@router.get('/staff-stock-requests/native-resume-access')
def native_resume_access(user: User=Depends(require_permission('stock.request')),
        expected_actor: str | None=Header(default=None, alias='X-Inventory-Request-Actor')):
    from app.services.stock_request_continuation import NATIVE_ENABLED
    if expected_actor != str(user.id):
        raise HTTPException(409, 'Your signed-in account changed. Reopen Request stock before continuing.')
    # Navigation hint only; actual read rechecks original proof and both scopes.
    return {'enabled': os.getenv(NATIVE_ENABLED) == 'true' and user.role != 'owner'
            and str(user.id) in reviewed_links(os.getenv(SCOPE_ENV))}
