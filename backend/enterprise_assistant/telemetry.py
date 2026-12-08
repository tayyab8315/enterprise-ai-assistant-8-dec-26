"""Content-free operational records. Never serialize request or model payloads."""
from datetime import datetime, timedelta
from uuid import UUID, uuid4
import re
from sqlalchemy import DateTime, Integer, String, JSON, Uuid, select
from sqlalchemy.orm import Mapped, mapped_column
from .identity import Base, utcnow


class OperationEvent(Base):
    __tablename__ = "operation_events"
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid, index=True)
    user_id: Mapped[UUID] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    action: Mapped[str] = mapped_column(String(80))
    details: Mapped[dict] = mapped_column(JSON)


def safe_identifier(value):
    return value if isinstance(value,str) and re.fullmatch(r"[A-Za-z0-9_.:/-]{1,200}",value) else None


def usage(attempts):
    return [{"provider": safe_identifier(a.provider), "model": safe_identifier(a.requested_model), "actual_model": safe_identifier(a.actual_model),
             "status": safe_identifier(a.status), "elapsed_ms": a.elapsed_ms,
             "input_tokens": a.input_tokens, "output_tokens": a.output_tokens,
             "total_tokens": a.total_tokens, "reported_cost": a.reported_cost} for a in attempts]


def chat_event(db, tenant, outcome, attempts, elapsed_ms):
    db.add(OperationEvent(tenant_id=tenant.tenant_id,user_id=tenant.user_id,action="chat.turn",
        details={"route": safe_identifier(outcome.route), "status": outcome.result.status.value,
                 "elapsed_ms": elapsed_ms, "attempts": usage(attempts),
                 "prompt_version": safe_identifier(outcome.prompt_version)}))


def admin_event(db, ctx, action):
    db.add(OperationEvent(tenant_id=ctx.tenant_id,user_id=ctx.user_id,action=action,details={}))


def recent_events(db, ctx):
    return list(db.scalars(select(OperationEvent).where(OperationEvent.tenant_id==ctx.tenant_id,
        OperationEvent.created_at >= utcnow()-timedelta(days=7)).order_by(OperationEvent.created_at.desc()).limit(501)))


def summarize(events):
    rows=events[:500]
    turns=[r.details for r in rows if r.action=="chat.turn"]
    attempts=[a for t in turns for a in t["attempts"]]
    times=sorted(t["elapsed_ms"] for t in turns)
    return {"window_days":7,"truncated":len(events)>500,"turns":len(turns),
        "llm_calls":len(attempts),"known_tokens":sum(a["total_tokens"] or 0 for a in attempts),
        "unknown_token_calls":sum(a["total_tokens"] is None for a in attempts),
        "reported_cost":sum(a["reported_cost"] or 0 for a in attempts),
        "unknown_cost_calls":sum(a["reported_cost"] is None for a in attempts),
        "median_ms":times[len(times)//2] if times else None,
        "status_counts":{s:sum(t["status"]==s for t in turns) for s in sorted({t["status"] for t in turns})},
        "recent_admin_actions":[{"action":r.action,"actor":str(r.user_id),"at":r.created_at} for r in rows if r.action.startswith("admin.")][:100]}
