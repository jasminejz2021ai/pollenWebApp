"""
Campus AeroAllergen Mapping (CAM) - Visitor Feedback Store

Stores comments left on the Feedback page. Uses the database at DATABASE_URL
(e.g. a Render PostgreSQL instance) when set; otherwise a local SQLite file,
which on hosts with an ephemeral disk is wiped on every redeploy or restart.
"""

import os
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Integer, String, Text, create_engine, select
from sqlalchemy.orm import Session, declarative_base

MAX_NAME = 60
MAX_MESSAGE = 2000
TOPICS = ("general", "map", "simulations", "bug", "idea")
RATE_LIMIT = 5                 # posts per client ...
RATE_WINDOW_S = 600            # ... per 10 minutes

Base = declarative_base()


class Feedback(Base):
    __tablename__ = "feedback"

    id = Column(Integer, primary_key=True)
    name = Column(String(MAX_NAME), nullable=False)
    topic = Column(String(20), nullable=False, default="general")
    message = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False,
                        default=lambda: datetime.now(timezone.utc))

    def to_dict(self):
        created = self.created_at
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        return {
            "id": self.id,
            "name": self.name,
            "topic": self.topic,
            "message": self.message,
            "created_at": created.isoformat(),
        }


def _database_url():
    url = os.environ.get("DATABASE_URL", "").strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url:
        return url
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "data", "feedback.db")
    return f"sqlite:///{path}"


_engine = None
_engine_lock = threading.Lock()
_recent_posts = defaultdict(deque)
_rate_lock = threading.Lock()


def _get_engine():
    global _engine
    with _engine_lock:
        if _engine is None:
            _engine = create_engine(_database_url(), pool_pre_ping=True)
            Base.metadata.create_all(_engine)
        return _engine


def storage_kind():
    return "postgresql" if _database_url().startswith("postgresql") else "sqlite"


def list_feedback(limit=200):
    with Session(_get_engine()) as s:
        rows = s.scalars(select(Feedback).order_by(Feedback.created_at.desc()).limit(limit))
        return [r.to_dict() for r in rows]


def rate_limited(client_id):
    now = time.time()
    with _rate_lock:
        q = _recent_posts[client_id]
        while q and now - q[0] > RATE_WINDOW_S:
            q.popleft()
        if len(q) >= RATE_LIMIT:
            return True
        q.append(now)
        return False


def validate(payload):
    """Return (clean_fields, error_message)."""
    if not isinstance(payload, dict):
        return None, "Expected a JSON object."
    if str(payload.get("website", "")).strip():
        return None, "Rejected."
    message = str(payload.get("message", "")).strip()
    if not message:
        return None, "Please write a comment before submitting."
    if len(message) > MAX_MESSAGE:
        return None, f"Comments are limited to {MAX_MESSAGE} characters."
    name = " ".join(str(payload.get("name", "")).split())[:MAX_NAME] or "Anonymous"
    topic = str(payload.get("topic", "general")).strip().lower()
    if topic not in TOPICS:
        topic = "general"
    return {"name": name, "topic": topic, "message": message}, None


def add_feedback(fields):
    with Session(_get_engine()) as s:
        row = Feedback(**fields)
        s.add(row)
        s.commit()
        s.refresh(row)
        return row.to_dict()
