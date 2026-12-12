"""Regression cases for rotated scans, missing sheets and conflicting uploads."""

import csv
from pathlib import Path

import cv2
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.database import Base
from app.routes.exports import per_question_export, student_summary_export
from app.routes.scans import replace_duplicate_page
from app.services import scan_batch_service as scans
from app.services.scoring_service import maybe_finalize_exam
from tests.test_standard_test_scan_e2e import (
    _mark,
    _quiz,
    generate_exam_sheets,
    get_settings,
    render_page_to_bgr,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def marked_sheet(db, students=1):
    exam = _quiz(db, student_count=students)
    pdf = generate_exam_sheets(db, exam)
    layout = exam.sheet_instances[0].sheet_template.coordinate_map_json
    image = render_page_to_bgr(get_settings().data_root / pdf.download_path, 0, dpi=150)
    for question, choice in zip(layout["questions"], "1234", strict=True):
        _mark(image, layout, question, choice)
    return exam, image, layout


def upload(db, exam, image):
    batch = scans.create_scan_batch(
        db, exam.id, "scan.png", cv2.imencode(".png", image)[1].tobytes()
    )
    scans.process_scan_batch(db, batch)
    return batch.scanned_pages[0]


@pytest.mark.parametrize(
    "rotation", [cv2.ROTATE_180, cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_90_COUNTERCLOCKWISE]
)
def test_rotated_sheet(db, rotation):
    exam, image, _ = marked_sheet(db)
    page = upload(db, exam, cv2.rotate(image, rotation))
    assert page.review_status == "ok"
    assert maybe_finalize_exam(db, exam)
    assert exam.results[0].total_score == 4


def test_missing_participant(db):
    exam, image, _ = marked_sheet(db, 2)
    upload(db, exam, image)
    assert not maybe_finalize_exam(db, exam)
    with pytest.raises(HTTPException) as error:
        student_summary_export(exam.id, "csv", db)
    assert error.value.status_code == 409


def test_rescan_requires_decision_and_single_export(db):
    exam, image, layout = marked_sheet(db)
    old = upload(db, exam, image)
    assert maybe_finalize_exam(db, exam)
    _mark(image, layout, layout["questions"][0], "2")
    new = upload(db, exam, image)
    assert new.review_status == "duplicate_pending"
    assert old.review_status == "ok"
    assert not maybe_finalize_exam(db, exam)
    for export in (student_summary_export, per_question_export):
        with pytest.raises(HTTPException) as error:
            export(exam.id, "csv", db)
        assert error.value.status_code == 409
    replace_duplicate_page(new.id, db)
    assert new.review_status == "needs_review"
    assert len(new.responses) == 4
    from app.services.review_service import correct_response

    response = next(r for r in new.responses if r.status == "multiple_mark")
    correct_response(db, response.id, "2")
    assert maybe_finalize_exam(db, exam)
    for export, count in [(student_summary_export, 1), (per_question_export, 4)]:
        with Path(export(exam.id, "csv", db).path).open(encoding="utf-8-sig") as file:
            rows = list(csv.DictReader(file))
        assert len(rows) == count
        if count == 1:
            assert float(rows[0]["total_score"]) == 3


def test_failed_retry_preserves_accepted_page(db, monkeypatch):
    exam, image, _ = marked_sheet(db)
    page = upload(db, exam, image)
    batch = page.scan_batch
    original = page.id

    def fail(*args, **kwargs):
        raise ValueError("synthetic failure")

    monkeypatch.setattr(scans, "_detect_qr_token", fail)
    with pytest.raises(ValueError, match="synthetic failure"):
        scans.process_scan_batch(db, batch)
    assert batch.scanned_pages[0].id == original
    assert len(batch.scanned_pages[0].responses) == 4


def test_peer_turn_and_failed_retry(db, monkeypatch):
    from app.services import peer_review_scan_service as peer
    from tests.test_peer_review_anonymous_workflow import (
        PeerReviewRating,
        _peer_review_exam,
        _peer_review_scan_image,
        generate_peer_review_pages,
        get_or_create_form,
    )

    exam, students = _peer_review_exam(db)
    form = get_or_create_form(db, exam)
    page = generate_peer_review_pages(db, exam)[0]
    key = students[0].id, exam.competencies[0].id
    relative = _peer_review_scan_image(page, {key: 5}, file_name="turned_peer.png")
    path = str(get_settings().data_root / relative)
    assert cv2.imwrite(path, cv2.rotate(cv2.imread(path), cv2.ROTATE_180))
    batch = peer.create_peer_review_batch(
        db, form.id, form.rater_groups[0].id, "turned_peer.png", relative
    )
    peer.process_peer_review_batch(db, batch)
    rating = (
        db.query(PeerReviewRating).filter_by(target_student_id=key[0], competency_id=key[1]).one()
    )
    assert rating.final_score == 5
    original = rating.id

    def fail(*args, **kwargs):
        raise ValueError("synthetic failure")

    monkeypatch.setattr(peer, "_detect_qr_token", fail)
    with pytest.raises(ValueError, match="synthetic failure"):
        peer.process_peer_review_batch(db, batch, force=True)
    assert db.get(PeerReviewRating, original).final_score == 5


def test_unresolved_page_blocks_export_even_after_recalculation(db):
    from app.routes.results import recalculate_results

    exam, image, _ = marked_sheet(db)
    page = upload(db, exam, image)
    assert maybe_finalize_exam(db, exam)
    page.alignment_status = "failed"
    db.commit()
    recalculate_results(exam.id, db)
    assert exam.status == "needs_review"
    with pytest.raises(HTTPException) as error:
        per_question_export(exam.id, "xlsx", db)
    assert error.value.status_code == 409
