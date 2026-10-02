from sqlalchemy import exists, func, or_, select

from app.core.errors import fail
from app.modules.patients.models import Encounter, EncounterGrant, Patient


def access_filter(user):
    if user.role == "admin":
        return True
    return (Encounter.department == user.department) & exists(select(EncounterGrant.id).where(
        EncounterGrant.encounter_id == Encounter.id, EncounterGrant.user_id == user.id))


def require_encounter(db, user, encounter_id):
    encounter = db.scalar(select(Encounter).where(Encounter.id == encounter_id, access_filter(user)))
    if encounter is None:
        fail(404, "住院记录不存在或无访问权限")
    return encounter


def encounter_view(db, encounter):
    patient = db.get(Patient, encounter.patient_id)
    return {"id": encounter.id, "patient_id": patient.id, "name": patient.name,
            "hospital_no": patient.hospital_no, "sex": patient.sex, "birth_date": patient.birth_date,
            "department": encounter.department, "ward": encounter.ward, "bed": encounter.bed,
            "admitted_at": encounter.admitted_at, "discharged_at": encounter.discharged_at,
            "synced_at": encounter.synced_at}


def list_encounters(db, user, query, limit, offset):
    stmt = select(Encounter, Patient).join(Patient).where(access_filter(user), Encounter.discharged_at.is_(None))
    if query:
        # Escape wildcard input and keep access constraints in the same query.
        pattern = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        stmt = stmt.where(or_(Patient.name.ilike(pattern, escape="\\"),
                              Patient.hospital_no.ilike(pattern, escape="\\"),
                              Encounter.bed.ilike(pattern, escape="\\")))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.execute(stmt.order_by(Encounter.ward, Encounter.bed, Encounter.id).limit(limit).offset(offset))
    # No N+1 lookup: joined patients are already in the session identity map.
    return {"total": total, "items": [encounter_view(db, encounter) for encounter, patient in rows]}


def upsert_hospital_encounter(db, record, user_ids):
    import time
    patient = db.scalar(select(Patient).where(Patient.external_id == record.patient_external_id))
    if patient is None:
        patient = Patient(external_id=record.patient_external_id)
        db.add(patient)
    patient.name, patient.hospital_no = record.name, record.hospital_no
    patient.sex, patient.birth_date = record.sex, record.birth_date
    db.flush()
    encounter = db.scalar(select(Encounter).where(Encounter.external_id == record.encounter_external_id))
    if encounter is None:
        encounter = Encounter(external_id=record.encounter_external_id, patient_id=patient.id)
        db.add(encounter)
    elif encounter.patient_id != patient.id:
        raise ValueError("医院住院标识已绑定其他患者，拒绝自动重绑定")
    encounter.department, encounter.ward, encounter.bed = record.department, record.ward, record.bed
    encounter.admitted_at, encounter.discharged_at = record.admitted_at, record.discharged_at
    encounter.synced_at = time.time()
    db.flush()
    existing = list(db.scalars(select(EncounterGrant).where(EncounterGrant.encounter_id == encounter.id)))
    for grant in existing:
        if grant.user_id not in user_ids:
            db.delete(grant)
    present = {g.user_id for g in existing}
    for user_id in user_ids:
        if user_id not in present:
            db.add(EncounterGrant(encounter_id=encounter.id, user_id=user_id))
    return encounter
