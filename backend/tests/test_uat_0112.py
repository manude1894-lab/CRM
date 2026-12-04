"""Triam UAT 30-11-2026 / 01-12-2026.

- Row 218: the call / visit reports are by client and RM (Anchor and Non-anchor), for calls held and not held.
- License Category takes up to 100 characters.
- The Compliance Approval menu shows whom each pending request is with.
- A CO who can't approve an amendment (they made it, or are the client's RM) is told why and who can.
"""
from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from app.schemas.account import AccountCreate, AccountUpdate
from app.schemas.activity import ActivityCreate
from app.services import account_service, activity_service, amendment_service as amend, \
    client_workflow_service as wf, standard_reports_service as rpt
from tests import flow


def _report(db, acc, rm, days_ago, kind="Call Report"):
    act = activity_service.create_activity(db, ActivityCreate(
        account_id=acc.id, activity_date=date.today(), activity_type=kind, summary="Review",
        client_contact="Omar", location="JLT", final=True), rm)
    act.activity_date = date.today() - timedelta(days=days_ago)
    db.commit()
    return act


def test_license_category_takes_100_characters():
    assert AccountUpdate(license_category="x" * 100).license_category == "x" * 100
    with pytest.raises(ValidationError):
        AccountUpdate(license_category="x" * 101)
    with pytest.raises(ValidationError):
        AccountCreate(company_name="A", account_type="Corporate", license_category="x" * 101)


def test_calls_held_are_by_client_and_rm(db, make_user, make_account, real_user):
    admin = real_user("CO", "Cora CO")
    anchor, other = make_user("Anna Anchor"), make_user("Nik NonAnchor")
    a = make_account(name="Alpha Ltd", spoc=anchor, non_anchor=[other], profile_status="Active", client_id="TCPL/00001")
    _report(db, a, anchor, 2, "Visit Report")
    _report(db, a, anchor, 5)
    _report(db, a, other, 3)
    _report(db, a, other, 60)  # outside the period
    rep = rpt.run(db, admin, "visits-recorded", date_from=date.today() - timedelta(days=30))
    assert rep["columns"][:8] == ["Client ID", "Client Name", "Client Tag", "RM Name", "RM Role", "Calls", "Visits", "Total"]
    assert [(r[3], r[4], r[5], r[6], r[7]) for r in rep["rows"]] == [
        ("Anna Anchor", "Anchor RM", 1, 1, 2), ("Nik NonAnchor", "Non-anchor RM", 1, 0, 1)]
    only_nik = rpt.run(db, admin, "visits-recorded", date_from=date.today() - timedelta(days=30), rm_id=other.id)
    assert [r[3] for r in only_nik["rows"]] == ["Nik NonAnchor"]  # the RM filter matches a Non-anchor RM too


def test_no_call_lists_each_rm_without_one(db, make_user, make_account, real_user):
    admin = real_user("CO", "Cora CO")
    anchor, other = make_user("Anna Anchor"), make_user("Nik NonAnchor")
    a = make_account(name="Alpha Ltd", spoc=anchor, non_anchor=[other], profile_status="Active")
    make_account(name="Beta Ltd", spoc=anchor, profile_status="Active")
    _report(db, a, anchor, 3)  # the Anchor RM called Alpha; the Non-anchor RM last did 120 days ago
    _report(db, a, other, 120)
    rep = rpt.run(db, admin, "visits-not-done")  # the last 90 days
    lines = [(r[4], r[6], r[7], r[1], r[2]) for r in rep["rows"]]
    assert ("Beta Ltd", "Anna Anchor", "Anchor RM", "None yet", None) in lines
    assert ("Alpha Ltd", "Nik NonAnchor", "Non-anchor RM", "Call", 120) in lines
    assert len(lines) == 2  # Anna on Alpha did call
    assert lines[0][0] == "Beta Ltd"  # never called comes first


def test_pending_shows_whom_it_waits_with(db, people):
    acc = flow.complete_client(db, people["maker"])
    flow.submit(db, acc, people["maker"])
    rows = wf.inbox(db, people["checker"])
    assert wf.pending_with(db, rows)[rows[0].id] == ["Carl CO", "Mia MLRO"]
    flow.fill_cdd(db, acc, people["checker"])
    flow.compliance_approve(db, acc, people["checker"])
    rows = wf.inbox(db, people["approver"])
    assert wf.pending_with(db, rows)[rows[0].id] == ["Ada Approver"]


def test_amendment_maker_who_is_co_is_told_who_can_approve(db, people):
    acc = flow.approved_client(db, people)
    co = people["checker"]
    amend.start(db, acc, co)  # a CO amends the static data
    account_service.update_account(db, acc.id, AccountUpdate(nature_of_business="Banking"), co)
    amend.submit(db, acc, co, "New business")
    mine = amend.view(db, acc, co)
    assert "approve" not in mine["actions"]
    assert mine["blocked_reason"] == "You submitted this amendment, so another approver must review it"
    assert mine["pending_with"] == ["Carl CO"]
    other = amend.view(db, acc, people["checker2"])
    assert "approve" in other["actions"] and other["blocked_reason"] is None
    [row] = wf.inbox(db, people["checker2"], request_type="client_amendment")
    assert wf.pending_with(db, [row])[row.id] == ["Carl CO"]
    amend.approve(db, acc, people["checker2"], "Fine")
    assert acc.nature_of_business == "Banking"


def test_the_api_carries_the_reason_and_who_can_approve(db, people):
    from app.routers import workflow_router
    acc = flow.approved_client(db, people)
    co = people["checker"]
    amend.start(db, acc, co)
    account_service.update_account(db, acc.id, AccountUpdate(nature_of_business="Banking"), co)
    amend.submit(db, acc, co, "New business")
    state = workflow_router._amendment(db, acc, co)
    assert state.blocked_reason.startswith("You submitted this amendment") and state.pending_with == ["Carl CO"]
