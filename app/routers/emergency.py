"""Emergency SOS alerts. Elderly raise them; approved family acknowledge/resolve; admin can view."""
from datetime import timedelta
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select
from app.alerts import LIVE, alert_move, create_sos, escalate_stale, ser_alert
from app.core import config
from app.deps import cron_auth, current_user, get_db, require
from app.models import EmergencyAlert, FamilyConnection, Role, User
from app.schemas import LocationIn, SosIn
from app.services import approved_family_ids, audit, family_users, notify, utcnow
from app.utils import as_utc

router = APIRouter(tags=["emergency"])
ELD, FAM = Depends(require(Role.ELDERLY)), Depends(require(Role.FAMILY))


def _alert(db, aid) -> EmergencyAlert:
    a = db.get(EmergencyAlert, aid)
    if not a:
        raise HTTPException(404, "Not found")
    return a


def _is_family_of(db, user, a) -> bool:
    return user.id in approved_family_ids(db, a.elderly_id)


def _tell(db, a, elder, msg, key, skip=None):
    """In-app notice to the elderly person and all approved family (except `skip`)."""
    for uid in [elder.id] + [f.id for f in family_users(db, elder.id)]:
        if uid != skip:
            notify(db, uid, "EMERGENCY", msg, f"{key}:{uid}")


@router.post("/emergency/sos", status_code=201)
def sos(d: SosIn, response: Response, user=ELD, db=Depends(get_db)):
    a, created, notified = create_sos(db, user, d.message, d.latitude, d.longitude)
    if not created:
        response.status_code = 200
    out = ser_alert(db, a, user)
    out.update(duplicate=not created, emergency_number=config.EMERGENCY_NUMBER,
               notified=notified or {"family": 0, "contact_emails": 0, "emails": 0})
    return out


@router.post("/emergency/alerts/{aid}/location")
def add_location(aid: int, d: LocationIn, user=ELD, db=Depends(get_db)):
    """The browser sends the position after the alert (never delays it); family get a follow-up."""
    a = _alert(db, aid)
    if a.elderly_id != user.id:
        raise HTTPException(404, "Not found")
    if a.status not in LIVE or as_utc(a.created_at) < utcnow() - timedelta(minutes=30):
        raise HTTPException(409, "This alert is no longer active")
    first = a.latitude is None
    a.latitude, a.longitude = d.latitude, d.longitude
    if first:
        from app.alerts import map_url
        for f in family_users(db, user.id):
            notify(db, f.id, "EMERGENCY", f"{user.name} shared a location: {map_url(a)}", f"sosloc:{a.id}:{f.id}")
    db.commit()
    return ser_alert(db, a, user)


@router.get("/emergency/alerts")
def list_alerts(user=Depends(current_user), db=Depends(get_db)):
    q = select(EmergencyAlert).order_by(EmergencyAlert.id.desc()).limit(100)
    if user.role == "ELDERLY":
        q = q.where(EmergencyAlert.elderly_id == user.id)
    elif user.role == "FAMILY":
        q = q.where(EmergencyAlert.elderly_id.in_(select(FamilyConnection.elderly_id).where(
            FamilyConnection.family_id == user.id, FamilyConnection.status == "APPROVED")))
    elif user.role != "ADMIN":
        raise HTTPException(403, "You do not have access to this")
    return [ser_alert(db, a, user) for a in db.scalars(q)]


@router.post("/emergency/alerts/{aid}/acknowledge")
def acknowledge(aid: int, user=FAM, db=Depends(get_db)):
    a = _alert(db, aid)
    if not _is_family_of(db, user, a):
        raise HTTPException(404, "Not found")
    alert_move(db, aid, ("ACTIVE",), "ACKNOWLEDGED", acknowledged_by=user.id, acknowledged_at=utcnow())
    audit(db, user.id, "SOS_ACKNOWLEDGED", aid)
    _tell(db, a, db.get(User, a.elderly_id), f"{user.name} saw the emergency alert and is responding.", f"sosack:{aid}", skip=user.id)
    db.commit()
    db.refresh(a)
    return ser_alert(db, a, user)


@router.post("/emergency/alerts/{aid}/resolve")
def resolve(aid: int, user=Depends(require(Role.ELDERLY, Role.FAMILY)), db=Depends(get_db)):
    a = _alert(db, aid)
    if not (a.elderly_id == user.id or (user.role == "FAMILY" and _is_family_of(db, user, a))):
        raise HTTPException(404, "Not found")
    alert_move(db, aid, LIVE, "RESOLVED", resolved_at=utcnow())
    audit(db, user.id, "SOS_RESOLVED", aid)
    who = "marked themselves safe" if user.id == a.elderly_id else f"was marked resolved by {user.name}"
    elder = db.get(User, a.elderly_id)
    _tell(db, a, elder, f"The emergency alert for {elder.name} {who}." if user.id != a.elderly_id
          else f"{elder.name} says they are safe. The emergency alert is resolved.", f"sosres:{aid}", skip=user.id)
    db.commit()
    db.refresh(a)
    return ser_alert(db, a, user)


@router.post("/emergency/alerts/{aid}/cancel")
def cancel(aid: int, user=ELD, db=Depends(get_db)):
    """False alarm - only the elderly person can cancel."""
    a = _alert(db, aid)
    if a.elderly_id != user.id:
        raise HTTPException(404, "Not found")
    alert_move(db, aid, LIVE, "CANCELLED", resolved_at=utcnow())
    audit(db, user.id, "SOS_CANCELLED", aid)
    _tell(db, a, user, f"False alarm: {user.name} cancelled the emergency alert.", f"soscan:{aid}", skip=user.id)
    db.commit()
    db.refresh(a)
    return ser_alert(db, a, user)


@router.get("/internal/escalate", dependencies=[Depends(cron_auth)])
def escalate(db=Depends(get_db)):
    """Call every few minutes (external pinger or Vercel Pro cron) to re-alert unanswered SOS."""
    return {"escalated": escalate_stale(db)}
