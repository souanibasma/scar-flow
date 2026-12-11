from datetime import datetime, timezone

from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from . import models as m
from .config import settings

engine = create_engine(settings().database_url, pool_pre_ping=True, pool_size=10, max_overflow=20)
SessionLocal = sessionmaker(engine, expire_on_commit=False)
utcnow = lambda: datetime.now(timezone.utc)  # noqa: E731


@event.listens_for(Session, "before_flush")
def _track(session, *_):
    """Remember what a transaction touched, so the API returns only the changed records."""
    touched = session.info.setdefault("touched", set())
    for o in [*session.new, *session.dirty, *session.deleted]:
        touched.add(o)


def bump(s: Session) -> int:
    """Called AFTER commit: a reader that sees the new version is sure to see the new data."""
    v = s.execute(text("select nextval('state_version')")).scalar_one()
    s.commit()
    return v


def current_version(s: Session) -> int:
    return s.execute(text("select last_value from state_version")).scalar_one()


def transaction(work, attempts: int = 4):
    """Run work(session) atomically, retrying PostgreSQL deadlocks / serialization failures."""
    for i in range(attempts):
        with SessionLocal() as s:
            try:
                out = work(s)
                s.commit()
                bump(s)
                return out
            except OperationalError as e:
                s.rollback()
                if getattr(e.orig, "sqlstate", "") not in ("40P01", "40001") or i == attempts - 1:
                    raise


def get_settings(s: Session) -> m.AppSettings:
    row = s.get(m.AppSettings, 1)
    if row is None:
        s.execute(text("insert into app_settings (id, data_mode, opening_cash, shipping_charged, transit_alert_days, company_name, phone, address) values (1,'empty',0,8000,6,'SCAR','','Tunisia') on conflict do nothing"))
        row = s.get(m.AppSettings, 1)
    return row
