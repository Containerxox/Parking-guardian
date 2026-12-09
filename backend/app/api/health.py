"""Liveness and readiness checks."""
import logging

from flask import Blueprint, jsonify
from sqlalchemy import text

from .. import adapters
from ..extensions import db

log = logging.getLogger(__name__)
bp = Blueprint("health", __name__)


@bp.get("/healthz")
def healthz():
    """The process is alive. Does not touch dependencies."""
    return jsonify({"status": "ok"})


@bp.get("/readyz")
def readyz():
    """The process can serve requests: the database answers and the models are not mid-load.

    The API never runs the model (INFERENCE_BACKEND=none, state "ready"), so only the database decides. A Worker
    does not serve this endpoint.

    inference states (adapters/inference.py): ready/cold -> 200; loading -> 503 so a process that is still
    warming up receives no traffic; failed -> 200, because the API must keep serving admins even when the models
    cannot be loaded.
    """
    inference_state = getattr(adapters.inference(), "state", "ready")
    try:
        db.session.execute(text("SELECT 1"))
    except Exception:
        db.session.rollback()
        log.exception("readiness check failed")
        return jsonify({"status": "unavailable", "database": "error", "inference": inference_state}), 503
    if inference_state == "loading":
        return jsonify({"status": "unavailable", "database": "ok", "inference": inference_state}), 503
    return jsonify({"status": "ok", "database": "ok", "inference": inference_state})
