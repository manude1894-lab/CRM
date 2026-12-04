"""Client profile lifecycle + maker-checker (BRD §11, §12 steps 10–14, §14, §15). See p2-design.md.

All status changes go through here; `profile_status` can no longer be edited directly.

New clients are approved in two steps (BRD §7–§10). While Awaiting Approval the
pending request's `stage` says where it is:
  Compliance — the MLRO completes the CDD section and approves with comments
  Approver   — the Approver gives the final approval with comments → Approved (Client ID issued)
A rejection at either step returns the client to the RM as Rejected, with the reason (BRD §8, §19, §20).
It stays Rejected while the RM corrects it, until it is submitted again.

    New ──save──> WIP ──Submit──> Awaiting Approval ──Approve──> Approved ──Activate──> Active
                   ^                 │  │                                     │   ^
                   └───────Withdraw──┘  │                       Deactivate/Reactivate (Inactive)
    Rejected <────────Reject────────────┘   (Rejected ──Submit──> Awaiting Approval)
                                                               Mark for Exit ─> Marked for Exit ─> Exited
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.audit import log_event
from app.auth.permissions import has_permission
from app.models import Account, ApprovalRequest, ApprovalStatus, User
from app.schemas.account import AccountRead
from app.schemas.account_party import AccountPartyRead
from app.services import access_control, master_service, notification_service

NEW, WIP, AWAITING, APPROVED, ACTIVE = "New", "WIP", "Awaiting Approval", "Approved", "Active"
INACTIVE, MARKED_EXIT, EXITED = "Inactive", "Marked for Exit", "Exited"
REJECTED = "Rejected"
# Triam UAT 18-11-2026: statuses the RM sets while onboarding. The two Pending ones say what the client is
# waiting for and change nothing else; On Hold pauses it (no submission) and Dropped closes it (read-only,
# with a reason), until the RM resumes or reopens it.
PENDING_CLIENT, PENDING_AUTHORITY = "Pending with Client", "Pending with Regn Authority"
ON_HOLD, DROPPED = "On Hold", "Dropped"
# With the RM, being prepared or corrected: editable and ready to be submitted.
WITH_RM = (NEW, WIP, REJECTED, PENDING_CLIENT, PENDING_AUTHORITY)
# Parked by the RM: not submitted until resumed / reopened.
PARKED = (ON_HOLD, DROPPED)
# Not yet approved: no Client ID, no service requests.
ONBOARDING = (*WITH_RM, AWAITING, *PARKED)

DROP_REASONS = ("Client not responding", "Client withdrew", "Rejected and not pursued", "Created in error", "Other")
# Triam UAT 25-11-2026 row 184: the CO marks a client for exit for one of these reasons, with a comment.
EXIT_REASONS = ("Due to AML reasons", "Due to commercial considerations")
EXIT_COMMENT_MAX = 250

MIN_REJECT_TEXT = 15
MAX_COMMENT_WORDS = 250
STAGE_COMPLIANCE, STAGE_APPROVER = "Compliance", "Approver"


def _comment(text: Optional[str], label: str) -> str:
    """The mandatory comment boxes (RM/Sales, Compliance, Approver): required, up to 250 words."""
    text = (text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail=f"{label} are required")
    if len(text.split()) > MAX_COMMENT_WORDS:
        raise HTTPException(status_code=400, detail=f"{label} can be at most {MAX_COMMENT_WORDS} words")
    return text


def stage_of(req: Optional[ApprovalRequest]) -> Optional[str]:
    if req is None:
        return None
    return req.stage or STAGE_COMPLIANCE


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _set_status(acc: Account, status: str, user: User) -> None:
    acc.profile_status = status
    acc.status_updated_at = _now()
    acc.status_updated_by_id = user.id
    acc.status_reason_code = acc.status_reason = None  # a reason belongs to the status it was given for


def pending_request(db: Session, account_id: int) -> Optional[ApprovalRequest]:
    return (db.query(ApprovalRequest)
            .filter(ApprovalRequest.account_id == account_id, ApprovalRequest.status == ApprovalStatus.PENDING.value)
            .order_by(ApprovalRequest.id.desc()).first())


# ─── Hooks used by other services ───────────────────────────────────────────

def assert_editable(acc: Account) -> None:
    """While a profile is with the checker it's frozen, so they approve exactly what was submitted."""
    if acc.profile_status == AWAITING:
        raise HTTPException(status_code=409, detail="This client is awaiting approval and is locked. Withdraw the submission to make changes.")
    if acc.profile_status == EXITED:
        raise HTTPException(status_code=409, detail="This client has exited and can no longer be changed.")
    if acc.profile_status == DROPPED:
        raise HTTPException(status_code=409, detail="This client was dropped. Reopen it to make changes.")


def note_edit(acc: Account, user: User) -> None:
    """BRD §11 — the first save after creation moves a New profile to WIP (work in progress)."""
    if acc.profile_status == NEW:
        _set_status(acc, WIP, user)


# ─── Checks ─────────────────────────────────────────────────────────────────

def _can_see(db, acc, user) -> bool:
    return access_control.user_can_access_account(db, acc, user)


def gives_compliance_approval(user: User) -> bool:
    """Triam UAT 10-11-2026: the two levels are held by different people. Whoever holds the Final Approval
    right can't give the Compliance (1st level) approval, even with that right as well (an Administrator, say)."""
    return has_permission(user, "client.approve") and not has_permission(user, "client.final_approve")


def _is_checker_for(user: User, req: Optional[ApprovalRequest]) -> bool:
    return gives_compliance_approval(user) and (req is None or not access_control.same_person(req.maker, user))


def _gave_compliance_approval(db: Session, req: Optional[ApprovalRequest], user: User) -> bool:
    return req is not None and req.compliance_checker_id is not None and         access_control.same_person(db.get(User, req.compliance_checker_id), user)


def _is_final_approver_for(user: User, req: Optional[ApprovalRequest], db: Optional[Session] = None) -> bool:
    return has_permission(user, "client.final_approve") and (req is None or not access_control.same_person(req.maker, user))         and not (db is not None and _gave_compliance_approval(db, req, user))


def _missing(acc: Account) -> list[dict]:
    from app.services.account_service import missing_mandatory  # local: account_service imports this module
    return missing_mandatory(acc)


def _missing_cdd(acc: Account) -> list[dict]:
    from app.services.account_service import missing_cdd
    return missing_cdd(acc)


def allowed_actions(db: Session, acc: Account, user: User) -> list[dict]:
    """Every action valid from the current status, with whether *this* user may do it and why not.
    Drives the workflow buttons, so the UI never offers something the server would refuse."""
    if has_permission(user, "read_only"):
        return []  # Inquiry & Reports: view only (BRD §13)
    status = acc.profile_status
    req = pending_request(db, acc.id) if status == AWAITING else None
    approver = has_permission(user, "client.approve")
    out = []

    def add(action, label, ok, why=None, code=403):
        # code: HTTP status the server returns if this action is attempted while not allowed.
        out.append({"action": action, "label": label, "allowed": bool(ok), "reason": None if ok else why,
                    "_code": None if ok else code})

    if status in WITH_RM:
        missing = _missing(acc)
        add("submit", "Submit for approval", not missing,
            f"{len(missing)} mandatory field{'s' if len(missing) != 1 else ''} still missing", code=400)
        # Triam UAT 18-11-2026: the RM says what the client is waiting for, pauses it or drops it.
        if status != PENDING_CLIENT:
            add("pending_client", "Pending with Client", True)
        if status != PENDING_AUTHORITY:
            add("pending_authority", "Pending with Regn Authority", True)
        if status in (PENDING_CLIENT, PENDING_AUTHORITY):
            add("resume", "Back to WIP", True)
        add("hold", "Put On Hold", True)
        add("drop", "Drop", True)
    elif status == ON_HOLD:
        add("resume", "Resume", True)
        add("drop", "Drop", True)
    elif status == DROPPED:
        add("reopen", "Reopen", True)
    elif status == AWAITING:
        is_maker = req is not None and access_control.same_person(req.maker, user)
        own = "You submitted this profile, so someone else must review it"
        # Triam 22-11-2026: one person may be both RM and CO. They never approve or reject a client they are the RM
        # of (Anchor or Non-anchor, under any of their logins), whoever submitted it.
        own_rm = access_control.is_clients_rm(db, acc, user)
        rm_why = "You are this client's RM, so another approver must review it"
        if stage_of(req) == STAGE_APPROVER:
            final = has_permission(user, "client.final_approve")
            why = own if is_maker and final else rm_why if final and own_rm else                 "You gave the Compliance approval, so another person gives the Final approval"                 if final and _gave_compliance_approval(db, req, user) else "Needs the Approver"
            final_ok = _is_final_approver_for(user, req, db) and not own_rm
            add("approve", "Final Approval", final_ok, why)
            add("reject", "Reject", final_ok, why)
        else:
            why = own if is_maker and approver else rm_why if gives_compliance_approval(user) and own_rm else                 "Needs Compliance (MLRO). A Final Approver can't give the Compliance approval"                 if approver and not gives_compliance_approval(user) else "Needs Compliance (MLRO)"
            checker = _is_checker_for(user, req) and not own_rm
            missing_cdd = _missing_cdd(acc) if checker else []
            if checker and missing_cdd:
                add("approve", "Compliance Approval", False,
                    "Complete the CDD section first: " + ", ".join(m["label"] for m in missing_cdd), code=400)
            else:
                add("approve", "Compliance Approval", checker, why)
            add("reject", "Reject", checker, why)
            add("withdraw", "Withdraw submission", is_maker or approver, "Only the submitter or Compliance can withdraw")
    elif status in (APPROVED, ACTIVE):
        # Triam UAT 28-11-2026: no Activate button - an Approved client (imported, or approved before the Final
        # approval made clients Active) is serviced as it is, with the same actions as an Active one.
        add("deactivate", "Mark Inactive", approver, "Needs an approver (CO / MLRO)")
        add("mark_exit", "Mark for Exit", approver, "Only Compliance (CO / MLRO) marks a client for exit")
    elif status == INACTIVE:
        add("reactivate", "Reactivate", approver, "Needs an approver (CO / MLRO)")
        add("mark_exit", "Mark for Exit", approver, "Only Compliance (CO / MLRO) marks a client for exit")
    elif status == MARKED_EXIT:
        last = _last_status_actor(db, acc)
        marked_by_me = last is not None and access_control.same_person(db.get(User, last), user)
        add("confirm_exit", "Confirm Exit", approver and not marked_by_me,
            "Another approver must confirm the exit you marked" if approver else "Needs an approver (CO / MLRO)")
        add("cancel_exit", "Remove Exit Marking", approver, "Only Compliance (CO / MLRO) removes the exit marking")
    return out


def _last_status_actor(db: Session, acc: Account) -> Optional[int]:
    return acc.status_updated_by_id


def _lock(db: Session, acc: Account) -> None:
    """Two people acting on one client at once are handled one after the other (Triam UAT 05-11-2026): the
    row stays locked until this action commits, and the second then sees the new state and is refused.
    FOR UPDATE is a no-op on SQLite, used in tests."""
    db.query(Account).filter(Account.id == acc.id).with_for_update().populate_existing().one()


def _assert_expected_stage(db: Session, acc: Account, expected_stage: Optional[str]) -> None:
    """The level the user's screen showed when they decided. A stale screen must not apply their decision
    to the next level, which someone holding both rights could otherwise do with a second click."""
    if expected_stage and acc.profile_status == AWAITING:
        stage = stage_of(pending_request(db, acc.id))
        if stage != expected_stage:
            raise HTTPException(status_code=409, detail=f"This client has already moved on and is now with {'the Approver' if stage == STAGE_APPROVER else 'Compliance'}. Refresh to see the latest.")


def _require(db: Session, acc: Account, user: User, action: str) -> None:
    if not _can_see(db, acc, user):
        raise HTTPException(status_code=403, detail="Access denied")
    match = next((a for a in allowed_actions(db, acc, user) if a["action"] == action), None)
    if match is None:
        raise HTTPException(status_code=409, detail=f"'{action}' isn't possible while the client is {acc.profile_status}")
    if not match["allowed"]:
        raise HTTPException(status_code=match["_code"], detail=match["reason"])


def _snapshot(acc: Account) -> dict:
    return {
        "account": AccountRead.model_validate(acc).model_dump(mode="json"),
        "parties": [AccountPartyRead.model_validate(p).model_dump(mode="json") for p in acc.parties],
    }


def _approvers(db: Session) -> list[User]:
    return [u for u in db.query(User).filter(User.is_active == True).all() if has_permission(u, "client.approve")]  # noqa: E712


def _compliance_approvers(db: Session) -> list[User]:
    """Who gives the Compliance approval on a new client (not the Final Approvers, Triam UAT 10-11-2026)."""
    return [u for u in _approvers(db) if gives_compliance_approval(u)]


def _label(acc: Account) -> str:
    return f"{acc.company_name} ({acc.client_id or acc.account_uid})"


# ─── Actions ────────────────────────────────────────────────────────────────

def submit(db: Session, acc: Account, user: User, comment: Optional[str] = None, kyc_declared: bool = False) -> ApprovalRequest:
    """BRD §12 step 11 — the maker submits; every mandatory field must be complete. BRD §7:
    with mandatory RM/Sales comments and the declaration that KYC verification is done."""
    _lock(db, acc)
    _require(db, acc, user, "submit")
    comment = _comment(comment, "RM/Sales comments")
    if not kyc_declared:
        raise HTTPException(status_code=400, detail="Confirm that the client's KYC verification is done as per the verification procedures")
    req = ApprovalRequest(account_id=acc.id, request_type="client_profile", status=ApprovalStatus.PENDING.value,
                          maker_id=user.id, maker_comment=comment, snapshot=_snapshot(acc),
                          stage=STAGE_COMPLIANCE, kyc_declared=True)
    db.add(req)
    _set_status(acc, AWAITING, user)
    db.flush()
    log_event(db, "submit", f"Client {_label(acc)} submitted for approval", subject_type="Account",
              subject_id=acc.id, account_id=acc.id, changes={"request_id": req.id})
    db.commit()
    for u in _compliance_approvers(db):
        if u.id != user.id:
            notification_service.notify_user(db, u.id, f"{user.name} submitted client {_label(acc)} for Compliance review.", "client_submitted",
                                             account_id=acc.id)
    return req


def approve(db: Session, acc: Account, user: User, comment: Optional[str] = None, expected_stage: Optional[str] = None) -> ApprovalRequest:
    """Compliance step: the MLRO approves with comments and the client goes to the Approver. Approver
    step: final approval with comments → Approved, and the Client ID is issued (BRD §10; Triam UAT
    18-11-2026 row 90: the Client ID only after the Final approval)."""
    _lock(db, acc)
    _assert_expected_stage(db, acc, expected_stage)
    _require(db, acc, user, "approve")
    req = pending_request(db, acc.id)
    if stage_of(req) == STAGE_COMPLIANCE:
        comment = _comment(comment, "Compliance comments")
        req.compliance_checker_id, req.compliance_comment, req.compliance_decided_at = user.id, comment, _now()
        req.stage = STAGE_APPROVER
        req.snapshot = _snapshot(acc)  # now includes the CDD section Compliance completed
        log_event(db, "compliance_approve", f"Client {_label(acc)} approved by Compliance and passed to the Approver",
                  subject_type="Account", subject_id=acc.id, account_id=acc.id, changes={"request_id": req.id, "comment": comment})
        db.commit()
        notification_service.resolve(db, acc.id, "client_submitted", "approval_waiting")  # Compliance has decided
        for u in _final_approvers(db):
            if u.id != user.id:
                notification_service.notify_user(db, u.id, f"Client {_label(acc)} passed Compliance and needs your final approval.", "client_submitted",
                                                 account_id=acc.id)
        if req.maker_id:
            notification_service.notify_user(db, req.maker_id, f"Compliance ({user.name}) approved client {_label(acc)}; it is now with the Approver.", "client_approved", account_id=acc.id)
        return req

    comment = _comment(comment, "Approver's comments")
    req.status, req.checker_id, req.decided_at = ApprovalStatus.APPROVED.value, user.id, _now()
    req.reason_text = comment
    _issue_client_id(db, acc)
    # Triam UAT 25-11-2026 row 180: once the Final approval is given and the Client ID issued, the client is Active
    # at once (no separate Activate step). Clients already "Approved" before this keep their Activate button.
    _set_status(acc, ACTIVE, user)
    acc.approved_at = req.decided_at
    log_event(db, "approve", f"Client {_label(acc)} approved and active", subject_type="Account", subject_id=acc.id,
              account_id=acc.id, changes={"request_id": req.id, "comment": comment})
    db.commit()
    notification_service.resolve(db, acc.id, "client_submitted", "approval_waiting")
    if req.maker_id:
        notification_service.notify_user(db, req.maker_id, f"{user.name} gave the final approval for client {_label(acc)}.", "client_approved", account_id=acc.id)
    return req


def _issue_client_id(db: Session, acc: Account) -> None:
    """BRD §18; Triam UAT 18-11-2026 row 90: the Unique Client ID is issued at the Final approval."""
    if not acc.client_id and acc.anchor_entity:
        from app.services.account_service import next_client_id
        acc.client_id = next_client_id(db, acc.anchor_entity)


def _final_approvers(db: Session) -> list[User]:
    return [u for u in db.query(User).filter(User.is_active == True).all() if has_permission(u, "client.final_approve")]  # noqa: E712


def reject(db: Session, acc: Account, user: User, reason_code: str, reason_text: str, expected_stage: Optional[str] = None) -> ApprovalRequest:
    """BRD §12 step 13 / §14 — rejection needs a reason from the list and a meaningful explanation."""
    _lock(db, acc)
    _assert_expected_stage(db, acc, expected_stage)
    _require(db, acc, user, "reject")
    reason_text = (reason_text or "").strip()
    if not reason_code:
        raise HTTPException(status_code=400, detail="Choose a rejection reason")
    master_service.assert_valid(db, "rejection_reason", reason_code, "Rejection reason")
    if len(reason_text) < MIN_REJECT_TEXT:
        raise HTTPException(status_code=400, detail=f"Explain what needs fixing (at least {MIN_REJECT_TEXT} characters) so the maker can act on it")
    req = pending_request(db, acc.id)
    step = stage_of(req)
    req.status, req.checker_id, req.decided_at = ApprovalStatus.REJECTED.value, user.id, _now()
    req.reason_code, req.reason_text = reason_code, reason_text
    _set_status(acc, REJECTED, user)
    log_event(db, "reject", f"Client {_label(acc)} rejected by {step}: {reason_code}. {reason_text}", subject_type="Account",
              subject_id=acc.id, account_id=acc.id, changes={"request_id": req.id, "reason_code": reason_code, "reason_text": reason_text})
    db.commit()
    notification_service.resolve(db, acc.id, "client_submitted", "approval_waiting")
    if req.maker_id:
        notification_service.notify_user(db, req.maker_id, f"{user.name} rejected client {_label(acc)}: {reason_code}. {reason_text}", "client_rejected", account_id=acc.id)
    return req


def withdraw(db: Session, acc: Account, user: User) -> ApprovalRequest:
    _lock(db, acc)
    _require(db, acc, user, "withdraw")
    req = pending_request(db, acc.id)
    req.status, req.decided_at = ApprovalStatus.WITHDRAWN.value, _now()
    _set_status(acc, WIP, user)
    log_event(db, "withdraw", f"Submission of {_label(acc)} withdrawn", subject_type="Account", subject_id=acc.id,
              account_id=acc.id, changes={"request_id": req.id})
    db.commit()
    notification_service.resolve(db, acc.id, "client_submitted", "approval_waiting")
    return req


_STATUS_ACTIONS = {
    "activate": ACTIVE, "deactivate": INACTIVE, "reactivate": ACTIVE,
    "mark_exit": MARKED_EXIT, "cancel_exit": ACTIVE, "confirm_exit": EXITED,
    # Onboarding, set by the RM (Triam UAT 18-11-2026)
    "pending_client": PENDING_CLIENT, "pending_authority": PENDING_AUTHORITY, "hold": ON_HOLD, "drop": DROPPED,
    "resume": WIP, "reopen": WIP,
}
# The onboarding statuses keep their reason on the client, for the list and the reports.
_KEEPS_REASON = ("pending_client", "pending_authority", "hold", "drop", "mark_exit")


def change_status(db: Session, acc: Account, user: User, action: str, reason: Optional[str] = None,
                  reason_code: Optional[str] = None) -> Account:
    if action not in _STATUS_ACTIONS:
        raise HTTPException(status_code=400, detail=f"Unknown action '{action}'")
    _require(db, acc, user, action)
    reason = (reason or "").strip() or None
    if action == "deactivate" and not reason:
        raise HTTPException(status_code=400, detail="Give a reason")
    if action in ("mark_exit", "cancel_exit"):
        if not reason:
            raise HTTPException(status_code=400, detail="Add the comments (up to 250 characters)")
        if len(reason) > EXIT_COMMENT_MAX:
            raise HTTPException(status_code=400, detail=f"Comments can be at most {EXIT_COMMENT_MAX} characters")
    if action == "mark_exit":
        if reason_code not in EXIT_REASONS:
            raise HTTPException(status_code=400, detail=f"Choose why the client is marked for exit: {', '.join(EXIT_REASONS)}")
    elif action == "drop":
        if reason_code not in DROP_REASONS:
            raise HTTPException(status_code=400, detail=f"Choose why the client is dropped: {', '.join(DROP_REASONS)}")
        if reason_code == "Other" and not reason:
            raise HTTPException(status_code=400, detail="Explain why the client is dropped")
    else:
        reason_code = None
    old = acc.profile_status
    _set_status(acc, _STATUS_ACTIONS[action], user)
    if action in _KEEPS_REASON:
        acc.status_reason_code, acc.status_reason = reason_code, reason
    why = " · ".join(x for x in (reason_code, reason) if x)
    log_event(db, action, f"Client {_label(acc)}: {old} → {acc.profile_status}" + (f" ({why})" if why else ""),
              subject_type="Account", subject_id=acc.id, account_id=acc.id,
              changes={k: v for k, v in (("reason_code", reason_code), ("reason", reason)) if v} or None)
    db.commit()
    db.refresh(acc)
    return acc


# ─── Reads ──────────────────────────────────────────────────────────────────

def last_rejection(db: Session, acc: Account) -> Optional[dict]:
    """Who rejected a Rejected client, at which level, when and why (Triam UAT 05-11-2026)."""
    if acc.profile_status != REJECTED:
        return None
    req = (db.query(ApprovalRequest)
           .filter(ApprovalRequest.account_id == acc.id, ApprovalRequest.request_type == "client_profile",
                   ApprovalRequest.status == ApprovalStatus.REJECTED.value)
           .order_by(ApprovalRequest.id.desc()).first())
    if req is None:
        return None
    return {"rejected_by": req.checker.name if req.checker else None, "rejected_at": req.decided_at,
            "level": STAGE_APPROVER if req.compliance_checker_id else STAGE_COMPLIANCE,
            "reason_code": req.reason_code, "reason_text": req.reason_text}


def history(db: Session, account_id: int) -> list[ApprovalRequest]:
    """Client review history: onboarding submissions and amendments (drafts never reached Compliance)."""
    return (db.query(ApprovalRequest)
            .filter(ApprovalRequest.account_id == account_id,
                    ApprovalRequest.request_type.in_(("client_profile", "client_amendment")),
                    ~ApprovalRequest.status.in_((ApprovalStatus.DRAFT.value, ApprovalStatus.DISCARDED.value)))
            .order_by(ApprovalRequest.id.desc()).all())


def inbox(db: Session, user: User, status: str = ApprovalStatus.PENDING.value,
          request_type: Optional[str] = None) -> list[ApprovalRequest]:
    """The Compliance inbox — new clients and client amendments on clients this user may see."""
    q = db.query(ApprovalRequest).filter(ApprovalRequest.status == status)
    if request_type:
        q = q.filter(ApprovalRequest.request_type == request_type)
    # Triam UAT 18-11-2026 row 61: latest first. A decided request sorts by its decision date.
    reqs = q.order_by(func.coalesce(ApprovalRequest.decided_at, ApprovalRequest.submitted_at).desc(), ApprovalRequest.id.desc()).all()
    return [r for r in reqs if r.account is not None and access_control.user_can_access_account(db, r.account, user)
            and _in_my_queue(r, user, status)]


def pending_with(db: Session, reqs: list[ApprovalRequest]) -> dict[int, list[str]]:
    """Triam UAT 01-12-2026: the Compliance Approval menu shows who each pending request waits with - the people
    who may decide it now (never its maker or the client's RM, under any login; one name per person)."""
    users = [u for u in db.query(User).filter(User.is_active == True).all() if not u.is_super_admin]  # noqa: E712
    out: dict[int, list[str]] = {}
    for r in reqs:
        if r.status != ApprovalStatus.PENDING.value or r.account is None:
            continue
        if r.request_type == "client_profile":
            if stage_of(r) == STAGE_APPROVER:
                ok = [u for u in users if _is_final_approver_for(u, r, db)]
            else:
                ok = [u for u in users if _is_checker_for(u, r)]
        else:  # an amendment: any CO / MLRO other than its maker (amendment_service._assert_checker)
            ok = [u for u in users if has_permission(u, "client.approve") and not access_control.same_person(r.maker, u)]
        names, seen = [], set()
        for u in ok:
            if u.person_key in seen or has_permission(u, "read_only") or access_control.is_clients_rm(db, r.account, u) \
                    or not access_control.user_can_access_account(db, r.account, u):
                continue
            seen.add(u.person_key)
            names.append(u.name)
        out[r.id] = sorted(names)
    return out


def _in_my_queue(r: ApprovalRequest, user: User, status: str) -> bool:
    """Compliance and Inquiry see everything (Inquiry to look only, Triam UAT 05-11-2026); an Approver
    sees new clients at (or past) the Approver step."""
    if has_permission(user, "client.approve") or has_permission(user, "read_only"):
        return True
    if not has_permission(user, "client.final_approve") or r.request_type != "client_profile":
        return False
    return status != ApprovalStatus.PENDING.value or stage_of(r) == STAGE_APPROVER
