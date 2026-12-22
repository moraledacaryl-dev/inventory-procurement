import re
import uuid
from datetime import timezone
from urllib.parse import urlparse, parse_qs
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_permission
from app.db.session import get_db
from app.core.roles import has_permission
from app.models.user import User, utcnow
from app.models.tutorial import KitchenTutorial, TutorialAssignment

router = APIRouter(prefix="/tutorials", tags=["tutorials"])
read = require_permission("recipes.read")

def owner(user: User = Depends(get_current_user)):
    if user.role != "owner":
        raise HTTPException(403, "Only the owner can publish tutorials and review staff progress.")
    return user

def youtube_id(url):
    value = urlparse(url)
    if value.scheme != "https" or value.username or value.password or value.port:
        raise ValueError("Use an HTTPS YouTube video link.")
    if value.hostname == "youtu.be":
        ident = value.path.strip("/")
    elif value.hostname in ("www.youtube.com", "youtube.com", "m.youtube.com"):
        ident = parse_qs(value.query).get("v", [""])[0] if value.path == "/watch" else value.path.split("/")[-1] if value.path.startswith("/shorts/") else ""
    else:
        ident = ""
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", ident):
        raise ValueError("Use one valid YouTube video, not a channel or playlist.")
    return ident

class Create(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    url: str = Field(max_length=1000)
    duration: int = Field(ge=1, le=14400)
    user_ids: list[str] = Field(min_length=1, max_length=500)

class Sample(BaseModel):
    actor_id: str = Field(min_length=1,max_length=36)
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    duration: int = Field(ge=1, le=14400)

def merge(ranges, start, end):
    result = []
    for a, b in sorted([*ranges, [start,end]]):
        if result and a <= result[-1][1]:
            result[-1][1] = max(result[-1][1], b)
        else:
            result.append([a,b])
    return result

def progress(a,t):
    count = sum(b-x for x,b in a.ranges)
    resume = a.ranges[0][1] if a.ranges and a.ranges[0][0] == 0 else 0
    return {"watched_seconds": count, "percent": min(100, count*100//t.duration), "resume": resume,
            "completed_at": a.completed_at, "last_seen": a.last_seen}

def card(t):
    return {"id":t.id,"title":t.title,"youtube_id":t.youtube_id,"duration":t.duration,"active":t.active}

@router.get("")
def assigned(user: User=Depends(read), db: Session=Depends(get_db)):
    return [{**card(t), **progress(a,t)} for t,a in db.execute(select(KitchenTutorial,TutorialAssignment).join(TutorialAssignment).where(TutorialAssignment.user_id==user.id, KitchenTutorial.active.is_(True))).all()]

@router.get("/staff")
def staff(user: User=Depends(owner), db: Session=Depends(get_db)):
    return [{"id":u.id,"name":u.full_name,"role":u.role} for u in db.scalars(select(User).where(User.is_active.is_(True)).order_by(User.full_name)) if has_permission(u.role,"recipes.read")]

@router.get("/overview")
def overview(user: User=Depends(owner), db: Session=Depends(get_db)):
    return [{**card(t),"staff":[{"id":u.id,"name":u.full_name,**progress(a,t)} for a,u in db.execute(select(TutorialAssignment,User).join(User).where(TutorialAssignment.tutorial_id==t.id)).all()]} for t in db.scalars(select(KitchenTutorial).order_by(KitchenTutorial.created_at.desc()))]

@router.post("")
def create(body: Create, user: User=Depends(owner), db: Session=Depends(get_db)):
    try: ident=youtube_id(body.url)
    except ValueError as exc: raise HTTPException(422,str(exc))
    ids=set(body.user_ids)
    valid={u.id for u in db.scalars(select(User).where(User.id.in_(ids),User.is_active.is_(True))) if has_permission(u.role,"recipes.read")}
    if ids != valid or not body.title.strip():
        raise HTTPException(422,"Choose active staff and enter a title.")
    row=KitchenTutorial(id=str(uuid.uuid4()),title=body.title.strip(),youtube_id=ident,duration=body.duration,created_by=user.id)
    db.add(row); db.flush()
    db.add_all([TutorialAssignment(tutorial_id=row.id,user_id=i,ranges=[],resume=0) for i in ids])
    db.commit()
    return card(row)

@router.post("/{tutorial_id}/archive")
def archive(tutorial_id:str,user:User=Depends(owner),db:Session=Depends(get_db)):
    row=db.get(KitchenTutorial,tutorial_id)
    if not row: raise HTTPException(404,"Tutorial not found")
    row.active=False
    db.commit()
    return card(row)

@router.post("/{tutorial_id}/progress")
def record(tutorial_id:str, body:Sample,user:User=Depends(read),db:Session=Depends(get_db)):
    if body.actor_id != user.id: raise HTTPException(409,"Signed-in account changed. Reopen this tutorial.")
    t=db.get(KitchenTutorial,tutorial_id)
    a=db.scalar(select(TutorialAssignment).where(TutorialAssignment.tutorial_id==tutorial_id,TutorialAssignment.user_id==user.id).with_for_update())
    if not a or not t or not t.active: raise HTTPException(404,"Assigned tutorial not found")
    if abs(body.duration-t.duration)>2: raise HTTPException(422,"Video duration does not match the assigned tutorial. Ask the owner to check its length.")
    now=utcnow()
    last=a.last_seen
    elapsed=(now-last.replace(tzinfo=timezone.utc)).total_seconds() if last else 0
    # First/idle sample establishes position only, not viewing credit. Reject seeks and impossible playback speeds.
    if last and 0 < elapsed <= 12 and body.start <= body.end <= t.duration and abs(body.start-a.resume)<=1 and 0 < body.end-body.start <= min(12,elapsed*2+1):
        a.ranges=merge(a.ranges,body.start,body.end)
    a.resume=min(body.end,t.duration)
    a.last_seen=now
    if not a.completed_at and sum(b-x for x,b in a.ranges)*100>=t.duration*95:
        a.completed_at=now
    db.commit()
    return progress(a,t)
