"""Emergency (SOS) alerts: raise, notify family + contacts, acknowledge, resolve, escalate.

Best-effort coordination only - it is NOT an emergency-dispatch service, and the UI says so.
"""
import hashlib
from datetime import timedelta
from fastapi import HTTPException
from sqlalchemy import select, update
from app.core import config
from app.models import ElderlyProfile, EmergencyAlert, EmergencyContact, User
from app.reminders import render
from app.services import audit, family_users, notify, send_once, utcnow
from app.utils import out, to_local

LIVE = ("ACTIVE", "ACKNOWLEDGED")


def map_url(a):
    return f"https://www.google.com/maps?q={a.latitude},{a.longitude}" if a.latitude is not None else None


def ser_alert(db, a, viewer) -> dict:
    d = out(a, "id", "status", "message", "latitude", "longitude", "created_at", "acknowledged_at", "resolved_at")
    d["map_url"] = map_url(a)
    if viewer.role != "ELDERLY":
        e = db.get(User, a.elderly_id)
        d.update(elderly_name=e.name if e else None, elderly_phone=e.phone if e else None, address=a.address)
    if a.acknowledged_by:
        u = db.get(User, a.acknowledged_by)
        d["acknowledged_by"] = u.name if u else None
    return d


def _h(addr: str) -> str:
    return hashlib.sha1(addr.lower().encode()).hexdigest()[:12]


def _recipients(db, elder):
    """(family users, contact emails not already covered by a family account)."""
    fam = family_users(db, elder.id)
    seen = {f.email.lower() for f in fam}
    contacts = []
    for c in db.scalars(select(EmergencyContact).where(EmergencyContact.elderly_id == elder.id)
                        .order_by(EmergencyContact.priority, EmergencyContact.id)):
        if c.email and c.email.lower() not in seen:
            seen.add(c.email.lower())
            contacts.append(c)
    return fam, contacts


def _email_body(elder, a, kind, who):
    when = to_local(a.created_at, elder.timezone)
    head = ("URGENT: this emergency alert has NOT been answered yet." if kind == "ESC"
            else f"{elder.name} pressed the emergency (SOS) button.")
    lines = [f"Time: {when:%d %b %Y, %H:%M} ({elder.timezone})", f"Phone: {elder.phone or 'not on file'}"]
    if a.message:
        lines.append(f"Message: {a.message}")
    if a.address:
        lines.append(f"Home address: {a.address}")
    if a.latitude is not None:
        lines.append(f"Location: {map_url(a)}")
    steps = ["Please call them now.", f"If you cannot reach them, call local emergency services ({config.EMERGENCY_NUMBER})."]
    if config.APP_BASE_URL:
        steps.append(f"Family members can acknowledge the alert here: {config.APP_BASE_URL}/app/alerts")
    text, html = render(f"Hello {who},", [(head, lines), ("What to do", steps)],
                        "CareConnect is a coordination tool, not an emergency service.")
    subject = (f"URGENT - no response yet: {elder.name}'s emergency alert" if kind == "ESC"
               else f"URGENT: {elder.name} pressed the emergency button")
    return subject, text, html


def dispatch(db, a, elder, kind="NEW") -> dict:
    """In-app notifications (committed first, so they exist even if SMTP is slow), then emails."""
    fam, contacts = _recipients(db, elder)
    suffix = ":esc" if kind == "ESC" else ""
    msg = (f"Emergency alert from {elder.name} has not been answered yet. Please contact them now." if kind == "ESC"
           else f"EMERGENCY: {elder.name} pressed the SOS button. Please contact them now.")
    for f in fam:
        notify(db, f.id, "EMERGENCY", msg, f"sos:{a.id}:{f.id}{suffix}")
    if kind == "ESC" or not (fam or contacts):  # safety net: nobody else to tell -> admin
        for adm in db.scalars(select(User).where(User.role == "ADMIN", User.is_active.is_(True))):
            notify(db, adm.id, "EMERGENCY",
                   f"Emergency alert from {elder.name} has not been answered yet." if kind == "ESC"
                   else f"Emergency alert from {elder.name}: no family or contact email to notify.",
                   f"sos:{a.id}:{adm.id}{suffix}")
    db.commit()
    sent = 0
    for f in fam:
        s, t, h = _email_body(elder, a, kind, f.name)
        sent += send_once(db, f.id, f.email, s, t, h, f"sos:{a.id}{suffix}:{_h(f.email)}")
    for c in contacts:
        s, t, h = _email_body(elder, a, kind, c.name)
        sent += send_once(db, None, c.email, s, t, h, f"sos:{a.id}{suffix}:{_h(c.email)}")
    db.commit()
    return {"family": len(fam), "contact_emails": len(contacts), "emails": sent}


def create_sos(db, elder, message=None, lat=None, lng=None):
    """Returns (alert, created, notified). A second press within 10 minutes returns the live alert
    instead of spamming everyone again."""
    live = db.scalar(select(EmergencyAlert).where(
        EmergencyAlert.elderly_id == elder.id, EmergencyAlert.status.in_(LIVE),
        EmergencyAlert.created_at >= utcnow() - timedelta(minutes=10)).order_by(EmergencyAlert.id.desc()))
    if live:
        return live, False, None
    prof = db.scalar(select(ElderlyProfile).where(ElderlyProfile.user_id == elder.id))
    a = EmergencyAlert(elderly_id=elder.id, message=message, latitude=lat, longitude=lng,
                       address=prof.address if prof else None)
    db.add(a)
    db.flush()
    audit(db, elder.id, "SOS_RAISED", a.id)
    db.commit()  # the alert exists before any slow network work starts
    return a, True, dispatch(db, a, elder)


def alert_move(db, aid, frm, to, **vals):
    """Atomic compare-and-set, same idea as services.move: only one caller wins a race."""
    res = db.execute(update(EmergencyAlert).where(EmergencyAlert.id == aid, EmergencyAlert.status.in_(frm))
                     .values(status=to, **vals))
    if res.rowcount != 1:
        db.rollback()
        raise HTTPException(409, "This alert cannot be changed that way right now")


def escalate_stale(db) -> int:
    """Alerts still unanswered after ALERT_ESCALATION_MINUTES are re-sent (family, contacts, admin)."""
    cutoff = utcnow() - timedelta(minutes=config.ALERT_ESCALATION_MINUTES)
    n = 0
    for a in db.scalars(select(EmergencyAlert).where(EmergencyAlert.status == "ACTIVE", EmergencyAlert.escalated.is_(False),
                                                     EmergencyAlert.created_at <= cutoff)).all():
        res = db.execute(update(EmergencyAlert).where(EmergencyAlert.id == a.id, EmergencyAlert.status == "ACTIVE",
                                                      EmergencyAlert.escalated.is_(False)).values(escalated=True))
        if res.rowcount != 1:
            db.rollback()
            continue
        audit(db, None, "SOS_ESCALATED", a.id)
        db.commit()
        elder = db.get(User, a.elderly_id)
        if elder:
            dispatch(db, a, elder, "ESC")
        n += 1
    return n
