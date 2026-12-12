"""Quarterly (or custom-interval) body checkups + reminder/email preferences."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from app.deps import get_db, require
from app.models import HealthCheckup, ReminderSetting, Role
from app.reminders import checkup_status
from app.schemas import CheckupDoneIn, CheckupIn, CheckupPatch, ReminderSettingsIn
from app.services import get_settings
from app.utils import add_months, local_today, out, patch

router = APIRouter(tags=["health"])
EL = Depends(require(Role.ELDERLY))


def chk_out(c, today):
    d = out(c, "id", "title", "provider", "interval_months", "last_done", "next_due", "notes", "active")
    left = (c.next_due - today).days
    d.update(days_left=left, status=checkup_status(left))
    return d


def _own(db, cid, user):
    c = db.get(HealthCheckup, cid)
    if not c or c.elderly_id != user.id:
        raise HTTPException(404, "Not found")
    return c


@router.get("/checkups")
def list_checkups(archived: bool = False, user=EL, db=Depends(get_db)):
    q = select(HealthCheckup).where(HealthCheckup.elderly_id == user.id)
    if not archived:
        q = q.where(HealthCheckup.active.is_(True))
    today = local_today(user)
    return [chk_out(c, today) for c in db.scalars(q.order_by(HealthCheckup.next_due, HealthCheckup.id))]


@router.post("/checkups", status_code=201)
def add_checkup(d: CheckupIn, user=EL, db=Depends(get_db)):
    today = local_today(user)
    if d.last_done and d.last_done > today:
        raise HTTPException(422, "Last checkup date cannot be in the future")
    c = HealthCheckup(elderly_id=user.id, title=d.title, provider=d.provider, interval_months=d.interval_months,
                      last_done=d.last_done, notes=d.notes,
                      next_due=d.next_due or add_months(d.last_done or today, d.interval_months))
    db.add(c)
    db.commit()
    return chk_out(c, today)


@router.patch("/checkups/{cid}")
def edit_checkup(cid: int, d: CheckupPatch, user=EL, db=Depends(get_db)):
    c, today = _own(db, cid, user), local_today(user)
    data = d.model_dump(exclude_unset=True)
    if data.get("last_done") and data["last_done"] > today:
        raise HTTPException(422, "Last checkup date cannot be in the future")
    patch(c, data, nonnull=("title", "interval_months", "next_due", "active"))
    if "next_due" not in data and ("interval_months" in data or "last_done" in data) and c.last_done:
        c.next_due = add_months(c.last_done, c.interval_months)  # schedule follows the new interval/date
    db.commit()
    return chk_out(c, today)


@router.post("/checkups/{cid}/done")
def checkup_done(cid: int, d: CheckupDoneIn, user=EL, db=Depends(get_db)):
    """Mark the checkup as done and roll the next due date forward by the interval (3 months by default)."""
    c, today = _own(db, cid, user), local_today(user)
    on = d.done_on or today
    if on > today:
        raise HTTPException(422, "Done date cannot be in the future")
    c.last_done, c.next_due = on, add_months(on, c.interval_months)
    if d.notes:
        c.notes = d.notes
    db.commit()
    return chk_out(c, today)


@router.delete("/checkups/{cid}", status_code=204)
def archive_checkup(cid: int, user=EL, db=Depends(get_db)):
    _own(db, cid, user).active = False  # archived, not erased
    db.commit()


# ---- reminder / email preferences
def _settings_out(user, s):
    return {"email": user.email, "email_reminders": s.email_reminders, "family_email_updates": s.family_email_updates}


@router.get("/reminder-settings")
def get_reminder_settings(user=EL, db=Depends(get_db)):
    return _settings_out(user, get_settings(db, user.id))


@router.put("/reminder-settings")
def set_reminder_settings(d: ReminderSettingsIn, user=EL, db=Depends(get_db)):
    s = db.scalar(select(ReminderSetting).where(ReminderSetting.user_id == user.id))
    if not s:
        s = ReminderSetting(user_id=user.id, email_reminders=True, family_email_updates=True)
        db.add(s)
    patch(s, d.model_dump(exclude_unset=True), nonnull=("email_reminders", "family_email_updates"))
    db.commit()
    return _settings_out(user, s)
