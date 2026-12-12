from datetime import datetime, timezone
from fastapi import HTTPException
from sqlalchemy import select, update
from app.mailer import send_email
from app.models import (AuditEvent, EmailLog, FamilyConnection, Notification, ReminderSetting, User,
                        VolunteerRequest)


def utcnow():
    return datetime.now(timezone.utc)


def audit(db, actor_id, action, target=""):
    db.add(AuditEvent(actor_id=actor_id, action=action, target=str(target)))


def notify(db, user_id, kind, message, dedupe_key=None) -> bool:
    if dedupe_key and db.scalar(select(Notification.id).where(Notification.dedupe_key == dedupe_key)):
        return False
    db.add(Notification(user_id=user_id, type=kind, message=message[:200], dedupe_key=dedupe_key))
    return True


def approved_family_ids(db, elderly_id):
    return list(db.scalars(select(FamilyConnection.family_id).where(
        FamilyConnection.elderly_id == elderly_id, FamilyConnection.status == "APPROVED")))


def get_request(db, rid) -> VolunteerRequest:
    r = db.get(VolunteerRequest, rid)
    if not r:
        raise HTTPException(404, "Request not found")
    return r


def move(db, rid, frm, to, extra=(), **vals):
    """Atomic compare-and-set status change: only one caller can win a race."""
    res = db.execute(update(VolunteerRequest).where(
        VolunteerRequest.id == rid, VolunteerRequest.status.in_(frm), *extra).values(status=to, **vals))
    if res.rowcount != 1:
        db.rollback()
        raise HTTPException(409, "This request cannot be changed that way right now")


def ser_request(db, r, viewer):
    d = {"id": r.id, "category": r.category, "status": r.status,
         "requested_time": r.requested_time, "created_at": r.created_at}
    from app.utils import val
    d = {k: val(v) for k, v in d.items()}
    if viewer.role == "FAMILY":
        return d
    d.update(description=r.description, location=r.location)
    if viewer.role in ("ELDERLY", "ADMIN") and r.volunteer_id:
        v = db.get(User, r.volunteer_id)
        d["volunteer_name"] = v.name if v else None
    if viewer.role == "ADMIN":
        e = db.get(User, r.elderly_id)
        d["elderly_name"] = e.name if e else None
    if viewer.role == "VOLUNTEER":
        mine = r.volunteer_id == viewer.id
        e = db.get(User, r.elderly_id) if mine else None
        d["elderly_name"] = e.name if e else "Neighbour"
        d["elderly_phone"] = e.phone if e else None
        d["mine"] = mine
    return d


def family_users(db, elderly_id):
    """Active, approved family members of an elderly person."""
    return list(db.scalars(select(User).join(FamilyConnection, FamilyConnection.family_id == User.id).where(
        FamilyConnection.elderly_id == elderly_id, FamilyConnection.status == "APPROVED",
        User.is_active.is_(True)).order_by(User.id)))


def get_settings(db, uid) -> ReminderSetting:
    """Reminder preferences; everything is ON until the person turns it off."""
    s = db.scalar(select(ReminderSetting).where(ReminderSetting.user_id == uid))
    return s or ReminderSetting(user_id=uid, email_reminders=True, family_email_updates=True)


def send_once(db, user_id, to, subject, text, html, key) -> bool:
    """Send an email at most once per dedupe key. FAILED attempts are retried on the next run.
    Caller commits. Returns True if the message went out (or was logged in log-only mode)."""
    row = db.scalar(select(EmailLog).where(EmailLog.dedupe_key == key))
    if row and row.status != "FAILED":
        return False
    if not row:
        row = EmailLog(user_id=user_id, to_email=to, subject=subject[:200], dedupe_key=key[:100])
        db.add(row)
    row.status, row.error = send_email(to, subject, text, html)
    db.flush()
    return row.status in ("SENT", "LOGGED")
