from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .config import Settings, get_settings
from .db import Base, SessionLocal, engine
from .models import ClinicalEvent, Draft, Encounter, QualityIssue, TaskRecord, Transcript
from .schemas import (
    CandidateOut, CandidateRequest, ConfirmDraft, DraftEdit, DraftOut, EncounterCreate,
    EncounterOut, EventOut, EventReview, ManualEventCreate, QualityOut, TaskOut,
    TranscriptCreate, TranscriptOut, TranscriptUpdate,
)
from .services import WorkflowError, audit, check_event, check_quote, execute_task


def create_app(settings: Settings | None = None, session_factory=None, database_engine=None) -> FastAPI:
    settings = settings or get_settings()
    factory = session_factory or SessionLocal
    selected_engine = database_engine or engine

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        Base.metadata.create_all(bind=selected_engine)  # Prototype bootstrapping; replace with migrations before production.
        yield

    app = FastAPI(title="AI 门诊病历辅助书写", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[item.strip() for item in settings.app_cors_origins.split(",") if item.strip()],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def db_session():
        with factory() as db:
            yield db

    def actor_id():
        if settings.app_demo_auth:
            return settings.app_demo_doctor_id
        raise HTTPException(503, "正式身份认证尚未接入；当前仅支持无真实患者数据的演示模式")

    def owned_encounter(encounter_id: str, db: Session, actor: str) -> Encounter:
        encounter = db.get(Encounter, encounter_id)
        if encounter is None or encounter.doctor_id != actor:
            raise HTTPException(404, "就诊记录不存在")
        return encounter

    def queue_task(db: Session, encounter: Encounter, kind: str, input_ref: str | None = None) -> TaskRecord:
        task = TaskRecord(encounter_id=encounter.id, kind=kind, input_version=encounter.version, input_ref=input_ref)
        db.add(task)
        db.commit()
        db.refresh(task)
        if settings.app_task_mode == "inline":
            execute_task(db, task, settings)
        elif settings.app_task_mode == "celery":
            from .worker import run_task
            run_task.delay(task.id)
        else:
            raise HTTPException(500, "APP_TASK_MODE 配置错误")
        db.refresh(task)
        return task

    @app.get("/health")
    def health():
        return {"status": "ok", "demo_auth": settings.app_demo_auth,
                "chat_configured": bool(settings.ai_chat_api_key and settings.ai_chat_model),
                "asr_configured": bool(settings.ai_asr_url and settings.ai_asr_api_key and settings.ai_asr_model)}

    @app.post("/api/encounters", response_model=EncounterOut)
    def create_encounter(body: EncounterCreate, db: Session = Depends(db_session), actor: str = Depends(actor_id)):
        encounter = Encounter(patient_ref=body.patient_ref, department=body.department, doctor_id=actor)
        db.add(encounter)
        db.flush()
        audit(db, encounter.id, actor, "encounter.created", encounter.id)
        db.commit()
        return encounter

    @app.get("/api/encounters/{encounter_id}", response_model=EncounterOut)
    def get_encounter(encounter_id: str, db: Session = Depends(db_session), actor: str = Depends(actor_id)):
        return owned_encounter(encounter_id, db, actor)

    @app.post("/api/encounters/{encounter_id}/transcripts", response_model=TranscriptOut)
    def add_transcript(encounter_id: str, body: TranscriptCreate, db: Session = Depends(db_session), actor: str = Depends(actor_id)):
        encounter = owned_encounter(encounter_id, db, actor)
        transcript = Transcript(encounter_id=encounter.id, raw_text=body.text, corrected_text=body.text, source="typed")
        db.add(transcript)
        encounter.version += 1
        db.flush()
        audit(db, encounter.id, actor, "transcript.created", transcript.id)
        db.commit()
        return transcript

    @app.get("/api/encounters/{encounter_id}/transcripts", response_model=list[TranscriptOut])
    def list_transcripts(encounter_id: str, db: Session = Depends(db_session), actor: str = Depends(actor_id)):
        owned_encounter(encounter_id, db, actor)
        return list(db.scalars(select(Transcript).where(Transcript.encounter_id == encounter_id).order_by(Transcript.created_at)))

    @app.patch("/api/encounters/{encounter_id}/transcripts/{transcript_id}", response_model=TranscriptOut)
    def edit_transcript(encounter_id: str, transcript_id: str, body: TranscriptUpdate, db: Session = Depends(db_session), actor: str = Depends(actor_id)):
        encounter = owned_encounter(encounter_id, db, actor)
        transcript = db.get(Transcript, transcript_id)
        if transcript is None or transcript.encounter_id != encounter_id:
            raise HTTPException(404, "转写记录不存在")
        transcript.corrected_text = body.text
        db.execute(update(ClinicalEvent).where(ClinicalEvent.transcript_id == transcript.id).values(review_status="pending"))
        encounter.version += 1
        audit(db, encounter.id, actor, "transcript.edited", transcript.id)
        db.commit()
        return transcript

    @app.post("/api/encounters/{encounter_id}/audio", response_model=TaskOut)
    async def upload_audio(encounter_id: str, file: UploadFile = File(...), db: Session = Depends(db_session), actor: str = Depends(actor_id)):
        encounter = owned_encounter(encounter_id, db, actor)
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in {".webm", ".wav", ".mp3", ".m4a", ".ogg"}:
            raise HTTPException(400, "请上传 webm、wav、mp3、m4a 或 ogg 音频")
        if not (settings.ai_asr_url and settings.ai_asr_api_key and settings.ai_asr_model):
            raise HTTPException(503, "语音识别 API 尚未配置")
        content = await file.read(20 * 1024 * 1024 + 1)
        await file.close()
        if len(content) > 20 * 1024 * 1024 or not content:
            raise HTTPException(400, "音频须为 1 字节到 20 MB")
        task = TaskRecord(encounter_id=encounter.id, kind="asr", input_version=encounter.version)
        db.add(task)
        db.flush()
        destination = Path(settings.app_storage_dir) / encounter.id / f"{task.id}{suffix}"
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        task.input_ref = str(destination)
        audit(db, encounter.id, actor, "audio.uploaded", task.id)
        db.commit()
        if settings.app_task_mode == "inline":
            execute_task(db, task, settings)
        else:
            from .worker import run_task
            run_task.delay(task.id)
        db.refresh(task)
        return task

    @app.post("/api/encounters/{encounter_id}/extract", response_model=TaskOut)
    def extract(encounter_id: str, db: Session = Depends(db_session), actor: str = Depends(actor_id)):
        encounter = owned_encounter(encounter_id, db, actor)
        transcript = db.scalar(select(Transcript).where(Transcript.encounter_id == encounter_id).order_by(Transcript.created_at.desc(), Transcript.id.desc()))
        if transcript is None:
            raise HTTPException(400, "请先录入或上传口述")
        if not (settings.ai_chat_api_key and settings.ai_chat_model):
            raise HTTPException(503, "文本模型 API 尚未配置，可先手工录入事件体验流程")
        return queue_task(db, encounter, "extract", transcript.id)

    @app.get("/api/encounters/{encounter_id}/events", response_model=list[EventOut])
    def list_events(encounter_id: str, db: Session = Depends(db_session), actor: str = Depends(actor_id)):
        owned_encounter(encounter_id, db, actor)
        return list(db.scalars(select(ClinicalEvent).where(ClinicalEvent.encounter_id == encounter_id).order_by(ClinicalEvent.created_at, ClinicalEvent.id)))

    @app.post("/api/encounters/{encounter_id}/events/manual", response_model=EventOut)
    def add_manual_event(encounter_id: str, body: ManualEventCreate, db: Session = Depends(db_session), actor: str = Depends(actor_id)):
        encounter = owned_encounter(encounter_id, db, actor)
        transcript = db.get(Transcript, body.transcript_id)
        if transcript is None or transcript.encounter_id != encounter_id:
            raise HTTPException(404, "转写记录不存在")
        try:
            check_event(body, transcript.corrected_text)
        except WorkflowError as exc:
            raise HTTPException(400, str(exc)) from exc
        event = ClinicalEvent(encounter_id=encounter.id, transcript_id=transcript.id, type=body.type,
                              text=body.text, status=body.status, polarity=body.polarity,
                              certainty=body.certainty, source_quote=body.source_quote)
        db.add(event)
        encounter.version += 1
        db.flush()
        audit(db, encounter.id, actor, "event.created_manually", event.id)
        db.commit()
        return event

    @app.patch("/api/encounters/{encounter_id}/events/{event_id}", response_model=EventOut)
    def review_event(encounter_id: str, event_id: str, body: EventReview, db: Session = Depends(db_session), actor: str = Depends(actor_id)):
        encounter = owned_encounter(encounter_id, db, actor)
        event = db.get(ClinicalEvent, event_id)
        if event is None or event.encounter_id != encounter_id:
            raise HTTPException(404, "临床事件不存在")
        if body.review_status == "confirmed":
            transcript = db.get(Transcript, event.transcript_id)
            try:
                check_quote(event.source_quote, transcript.corrected_text if transcript else "")
            except WorkflowError as exc:
                raise HTTPException(409, "转写内容已变化，该事件的原文证据需要重新核对") from exc
        event.review_status = body.review_status
        encounter.version += 1
        audit(db, encounter.id, actor, f"event.{body.review_status}", event.id)
        db.commit()
        return event

    @app.post("/api/encounters/{encounter_id}/drafts", response_model=TaskOut)
    def generate_draft(encounter_id: str, db: Session = Depends(db_session), actor: str = Depends(actor_id)):
        encounter = owned_encounter(encounter_id, db, actor)
        if not settings.app_demo_auth and not (settings.ai_chat_api_key and settings.ai_chat_model):
            raise HTTPException(503, "文本模型 API 尚未配置")
        return queue_task(db, encounter, "draft")

    @app.get("/api/encounters/{encounter_id}/drafts", response_model=list[DraftOut])
    def list_drafts(encounter_id: str, db: Session = Depends(db_session), actor: str = Depends(actor_id)):
        owned_encounter(encounter_id, db, actor)
        return list(db.scalars(select(Draft).where(Draft.encounter_id == encounter_id).order_by(Draft.version.desc())))

    @app.patch("/api/encounters/{encounter_id}/drafts/{draft_id}", response_model=DraftOut)
    def edit_draft(encounter_id: str, draft_id: str, body: DraftEdit, db: Session = Depends(db_session), actor: str = Depends(actor_id)):
        encounter = owned_encounter(encounter_id, db, actor)
        draft = db.get(Draft, draft_id)
        latest = db.scalar(select(func.max(Draft.version)).where(Draft.encounter_id == encounter_id))
        if draft is None or draft.encounter_id != encounter_id:
            raise HTTPException(404, "病历草稿不存在")
        if draft.version != body.expected_version or draft.version != latest or draft.confirmed:
            raise HTTPException(409, "草稿版本已变化，请刷新后重试")
        edited = Draft(encounter_id=encounter_id, version=draft.version + 1,
                       state_version=encounter.version, content=body.content,
                       evidence_map=[], model_id="doctor-edited")
        db.add(edited)
        db.flush()
        db.add(QualityIssue(draft_id=edited.id, code="edited_evidence_review", severity="warning",
                            message="医生已修改草稿，请核对新文字与转写及已确认事件一致。"))
        audit(db, encounter.id, actor, "draft.edited", edited.id)
        db.commit()
        return edited

    @app.get("/api/encounters/{encounter_id}/drafts/{draft_id}/quality", response_model=list[QualityOut])
    def get_quality(encounter_id: str, draft_id: str, db: Session = Depends(db_session), actor: str = Depends(actor_id)):
        owned_encounter(encounter_id, db, actor)
        draft = db.get(Draft, draft_id)
        if draft is None or draft.encounter_id != encounter_id:
            raise HTTPException(404, "病历草稿不存在")
        return list(db.scalars(select(QualityIssue).where(QualityIssue.draft_id == draft.id)))

    @app.post("/api/encounters/{encounter_id}/drafts/{draft_id}/confirm", response_model=DraftOut)
    def confirm_draft(encounter_id: str, draft_id: str, body: ConfirmDraft, db: Session = Depends(db_session), actor: str = Depends(actor_id)):
        encounter = owned_encounter(encounter_id, db, actor)
        draft = db.get(Draft, draft_id)
        latest = db.scalar(select(func.max(Draft.version)).where(Draft.encounter_id == encounter_id))
        if draft is None or draft.encounter_id != encounter_id:
            raise HTTPException(404, "病历草稿不存在")
        if draft.version != body.expected_version or draft.version != latest or draft.state_version != encounter.version:
            raise HTTPException(409, "病历或临床事件已变化，请重新核对")
        draft.confirmed = True
        audit(db, encounter.id, actor, "draft.confirmed", draft.id)
        db.commit()
        return draft

    @app.get("/api/tasks/{task_id}", response_model=TaskOut)
    def get_task(task_id: str, db: Session = Depends(db_session), actor: str = Depends(actor_id)):
        task = db.get(TaskRecord, task_id)
        if task is None:
            raise HTTPException(404, "任务不存在")
        owned_encounter(task.encounter_id, db, actor)
        return task

    @app.post("/api/completions/candidates", response_model=list[CandidateOut])
    def candidates(body: CandidateRequest, actor: str = Depends(actor_id)):
        # The frontend uses the same reviewed seed dictionary locally for instant display.
        terms = [
            CandidateOut(display_text="神志清楚", insert_text="清楚", concept_key="consciousness", concept_value="clear"),
            CandidateOut(display_text="神志不清", insert_text="不清", concept_key="consciousness", concept_value="unclear"),
        ]
        if body.section not in {"", "查体"}:
            return []
        return [term for term in terms if term.display_text.startswith(body.prefix)]

    return app


app = create_app()
