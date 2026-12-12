"""Scheduled reminders: in-app notifications + twice-daily email digests + quarterly checkup reminders.

Everything is idempotent (dedupe keys), so a retried or double-fired cron never spams anyone.
"""
import html as _html
import logging
from datetime import date, timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import func, select
from app.core import config
from app.models import (Appointment, DailyCheckIn, HealthCheckup, Medicine, MedicineSchedule, User)
from app.services import family_users, get_settings, notify, send_once, utcnow
from app.utils import to_local

log = logging.getLogger("careconnect.reminders")
SLOTS = ("morning", "evening", "auto", "none")


# ------------------------------------------------------------------ helpers
def checkup_status(days_left: int) -> str:
    return "OVERDUE" if days_left < 0 else "DUE_SOON" if days_left <= 14 else "UPCOMING"


def checkup_stage(days_left: int) -> str | None:
    """Reminder stages: 14 days, 7 days, 1 day/today, then weekly while overdue."""
    if days_left < 0:
        return "OVD"
    return "T1" if days_left <= 1 else "T7" if days_left <= 7 else "T14" if days_left <= 14 else None


def checkup_line(c, left: int) -> str:
    when = ("is overdue by %d day(s)" % -left if left < 0 else "is due today" if left == 0
            else "is due tomorrow" if left == 1 else f"is due in {left} days")
    return f"{c.title} {when} ({c.next_due:%d %b %Y})"


def slots_for(user, now, slot) -> list[str]:
    """Which email slots this run covers for this user. Fixed slots (cron at set times) cover everyone;
    'auto' (run hourly) only fires in the user's own local morning/evening hour."""
    if slot in ("morning", "evening"):
        return [slot]
    if slot == "none":
        return []
    hour = to_local(now, user.timezone).hour
    return ["morning"] if hour == config.MORNING_HOUR else ["evening"] if hour == config.EVENING_HOUR else []


def todays_doses(db, user_id, today: date):
    rows = []
    for m in db.scalars(select(Medicine).where(Medicine.elderly_id == user_id, Medicine.active.is_(True))):
        if (m.start_date and m.start_date > today) or (m.end_date and m.end_date < today):
            continue
        for s in m.schedules:
            if s.recurrence != "AS_NEEDED":
                rows.append((s.time, m.name, m.instructions))
    return sorted(rows)


def render(greeting, sections, footer):
    """sections: [(heading, [lines])] -> (plain text, html). Large type: the readers are elderly."""
    text, h = [greeting, ""], [f"<div style='font:20px/1.6 Arial,sans-serif;max-width:640px'><p>{_html.escape(greeting)}</p>"]
    for head, lines in sections:
        text += [head.upper(), *[f"  - {x}" for x in lines], ""]
        h.append(f"<h2 style='font-size:22px;margin:18px 0 4px'>{_html.escape(head)}</h2><ul>"
                 + "".join(f"<li>{_html.escape(x)}</li>" for x in lines) + "</ul>")
    text += [footer]
    h.append(f"<p style='color:#444;font-size:16px;border-top:1px solid #ccc;padding-top:10px'>{_html.escape(footer)}</p></div>")
    return "\n".join(text), "".join(h)


FOOTER = ("CareConnect is a reminder tool, not a medical or emergency service. In an emergency call "
          f"{config.EMERGENCY_NUMBER}. You can turn these emails off in Profile > Reminders.")


def build_digest(db, e, slot, now, today):
    sections = []
    doses = todays_doses(db, e.id, today)
    if slot == "evening":
        doses = [d for d in doses if d[0] >= "15:00"]
    if doses:
        sections.append(("Medicines today" if slot == "morning" else "Medicines this evening",
                         [f"{t} - {n}" + (f" ({i})" if i else "") for t, n, i in doses]))
    appts = db.scalars(select(Appointment).where(Appointment.elderly_id == e.id, Appointment.starts_at > now,
                                                 Appointment.starts_at <= now + timedelta(hours=24))
                       .order_by(Appointment.starts_at))
    lines = [f"{a.title} at {to_local(a.starts_at, e.timezone):%d %b, %H:%M}" + (f", {a.location}" if a.location else "")
             for a in appts]
    if lines:
        sections.append(("Appointments in the next 24 hours", lines))
    lines = []
    for c in db.scalars(select(HealthCheckup).where(HealthCheckup.elderly_id == e.id, HealthCheckup.active.is_(True))
                        .order_by(HealthCheckup.next_due)):
        left = (c.next_due - today).days
        if left <= 14:
            lines.append(checkup_line(c, left))
    if lines:
        sections.append(("Health checkup reminder", lines))
    checked = db.scalar(select(DailyCheckIn.id).where(DailyCheckIn.elderly_id == e.id, DailyCheckIn.day == today))
    sections.append(("Daily check-in", ["Thank you for checking in today."] if checked else
                    ["Please open CareConnect and tell us how you are feeling today."]))
    if config.APP_BASE_URL:
        sections.append(("Open CareConnect", [config.APP_BASE_URL + "/app/dashboard"]))
    greeting = f"Good {slot}, {e.name}."
    text, html = render(greeting, sections, FOOTER)
    return f"CareConnect {slot} reminder - {today:%d %b %Y}", text, html


# ------------------------------------------------------------------ per-person work
def process_elder(db, e, now, slot) -> tuple[int, int]:
    """Returns (in-app notifications created, emails sent)."""
    today = to_local(now, e.timezone).date()
    week = f"{today.isocalendar().year}W{today.isocalendar().week}"
    created = emails = 0
    cfg = get_settings(db, e.id)
    family = family_users(db, e.id)

    # --- quarterly checkups: in-app at 14d / 7d / 1d, then weekly while overdue (family told when overdue)
    for c in db.scalars(select(HealthCheckup).where(HealthCheckup.elderly_id == e.id, HealthCheckup.active.is_(True))):
        left = (c.next_due - today).days
        stage = checkup_stage(left)
        if not stage:
            continue
        tag = f"{stage}:{week}" if stage == "OVD" else stage
        created += notify(db, e.id, "CHECKUP", f"Reminder: {checkup_line(c, left)}.", f"chk:{c.id}:{c.next_due}:{tag}")
        if stage == "OVD":
            for f in family:
                created += notify(db, f.id, "CHECKUP", f"{e.name}'s health checkup '{c.title}' is overdue.",
                                  f"chkf:{c.id}:{c.next_due}:{week}:{f.id}")

    # --- twice-daily emails
    for s in slots_for(e, now, slot):
        if cfg.email_reminders:
            subject, text, html = build_digest(db, e, s, now, today)
            emails += send_once(db, e.id, e.email, subject, text, html, f"digest:{s}:{e.id}:{today}")
        if s == "evening" and not db.scalar(select(DailyCheckIn.id).where(DailyCheckIn.elderly_id == e.id,
                                                                          DailyCheckIn.day == today)):
            # A missing check-in is UNKNOWN, never "danger": wording says so.
            for f in family:
                msg = f"{e.name} has not checked in today. This may not be an emergency - a quick call would help."
                key = f"missed:{e.id}:{today}:{f.id}"
                created += notify(db, f.id, "CHECK_IN", msg, key)
                if cfg.family_email_updates:
                    t, h = render(f"Hello {f.name},", [("Daily check-in", [msg])], FOOTER)
                    emails += send_once(db, f.id, f.email, f"{e.name} has not checked in today", t, h, key)
    return created, emails


def email_family_not_well(db, elder, today, note=None) -> int:
    """Email approved family when a NOT WELL check-in is saved (once per person per day)."""
    if not get_settings(db, elder.id).family_email_updates:
        return 0
    n = 0
    for f in family_users(db, elder.id):
        lines = [f"{elder.name} reported not feeling well today."] + ([f"Note: {note}"] if note else [])
        t, h = render(f"Hello {f.name},", [("Daily check-in", lines)], FOOTER)
        n += send_once(db, f.id, f.email, f"{elder.name} reported not feeling well", t, h,
                       f"notwell:{elder.id}:{today}:{f.id}")
    return n


# ------------------------------------------------------------------ cron entry point
def run_reminders(db, slot="auto") -> dict:
    from app.alerts import escalate_stale  # local import: alerts imports services too
    now = utcnow()
    created = 0
    for a in db.scalars(select(Appointment).where(Appointment.starts_at > now, Appointment.starts_at <= now + timedelta(hours=24))):
        created += notify(db, a.elderly_id, "REMINDER", f"Reminder: appointment '{a.title}' is coming up.",
                          f"appt:{a.id}:{a.starts_at.date().isoformat()}")
    rows = db.execute(select(Medicine.elderly_id, func.count(MedicineSchedule.id))
                      .join(MedicineSchedule, MedicineSchedule.medicine_id == Medicine.id)
                      .where(Medicine.active.is_(True)).group_by(Medicine.elderly_id)).all()
    for uid, n in rows:
        created += notify(db, uid, "REMINDER", f"You have {n} medicine time(s) scheduled today.", f"meds:{uid}:{now.date()}")
    db.commit()

    emails = 0
    for e in db.scalars(select(User).where(User.role == "ELDERLY", User.is_active.is_(True))).all():
        try:  # one broken account must never stop everyone else's reminders
            c, m = process_elder(db, e, now, slot)
            db.commit()
            created, emails = created + c, emails + m
        except Exception:
            db.rollback()
            log.exception("reminder run failed for user %s", e.id)
    escalated = escalate_stale(db)
    return {"created": created, "emails": emails, "slot": slot, "escalated": escalated}
