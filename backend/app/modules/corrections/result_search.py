"""Search result identifiers and the saved coordinate sources shown in the preview."""

from typing import Any, Literal

from fastapi import HTTPException
from sqlalchemy import JSON, and_, case, false, func, or_, select, type_coerce
from sqlalchemy.orm import Session

from app.models.correction import CorrectionTarget
from app.models.correction_decision import CorrectionDecision
from app.models.upload import SourceRecord, UploadBatch
from app.modules.upload.normalization import normalize_column_name, raw_fields

ResultSearchField = Literal["all", "row_number", "objectid", "agenda", "idpel"]


def source_row_number(term: str) -> int:
    """Validate a source row without interpreting numeric customer identifiers."""
    if not term.isascii() or not term.isdigit() or len(term) > 10:
        raise HTTPException(422, "Nomor baris harus berupa bilangan bulat positif.")
    number = int(term)
    if not 1 <= number <= 2147483647:
        raise HTTPException(422, "Nomor baris harus antara 1 dan 2147483647.")
    return number


def coordinate_source_match(db: Session, pattern: str) -> Any:
    """Mirror export attribution: prefer the primary matching saved observation."""
    candidate = CorrectionDecision.candidate
    fields = candidate["fields"]

    def observations(name: str) -> tuple[Any, Any]:
        items = (
            func.json_array_elements(candidate["observations"])
            .table_valued("value")
            .render_derived(name=name)
            if db.get_bind().dialect.name == "postgresql"
            else func.json_each(candidate["observations"])
            .table_valued("value")
            .alias(name)
        )
        return items, type_coerce(items.c.value, JSON)

    def matching_pair(item: Any) -> Any:
        return and_(
            fields["lat"].as_float().is_not(None),
            fields["lon"].as_float().is_not(None),
            item["fields"]["lat"].as_float() == fields["lat"].as_float(),
            item["fields"]["lon"].as_float() == fields["lon"].as_float(),
        )

    primary_rows, primary = observations("primary_coordinate_source")
    has_primary = (
        select(1)
        .select_from(primary_rows)
        .where(
            matching_pair(primary),
            primary["record_id"].as_integer().is_not(None),
            primary["record_id"].as_integer()
            == fields["source_record_id"].as_integer(),
        )
        .correlate(CorrectionDecision)
        .exists()
    )
    rows, item = observations("coordinate_source")
    filename = func.coalesce(item["filename"].as_string(), "")
    sheet = item["source_sheet"].as_string()
    label = case(
        (and_(sheet.is_not(None), sheet != ""), filename + " (" + sheet + ")"),
        else_=filename,
    )
    return (
        select(1)
        .select_from(rows)
        .where(
            CorrectionDecision.candidate_id.is_not(None),
            matching_pair(item),
            or_(
                item["record_id"].as_integer()
                == fields["source_record_id"].as_integer(),
                ~has_primary,
            ),
            label.ilike(pattern, escape="\\"),
        )
        .correlate(CorrectionDecision)
        .exists()
    )


def result_search(
    db: Session, batch: UploadBatch, q: str, search_field: ResultSearchField = "all"
) -> Any:
    """Search only the selected field; retain broad matching in the default mode."""
    term = q.strip()
    if search_field == "row_number":
        return SourceRecord.row_number == source_row_number(term)
    pattern = (
        "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    )

    def target(key: str) -> Any:
        return case(
            (
                CorrectionDecision.id.is_not(None),
                CorrectionDecision.target_fields[key].as_string(),
            ),
            (
                CorrectionTarget.id.is_not(None),
                CorrectionTarget.fields[key].as_string(),
            ),
            else_=SourceRecord.normalized_data[key].as_string(),
        )

    if search_field == "idpel":
        return or_(
            target("idpel").ilike(pattern, escape="\\"),
            and_(
                CorrectionDecision.candidate_id.is_not(None),
                CorrectionDecision.candidate["fields"]["idpel"]
                .as_string()
                .ilike(pattern, escape="\\"),
            ),
        )
    headers = batch.source_headers
    if not headers:
        first = (
            db.query(SourceRecord.data)
            .filter_by(batch_id=batch.id)
            .order_by(SourceRecord.id)
            .first()
        )
        headers = list((first[0] or {}).keys()) if first else []
    objectid = next(
        (key for key in headers if normalize_column_name(key) == "objectid"), None
    )
    objectid_match = (
        SourceRecord.data[objectid].as_string().ilike(pattern, escape="\\")
        if objectid
        else false()
    )
    if search_field == "objectid":
        return objectid_match
    agenda = raw_fields(
        {header: header for header in headers}, batch.column_mapping
    ).get("agenda_ref")
    agenda_value = target("agenda_ref")
    if agenda:
        agenda_value = func.coalesce(
            func.nullif(agenda_value, ""), SourceRecord.data[agenda].as_string()
        )
    agenda_match = agenda_value.ilike(pattern, escape="\\")
    if search_field == "agenda":
        return agenda_match

    legacy = or_(
        *(
            func.coalesce(
                CorrectionTarget.fields[key].as_string(),
                SourceRecord.normalized_data[key].as_string(),
            ).ilike(pattern, escape="\\")
            for key in ("idpel", "nama", "meter_ref", "target_ref")
        ),
        *(
            CorrectionDecision.candidate["fields"][key]
            .as_string()
            .ilike(pattern, escape="\\")
            for key in ("idpel", "nama")
        ),
        CorrectionDecision.actor.ilike(pattern, escape="\\"),
    )
    matches = [target(key).ilike(pattern, escape="\\") for key in ("idpel", "nama")]
    candidate_kind = case(
        (
            CorrectionDecision.candidate_id.is_not(None),
            CorrectionDecision.candidate["fields"]["jenis_pel"].as_string(),
        ),
        else_=None,
    )
    matches.extend(
        [
            objectid_match,
            agenda_match,
            func.coalesce(func.nullif(candidate_kind, ""), target("jenis_pel")).ilike(
                pattern, escape="\\"
            ),
        ]
    )
    if term.isascii() and term.isdigit() and len(term) <= 18:
        matches.append(SourceRecord.row_number == int(term))
    matches.append(coordinate_source_match(db, pattern))
    # SourceRecord.batch_id already restricts this query to the selected file.
    # A global FTS lookup would scan millions of unrelated rows for short terms.
    return or_(legacy, *matches)
