"""quarterly checkups, email reminders, emergency alerts"""
import sqlalchemy as sa
from alembic import op
import app.models  # noqa: F401
from app.database.db import Base

revision = "0002"
down_revision = "0001"
NEW = ["health_checkups", "reminder_settings", "emergency_alerts", "email_log"]


def upgrade():
    bind = op.get_bind()
    # 0001 uses create_all, so a brand-new database may already have these: both steps are guarded.
    Base.metadata.create_all(bind, tables=[Base.metadata.tables[t] for t in NEW], checkfirst=True)
    cols = {c["name"] for c in sa.inspect(bind).get_columns("emergency_contacts")}
    if "email" not in cols:
        op.add_column("emergency_contacts", sa.Column("email", sa.String(255), nullable=True))


def downgrade():
    bind = op.get_bind()
    Base.metadata.drop_all(bind, tables=[Base.metadata.tables[t] for t in reversed(NEW)], checkfirst=True)
    with op.batch_alter_table("emergency_contacts") as b:
        b.drop_column("email")
