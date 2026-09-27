from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import Settings
from .models import AuditEvent, ClinicalEvent, Draft, Encounter, QualityIssue, TaskRecord, Transcript
from .providers import ApiAsrProvider, ApiClinicalAiProvider, ClinicalAiProvider, ProviderNotConfigured
from .schemas import ExtractedEvent, ExtractionResult, GeneratedNote, NoteSection, NoteSentence


class WorkflowError(RuntimeError):
    pass


def audit(db: Session, encounter_id: str, actor_id: str, action: str, object_id: str) -> None:
    db.add(AuditEvent(encounter_id=encounter_id, actor_id=actor_id, action=action, object_id=object_id))


def check_quote(quote: str, transcript: str) -> None:
    if quote.strip() not in transcript:
        raise WorkflowError("事件来源原文与转写内容不一致")


def check_event(event: ExtractedEvent, transcript: str) -> None:
    check_quote(event.source_quote, transcript)
    if event.type != "test" and event.status is not None:
        raise WorkflowError("只有检查事件可以设置检查状态")
    if event.status == "ordered":
        raise WorkflowError("已下医嘱状态需要医嘱系统回执")


def add_events(db: Session, encounter: Encounter, transcript: Transcript, result: ExtractionResult) -> list[ClinicalEvent]:
    for item in result.events:
        check_event(item, transcript.corrected_text)
    events = [
        ClinicalEvent(
            encounter_id=encounter.id,
            transcript_id=transcript.id,
            type=item.type,
            text=item.text,
            status=item.status,
            polarity=item.polarity,
            certainty=item.certainty,
            source_quote=item.source_quote,
        )
        for item in result.events
    ]
    db.add_all(events)
    db.flush()
    return events


def fallback_demo_note(events: list[ClinicalEvent]) -> GeneratedNote:
    """A transparent demo fallback: copy doctor-confirmed facts verbatim."""
    titles = {
        "chief_complaint": "主诉", "symptom": "现病史", "history": "既往史",
        "allergy": "过敏史", "physical_exam": "查体", "test": "辅助检查与计划",
        "diagnosis": "初步诊断", "medication": "用药", "treatment": "处理",
        "plan": "诊疗计划", "follow_up": "随访",
    }
    grouped: dict[str, list[NoteSentence]] = {}
    for event in events:
        grouped.setdefault(titles.get(event.type, "其他"), []).append(
            NoteSentence(text=event.text, evidence_event_ids=[event.id])
        )
    return GeneratedNote(sections=[NoteSection(title=title, sentences=sentences) for title, sentences in grouped.items()])


def save_note(db: Session, encounter: Encounter, note: GeneratedNote, events: list[ClinicalEvent], model_id: str) -> Draft:
    by_id = {event.id: event for event in events}
    lines: list[str] = []
    evidence_map: list[dict] = []
    for section in note.sections:
        lines.append(f"{section.title}：")
        for sentence in section.sentences:
            if not sentence.evidence_event_ids or any(ref not in by_id for ref in sentence.evidence_event_ids):
                raise WorkflowError("病历句子引用了不存在或未确认的临床事件")
            lines.append(sentence.text)
            evidence_map.append({
                "section": section.title,
                "text": sentence.text,
                "event_ids": sentence.evidence_event_ids,
                "source_quotes": [by_id[ref].source_quote for ref in sentence.evidence_event_ids],
            })
    if not evidence_map:
        raise WorkflowError("病历草稿缺少有来源的内容")
    current_max = db.scalar(select(func.max(Draft.version)).where(Draft.encounter_id == encounter.id)) or 0
    draft = Draft(
        encounter_id=encounter.id,
        version=current_max + 1,
        state_version=encounter.version,
        content="\n".join(lines),
        evidence_map=evidence_map,
        model_id=model_id,
    )
    db.add(draft)
    db.flush()
    if not any(event.type == "chief_complaint" for event in events):
        db.add(QualityIssue(draft_id=draft.id, code="missing_chief_complaint", severity="warning", message="已确认事件中缺少主诉，请医生核对。"))
    if not any(event.type == "physical_exam" for event in events):
        db.add(QualityIssue(draft_id=draft.id, code="missing_exam", severity="info", message="已确认事件中没有查体信息，请医生核对是否需要补充。"))
    return draft


def execute_task(db: Session, task: TaskRecord, settings: Settings, ai: ClinicalAiProvider | None = None) -> None:
    task.status = "running"
    db.commit()
    try:
        encounter = db.get(Encounter, task.encounter_id)
        if encounter is None or encounter.version != task.input_version:
            raise WorkflowError("就诊数据已变化，请重新发起任务")

        if task.kind == "asr":
            if not task.input_ref:
                raise WorkflowError("缺少音频引用")
            path = Path(task.input_ref)
            text, meta = ApiAsrProvider(settings).transcribe(path)
            transcript = Transcript(encounter_id=encounter.id, raw_text=text, corrected_text=text, source="asr", audio_ref=str(path), asr_meta=meta)
            db.add(transcript)
            encounter.version += 1
            db.flush()
            task.result_ref = transcript.id

        elif task.kind == "extract":
            transcript = db.get(Transcript, task.input_ref)
            if transcript is None or transcript.encounter_id != encounter.id:
                raise WorkflowError("转写记录不存在或不属于当前就诊")
            provider = ai or ApiClinicalAiProvider(settings)
            result = provider.extract(transcript.corrected_text)
            events = add_events(db, encounter, transcript, result)
            task.result_ref = events[0].id if events else None

        elif task.kind == "draft":
            events = list(db.scalars(select(ClinicalEvent).where(
                ClinicalEvent.encounter_id == encounter.id,
                ClinicalEvent.review_status == "confirmed",
            ).order_by(ClinicalEvent.created_at)))
            if not events:
                raise WorkflowError("请先确认至少一条临床事件")
            if settings.app_demo_auth and not settings.ai_chat_api_key:
                note = fallback_demo_note(events)
                model_id = "doctor-confirmed-demo"
            else:
                provider = ai or ApiClinicalAiProvider(settings)
                payload = [{"id": e.id, "type": e.type, "text": e.text, "status": e.status, "source_quote": e.source_quote} for e in events]
                note = provider.generate(payload)
                model_id = provider.model_id
            draft = save_note(db, encounter, note, events, model_id)
            task.result_ref = draft.id
        else:
            raise WorkflowError("未知任务类型")

        task.status = "completed"
        db.commit()
    except Exception as exc:
        db.rollback()
        task = db.get(TaskRecord, task.id)
        task.status = "failed"
        # Provider exceptions may contain request bodies. Only workflow messages are safe to show.
        if isinstance(exc, (WorkflowError, ProviderNotConfigured)):
            task.error = str(exc)[:180]
        else:
            task.error = f"任务失败（{type(exc).__name__}），请联系管理员查看受控服务日志"
        db.commit()
