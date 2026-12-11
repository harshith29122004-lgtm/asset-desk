import os
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from review import register_routes
from store import FIELDS, connect, initialize

ROOT = Path(__file__).resolve().parent.parent
SORTABLE = Literal["asset_tag", "device_type", "manufacturer", "model", "country",
                   "status", "purchase_date", "warranty_end", "cost"]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


class DeviceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1)
    serial_number: Label | None = None
    device_type: Label = None
    manufacturer: Label = None
    model: Label = None
    status: Label = None
    assigned_to: Label | None = None
    country: Label = None
    purchase_date: date | None = None
    warranty_end: date | None = None
    cost: float | None = Field(default=None, ge=0, allow_inf_nan=False)


def get_device(db, tag):
    row = db.execute("SELECT * FROM devices WHERE asset_tag = ?", (tag,)).fetchone()
    if row is None:
        raise HTTPException(404, "Device not found")
    return dict(row)


def apply_update(db, row, changes):
    if not changes:
        raise HTTPException(422, "Supply at least one field to update")
    merged = row | changes
    if {"purchase_date", "warranty_end"} & changes.keys():
        purchase, warranty = merged["purchase_date"], merged["warranty_end"]
        if purchase and warranty and warranty < purchase:
            raise HTTPException(422, "Warranty end must be on or after purchase")
    if "serial_number" in changes and changes["serial_number"] and changes["serial_number"] != row["serial_number"]:
        duplicate = db.execute(
            """SELECT 1 FROM devices WHERE asset_tag != ?
               AND lower(trim(serial_number)) = lower(trim(?))""",
            (row["asset_tag"], changes["serial_number"]),
        ).fetchone()
        if duplicate:
            raise HTTPException(409, "That serial number belongs to another device")
    columns = ", ".join(f"{key} = ?" for key in changes if key in FIELDS)
    db.execute(
        f"UPDATE devices SET {columns}, revision = revision + 1 WHERE asset_tag = ?",
        (*changes.values(), row["asset_tag"]),
    )
    return get_device(db, row["asset_tag"])


def create_app(db_path=None, csv_path=None):
    db_path = db_path or os.getenv("ASSET_DB", "asset-desk.sqlite3")
    csv_path = csv_path or os.getenv("ASSET_CSV", str(ROOT / "data" / "devices.csv"))

    @asynccontextmanager
    async def lifespan(app):
        initialize(db_path, csv_path)
        yield

    app = FastAPI(title="Asset Desk", lifespan=lifespan)

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    @app.get("/api/devices")
    def list_devices(
        q: Annotated[str, Query(max_length=160)] = "",
        country: Annotated[str, Query(max_length=160)] = "",
        status: Annotated[str, Query(max_length=160)] = "",
        device_type: Annotated[str, Query(max_length=160)] = "",
        sort: SORTABLE = "asset_tag",
        direction: Literal["asc", "desc"] = "asc",
        page: Annotated[int, Query(ge=1, le=1000000)] = 1,
        page_size: Annotated[int, Query(ge=1, le=100)] = 15,
    ):
        conditions, params = [], []
        if q.strip():
            fields = ("asset_tag", "serial_number", "manufacturer", "model", "assigned_to")
            conditions.append("(" + " OR ".join(f"instr(lower({field}), lower(?)) > 0" for field in fields) + ")")
            params.extend([q.strip()] * len(fields))
        for field, value in (("country", country), ("status", status), ("device_type", device_type)):
            if value:
                conditions.append(f"{field} = ?")
                params.append(value)
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        with connect(db_path) as db:
            db.execute("BEGIN")
            total = db.execute(f"SELECT count(*) FROM devices{where}", params).fetchone()[0]
            rows = db.execute(
                f"""SELECT * FROM devices{where}
                    ORDER BY {sort} COLLATE NOCASE {direction}, asset_tag
                    LIMIT ? OFFSET ?""",
                (*params, page_size, (page - 1) * page_size),
            ).fetchall()
        return {"items": [dict(row) for row in rows], "total": total, "page": page, "page_size": page_size}

    @app.get("/api/devices/{tag}")
    def detail(tag: str):
        with connect(db_path) as db:
            return get_device(db, tag)

    @app.patch("/api/devices/{tag}")
    def update(tag: str, body: DeviceUpdate):
        with connect(db_path) as db:
            db.execute("BEGIN IMMEDIATE")
            row = get_device(db, tag)
            if row["revision"] != body.revision:
                raise HTTPException(409, "The device changed. Reload before saving.")
            changes = body.model_dump(mode="json", exclude_unset=True, exclude={"revision"})
            return apply_update(db, row, changes)

    @app.get("/api/summary")
    def summary():
        with connect(db_path) as db:
            db.execute("BEGIN")
            groups = {
                key: [dict(row) for row in db.execute(
                    f"SELECT {key} AS label, count(*) AS count FROM devices GROUP BY {key} ORDER BY count DESC, {key}"
                )]
                for key in ("status", "country", "device_type")
            }
        return {"total": sum(row["count"] for row in groups["status"]), **groups}

    register_routes(app, db_path, get_device, apply_update)
    return app


app = create_app()
