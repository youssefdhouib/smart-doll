"""Entry point and composition root: the ONLY place that chooses the concrete engines.

Run:  uvicorn doll_server.main:create_app --factory --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .api.http import build_router
from .api.parent import build_parent_router
from .api.ws import build_ws_router
from .config import Settings
from .core.conversation import Conversation
from .debug_trace import DebugTrace
from .doll_status import DollStatus
from .parent.pairing import Pairing
from .parent.service import ParentService
from .storage.db import Database

log = logging.getLogger("doll_server")


def open_database(settings: Settings) -> Database:
    """The results database, with the starter question bank added if it is not there yet."""
    db = Database(settings.db_path)
    added, updated = db.seed_from_file(settings.questions_seed)
    log.info("question bank ready (%d new questions, %d updated)", added, updated)
    return db


def build_conversation(settings: Settings, db: Database) -> Conversation:
    from .core.responders import ChatResponder
    from .engines.ollama_llm import OllamaLLM
    from .engines.piper_tts import PiperTTS
    from .engines.whisper_stt import WhisperSTT
    from .storage.recordings import AlertRecordings
    from .tutor.concern import WorryCheck
    from .tutor.safety import make_filter

    stt = WhisperSTT(
        settings.stt_model,
        download_root=settings.models_dir / "whisper",
        device=settings.stt_device,
        compute_type=settings.stt_compute_type,
    )
    llm = OllamaLLM(
        settings.llm_model,
        host=settings.ollama_host,
        max_tokens=settings.llm_max_tokens,
        temperature=settings.llm_temperature,
        num_gpu=settings.llm_num_gpu,
    )
    from .engines.piper_tts import Pronounce
    from .tutor.profile import read_profile
    from .tutor.session import spoken_name

    child = db.child_id(settings.tutor_child)

    def name_sounds() -> dict[str, str]:
        """How the doll says the child's name: the profile set in the app, else TUTOR_CHILD_SAY (read each time)."""
        p = read_profile(db, child, spoken_name(settings.tutor_child), settings.tutor_child_say)
        return {p["name"]: p["say"]} if p["name"] and p["say"] else {}

    tts = Pronounce(PiperTTS(settings.models_dir / "piper" / f"{settings.tts_voice}.onnx"), name_sounds)
    safety = make_filter()  # every sentence is checked before it is spoken, in both modes
    # The worry check: fixed phrases, then the same model asked for one word (no randomness, at most 4 tokens).
    judge = (
        OllamaLLM(settings.llm_model, host=settings.ollama_host, max_tokens=4, temperature=0.0, num_gpu=settings.llm_num_gpu)
        if settings.worry_check
        else None
    )
    worry = WorryCheck(judge)
    recordings = AlertRecordings(settings.alert_audio_dir) if settings.alert_audio else None  # the child's voice, alerts only

    if settings.tutor_mode == "chat":
        guard = lambda text: g.reply if (g := worry(text)) else None
        return Conversation(stt, llm, tts, responder=ChatResponder(llm, guard=guard), sentence_filter=safety, min_speech_rms=settings.stt_min_speech_rms, recordings=recordings)

    from .tutor.questions import QuestionBank
    from .tutor.session import TutorResponder

    tutor = TutorResponder(
        db,
        QuestionBank(db),
        llm if settings.tutor_llm_feedback else None,
        subjects=settings.tutor_subjects,
        child_name=settings.tutor_child,
        guard=worry,
    )
    from .parent.sandbox import TryTheDoll
    from .tutor.companion import CompanionResponder

    def try_responder(copy: Database):
        """The same lesson and talk as the doll, on an in-memory copy (Try the doll in the parent app)."""
        pretend = TutorResponder(copy, QuestionBank(copy), llm if settings.tutor_llm_feedback else None,
                                 subjects=settings.tutor_subjects, child_name=settings.tutor_child, guard=worry)  # fmt: skip
        if settings.tutor_mode == "talk_first":
            return CompanionResponder(pretend, llm, offer_after=settings.talk_offer_after)
        return pretend

    if settings.tutor_mode == "talk_first":
        responder = CompanionResponder(tutor, llm, offer_after=settings.talk_offer_after)
    else:
        responder = tutor
    conversation = Conversation(stt, llm, tts, responder=responder, sentence_filter=safety, min_speech_rms=settings.stt_min_speech_rms, recordings=recordings)
    conversation.sandbox = TryTheDoll(db, settings.tutor_child, try_responder, safety)  # read by create_app
    conversation.voice = lambda text: (tts.synthesize(text), tts.sample_rate)  # the doll's voice for "hear it"
    return conversation


def create_app(
    settings: Settings | None = None, conversation: Conversation | None = None, db: Database | None = None
) -> FastAPI:
    """Build the app. Tests pass a fake conversation (and maybe a database); production builds everything.

    The parent API is available whenever there is a database.
    """
    settings = settings or Settings()
    if settings.doll_token == "change-me":
        log.warning("DOLL_TOKEN is the default value: set a secret in .env")
    if settings.parent_token == "change-me-parent":
        log.warning("PARENT_TOKEN is the default value: set a secret in .env")
    if conversation is None:
        db = db or open_database(settings)
        conversation = build_conversation(settings, db)
        if settings.warm_up:
            conversation.warm_up()
            log.info("models warmed up")
    app = FastAPI(title="Smart Doll server")
    doll = app.state.doll_status = DollStatus()  # shared: the doll's connection writes it, the parent API reads it
    # Volatile RAM trace for the app's Debug screen. Off unless DEBUG_TRACE=true: it keeps what the speaker said.
    trace = DebugTrace(end_of_speech_ms=settings.vad_end_silence_ms) if settings.debug_trace else None
    app.state.debug_trace = trace
    if trace is not None:
        print("\n  DEBUG_TRACE is ON: transcripts and audio of the last turns are kept in memory and readable with the parent token.\n  Use it with your own voice only, never with a child.\n", flush=True)
    app.include_router(build_router(conversation, settings))
    app.include_router(build_ws_router(conversation, settings, doll, trace))
    if db is not None:
        pairing = app.state.pairing = Pairing(db)
        # A plain print: INFO log lines are not shown under uvicorn, and the parent must see this code.
        print(f"\n  Parent app pairing code: {pairing.new_code()}  (valid 10 minutes, works once)\n  Open http://<this-pc-address>:8000/app/ on the phone\n", flush=True)
        # The alert recordings belong to the conversation that saves them (tests with a fake conversation have none).
        service = ParentService(
            db,
            settings.tutor_child,
            doll,
            recordings=getattr(conversation, "recordings", None),
            default_say=settings.tutor_child_say,
            voice=getattr(conversation, "voice", None),
            sandbox=getattr(conversation, "sandbox", None),
        )
        app.include_router(build_parent_router(service, settings, pairing, trace))
        app.mount("/app", StaticFiles(directory=Path(__file__).with_name("web"), html=True), name="parent-app")  # the parent web app
    return app
