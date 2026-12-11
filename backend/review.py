from typing import Literal

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict

from assistant import propose
from quality import issues_for
from store import connect


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["approve", "reject"]


def register_routes(app, db_path, get_device, apply_update):
    def load_issues(db):
        rows = [dict(row) for row in db.execute("SELECT * FROM devices ORDER BY asset_tag")]
        return issues_for(rows)

    @app.get("/api/quality/issues")
    def list_issues():
        with connect(db_path) as db:
            db.execute("BEGIN")
            suggestions = {
                (row["asset_tag"], row["revision"], row["issue"], row["field"]): dict(row)
                for row in db.execute("SELECT * FROM suggestions")
            }
            messages = {
                "missing": "Read the serial number from the device label.",
                "duplicate": "Check the label on each device before changing either record.",
                "before_purchase": "Check the invoice or warranty paperwork for the correct date.",
            }
            return [
                {
                    "asset_tag": row["asset_tag"], "field": field, "issue": issue,
                    "current_value": row[field], "can_suggest": expected is not None,
                    "note": messages.get(issue),
                    "suggestion": suggestions.get((row["asset_tag"], row["revision"], f"{field}_variant", field)),
                }
                for row, field, issue, expected in load_issues(db)
            ]

    @app.post("/api/quality/{tag}/{field}/suggest")
    def generate(tag: str, field: Literal["country", "status"]):
        issue = f"{field}_variant"
        with connect(db_path) as db:
            row = get_device(db, tag)
            expected = next((value for device, name, _, value in load_issues(db)
                             if device["asset_tag"] == tag and name == field), None)
            previous = db.execute(
                "SELECT * FROM suggestions WHERE asset_tag = ? AND revision = ? AND issue = ?",
                (tag, row["revision"], issue),
            ).fetchone()
        if expected is None:
            raise HTTPException(409, "This field has no known correction.")
        if previous:
            return dict(previous)

        # Keep network requests outside the write transaction.
        with httpx.Client() as client:
            fix, source = propose(client, field, row[field], expected)
        with connect(db_path) as db:
            db.execute("BEGIN IMMEDIATE")
            if get_device(db, tag)["revision"] != row["revision"]:
                raise HTTPException(409, "The device changed. Refresh and try again.")
            db.execute(
                """INSERT INTO suggestions
                   (asset_tag, revision, issue, field, current_value, proposed_value, reason, confidence, source)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(asset_tag, revision, issue) DO NOTHING""",
                (tag, row["revision"], issue, field, row[field], fix.proposed_value,
                 fix.reason, fix.confidence, source),
            )
            return dict(db.execute(
                "SELECT * FROM suggestions WHERE asset_tag = ? AND revision = ? AND issue = ?",
                (tag, row["revision"], issue),
            ).fetchone())

    @app.post("/api/quality/suggestions/{suggestion_id}/decision")
    def decide(suggestion_id: int, body: Decision):
        with connect(db_path) as db:
            db.execute("BEGIN IMMEDIATE")
            suggestion = db.execute("SELECT * FROM suggestions WHERE id = ?", (suggestion_id,)).fetchone()
            if suggestion is None:
                raise HTTPException(404, "Suggestion not found")
            state = "approved" if body.action == "approve" else "rejected"
            if suggestion["state"] == state:
                return {"state": state}
            if suggestion["state"] != "pending":
                raise HTTPException(409, "This suggestion has already been reviewed.")
            if state == "approved":
                row = get_device(db, suggestion["asset_tag"])
                if row["revision"] != suggestion["revision"]:
                    raise HTTPException(409, "The device changed. Request a fresh suggestion.")
                apply_update(db, row, {suggestion["field"]: suggestion["proposed_value"]})
            db.execute("UPDATE suggestions SET state = ? WHERE id = ?", (state, suggestion_id))
            return {"state": state}
