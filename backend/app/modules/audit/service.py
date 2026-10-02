from app.modules.audit.models import AuditEvent


def audit(db, actor_id, action, target_type, target_id, **details):
    db.add(AuditEvent(actor_id=actor_id, action=action, target_type=target_type,
                      target_id=target_id, details=details))
