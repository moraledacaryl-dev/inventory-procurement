"""Owner-managed count accounts, using the existing authentication and scopes."""
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field, SecretStr
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.api.deps import require_permission
from app.core.security import hash_password, verify_password
from app.db.session import get_db
from app.models.inventory import Location
from app.models.pass6 import OperationalAccessScope
from app.models.user import User
from app.services.controls import add_audit
from app.services.operational_authorization import require_global_operational_access

router=APIRouter(prefix="/users",tags=["users"])


class CountUserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1,max_length=200)
    password: SecretStr
    role: Literal["counter","inventory_manager"]
    location_ids: list[str] = Field(min_length=1,max_length=100)


def user_row(db:Session,user:User):
    return {"id":user.id,"email":user.email,"full_name":user.full_name,"role":user.role,
            "is_active":user.is_active,"password_change_required":user.password_change_required,"location_ids":list(db.scalars(select(OperationalAccessScope.location_id).where(
                OperationalAccessScope.user_id==user.id,OperationalAccessScope.is_active.is_(True))).all())}


@router.get("")
def list_count_users(db:Session=Depends(get_db),owner:User=Depends(require_permission("users.*"))):
    require_global_operational_access(db,owner)
    return [user_row(db,user) for user in db.scalars(select(User).order_by(User.full_name)).all()]


@router.post("",status_code=201)
def create_count_user(payload:CountUserCreate,db:Session=Depends(get_db),owner:User=Depends(require_permission("users.*"))):
    require_global_operational_access(db,owner)
    password=payload.password.get_secret_value()
    if len(password)<12 or len(password)>128:
        raise HTTPException(422,"Use a unique password of 12 to 128 characters")
    if not payload.full_name.strip():
        raise HTTPException(422,"Staff name is required")
    email=str(payload.email).strip().lower()
    if db.bind.dialect.name=="postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"),{"key":f"count-user:{email}"})
    if db.scalar(select(User.id).where(func.lower(User.email)==email)):
        raise HTTPException(409,"That email already has an Inventory account")
    locations=set(payload.location_ids)
    active=set(db.scalars(select(Location.id).where(Location.id.in_(locations),Location.is_active.is_(True))).all())
    if locations!=active:
        raise HTTPException(422,"Select actual active storage locations")
    user=User(email=email,full_name=payload.full_name.strip(),role=payload.role,password_hash=hash_password(password),password_change_required=True)
    db.add(user);db.flush()
    for location in sorted(locations):
        db.add(OperationalAccessScope(user_id=user.id,location_id=location,approval_limit=0,is_active=True))
    add_audit(db,actor_user_id=owner.id,action="user.count_access_created",entity_type="user",entity_id=user.id,
              details={"role":payload.role,"location_ids":sorted(locations)})
    try:
        db.commit()
    except IntegrityError:
        db.rollback();raise HTTPException(409,"Account already exists")
    return user_row(db,user)


class UserAccessUpdate(BaseModel):
    is_active: bool


@router.patch("/{user_id}/access")
def update_count_access(user_id:str,payload:UserAccessUpdate,db:Session=Depends(get_db),owner:User=Depends(require_permission("users.*"))):
    require_global_operational_access(db,owner)
    user=db.get(User,user_id)
    if not user:
        raise HTTPException(404,"User not found")
    if user.role=="owner":
        raise HTTPException(409,"Count-account controls cannot disable an owner")
    user.is_active=payload.is_active
    add_audit(db,actor_user_id=owner.id,action="user.count_access_changed",entity_type="user",entity_id=user.id,details=payload.model_dump())
    db.commit()
    return user_row(db,user)

class TemporaryPassword(BaseModel):
    password: SecretStr

@router.post("/{user_id}/temporary-password")
def reset_user_password(user_id: str, payload: TemporaryPassword, db: Session=Depends(get_db),
                        owner: User=Depends(require_permission("users.*"))):
    require_global_operational_access(db,owner)
    user=db.scalar(select(User).where(User.id==user_id).with_for_update())
    if not user: raise HTTPException(404,"User not found")
    if user.role=="owner": raise HTTPException(409,"Use the owner's own password change or recovery procedure")
    password=payload.password.get_secret_value()
    if not 12<=len(password)<=128: raise HTTPException(422,"Use a unique temporary password of 12 to 128 characters")
    if verify_password(password,user.password_hash): raise HTTPException(422,"Choose a different temporary password")
    user.password_hash=hash_password(password)
    user.password_change_required=True
    user.session_version+=1
    add_audit(db,actor_user_id=owner.id,action="user.temporary_password_issued",entity_type="user",entity_id=user.id,details={})
    db.commit()
    return user_row(db,user)
