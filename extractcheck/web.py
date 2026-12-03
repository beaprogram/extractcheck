"""Local review application with idempotent imports and optimistic review."""
from contextlib import contextmanager
from datetime import datetime, UTC
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import pypdfium2 as pdfium
from starlette.concurrency import run_in_threadpool

from .engine import extract, ocr, validate, value_of
from .fixtures import FIELDS, PDFIUM_LOCK, make_invoice

LIMIT = 8 * 1024 * 1024
app = FastAPI(title="ExtractCheck")


@contextmanager
def connection():
    db = sqlite3.connect(os.getenv("EXTRACTCHECK_DB", "reviews.sqlite3"))
    db.row_factory = sqlite3.Row
    try:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS reviews (
              id TEXT PRIMARY KEY, pdf BLOB NOT NULL, draft TEXT NOT NULL,
              version INTEGER NOT NULL, state TEXT NOT NULL, corrected TEXT, reason TEXT
            );
            CREATE TABLE IF NOT EXISTS audit (
              review_id TEXT NOT NULL, version INTEGER NOT NULL, changed_at TEXT NOT NULL,
              decision TEXT NOT NULL, reason TEXT NOT NULL, changes TEXT NOT NULL,
              PRIMARY KEY (review_id, version)
            );
        """)
        yield db
        db.commit()
    finally:
        db.close()


def get_review(db, key):
    row = db.execute("SELECT id,draft,version,state,corrected,reason FROM reviews WHERE id=?", (key,)).fetchone()
    if row is None:
        raise HTTPException(404, "Review does not exist")
    data = dict(row)
    data["draft"] = json.loads(data["draft"])
    data["corrected"] = json.loads(data["corrected"]) if data["corrected"] else None
    data["audit"] = [dict(event) for event in db.execute(
        "SELECT version,changed_at,decision,reason,changes FROM audit WHERE review_id=? ORDER BY version", (key,))]
    for event in data["audit"]:
        event["changes"] = json.loads(event["changes"])
    return data


def create(content):
    key = hashlib.sha256(content).hexdigest()
    with connection() as db:
        if db.execute("SELECT 1 FROM reviews WHERE id=?", (key,)).fetchone():
            return get_review(db, key)
    try:
        draft = extract(list(ocr(content)))
    except (ValueError, pdfium.PdfiumError) as error:
        raise HTTPException(422, str(error)) from error
    with connection() as db:
        db.execute("INSERT OR IGNORE INTO reviews(id,pdf,draft,version,state) VALUES(?,?,?,1,'pending')",
                   (key, content, json.dumps(draft)))
        return get_review(db, key)


@app.get("/api/reviews")
def list_reviews():
    with connection() as db:
        return [dict(row) for row in db.execute("SELECT id,version,state FROM reviews ORDER BY rowid DESC LIMIT 100")]


@app.post("/api/reviews")
async def upload(request: Request):
    data = bytearray()
    async for block in request.stream():
        data.extend(block)
        if len(data) > LIMIT:
            raise HTTPException(413, "PDF exceeds the 8 MiB limit")
    return await run_in_threadpool(create, bytes(data))


@app.post("/api/example")
def sample():
    return create(make_invoice(7710, 3, scanned=True, fault="both", ambiguous=True).pdf)


@app.get("/api/reviews/{key}")
def review(key: str):
    with connection() as db:
        return get_review(db, key)


@app.get("/api/reviews/{key}/page/{number}")
def preview(key: str, number: int):
    with connection() as db:
        row = db.execute("SELECT pdf FROM reviews WHERE id=?", (key,)).fetchone()
    if row is None:
        raise HTTPException(404, "Review does not exist")
    with PDFIUM_LOCK, pdfium.PdfDocument(row["pdf"]) as document:
        if number < 1 or number > len(document):
            raise HTTPException(404, "Page does not exist")
        page = document[number - 1]
        output = io.BytesIO()
        page.render(scale=min(1.7, 1400 / max(page.get_size()))).to_pil().save(output, "PNG")
    return Response(output.getvalue(), media_type="image/png")


class Decision(BaseModel):
    version: int = Field(ge=1)
    decision: Literal["approved", "rejected"]
    fields: dict[str, str] = Field(max_length=16)
    reason: str = Field(min_length=4, max_length=400)


@app.post("/api/reviews/{key}/decision")
def decide(key: str, choice: Decision):
    reason = choice.reason.strip()
    if len(reason) < 4:
        raise HTTPException(422, "Enter a review reason")
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        data = get_review(db, key)
        if data["state"] != "pending" or data["version"] != choice.version:
            raise HTTPException(409, "Review has already changed")
        revised = {}
        required = data["draft"].get("required_fields", FIELDS)
        if choice.decision == "approved":
            try:
                revised = {field: value_of(field, choice.fields[field]) for field in required}
            except (ValueError, KeyError) as error:
                raise HTTPException(422, f"Supply complete valid fields. {error}") from error
            issues = validate(revised, required)
            if issues:
                raise HTTPException(422, issues)
        differences = {field: {"from": data["draft"]["fields"].get(field, {}).get("value"), "to": value}
                       for field, value in revised.items() if data["draft"]["fields"].get(field, {}).get("value") != value}
        version = data["version"] + 1
        db.execute("UPDATE reviews SET version=?,state=?,corrected=?,reason=? WHERE id=?",
                   (version, choice.decision, json.dumps(revised), reason, key))
        db.execute("INSERT INTO audit VALUES(?,?,?,?,?,?)",
                   (key, version, datetime.now(UTC).isoformat(timespec="seconds"), choice.decision, reason, json.dumps(differences)))
        return get_review(db, key)


@app.get("/api/reviews/{key}/export")
def export(key: str):
    result = review(key)
    if result["state"] != "approved":
        raise HTTPException(409, "Approval is required for export")
    return {"review_id": key, "fields": result["corrected"],
            "evidence": result["draft"]["fields"], "audit": result["audit"]}


app.mount("/", StaticFiles(directory=Path(__file__).with_name("static"), html=True), name="frontend")
