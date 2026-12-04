"""Pydantic schemas: client workflow / maker-checker (BRD §11, §12, §15)."""
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class SubmitRequest(BaseModel):
    comment: Optional[str] = Field(None, max_length=4000)  # "RM/Sales comments", up to 250 words
    kyc_declared: bool = False  # "KYC verification is done as per extant verification procedures"


class ApproveRequest(BaseModel):
    comment: Optional[str] = Field(None, max_length=4000)  # Compliance / Approver comments, up to 250 words
    expected_stage: Optional[str] = None  # the level shown on the user's screen when they decided


class RejectRequest(BaseModel):
    reason_code: str = Field(..., min_length=1, max_length=60)
    reason_text: str = Field(..., max_length=2000)
    expected_stage: Optional[str] = None


class RejectOrComment(BaseModel):
    """Body for amendment decisions: a comment, or a rejection reason + explanation."""
    comment: Optional[str] = Field(None, max_length=1000)
    reason_code: Optional[str] = Field(None, max_length=60)
    reason_text: Optional[str] = Field(None, max_length=2000)


class StatusActionRequest(BaseModel):
    # activate | deactivate | reactivate | mark_exit | cancel_exit | confirm_exit; while onboarding (Triam UAT
    # 18-11-2026): pending_client | pending_authority | hold | drop (with reason_code) | resume | reopen
    action: str
    reason: Optional[str] = Field(None, max_length=500)
    reason_code: Optional[str] = Field(None, max_length=40)  # Drop: one of DROP_REASONS


class ApprovalRead(BaseModel):
    id: int
    account_id: Optional[int] = None
    request_type: str
    status: str
    maker_id: Optional[int] = None
    maker_name: Optional[str] = None
    submitted_at: datetime
    maker_comment: Optional[str] = None
    checker_id: Optional[int] = None
    checker_name: Optional[str] = None
    decided_at: Optional[datetime] = None
    reason_code: Optional[str] = None
    reason_text: Optional[str] = None
    changes: Optional[dict] = None  # before/after for amendments
    previous_request_id: Optional[int] = None
    stage: Optional[str] = None
    kyc_declared: Optional[bool] = None
    compliance_checker_id: Optional[int] = None
    compliance_checker_name: Optional[str] = None
    compliance_comment: Optional[str] = None
    compliance_decided_at: Optional[datetime] = None
    # Inbox convenience
    company_name: Optional[str] = None
    client_id: Optional[str] = None
    temp_id: Optional[str] = None
    account_type: Optional[str] = None
    pending_with: list[str] = []  # who may decide it now (Triam UAT 01-12-2026)

    model_config = ConfigDict(from_attributes=True)

    @classmethod
    def from_row(cls, r) -> "ApprovalRead":
        out = cls.model_validate(r)
        out.maker_name = r.maker.name if r.maker else None
        out.checker_name = r.checker.name if r.checker else None
        out.compliance_checker_name = r.compliance_checker.name if r.compliance_checker else None
        if r.account is not None:
            out.company_name, out.client_id, out.account_type = r.account.company_name, r.account.client_id, r.account.account_type
            out.temp_id = r.account.temp_id
        return out


class WorkflowAction(BaseModel):
    action: str
    label: str
    allowed: bool
    reason: Optional[str] = None


class WorkflowState(BaseModel):
    status: str
    stage: Optional[str] = None  # while Awaiting Approval: "Compliance" or "Approver"
    status_updated_at: Optional[datetime] = None
    status_updated_by: Optional[str] = None
    # Why the RM set the current onboarding status (Dropped, On Hold, Pending ...), and the Drop reasons to pick from.
    status_reason_code: Optional[str] = None
    status_reason: Optional[str] = None
    drop_reasons: list[str] = []
    exit_reasons: list[str] = []
    locked: bool
    actions: list[WorkflowAction]
    history: list[ApprovalRead]


class AmendmentState(BaseModel):
    """BRD §11 — the client's amendment, as the client screen shows it."""
    amendable: bool
    request: Optional[ApprovalRead] = None
    previous: Optional[ApprovalRead] = None  # the rejected / withdrawn request a draft continues
    diff: Optional[dict] = None
    preview: Optional[dict] = None  # staged client + parties (maker only)
    actions: list[str]
    blocked_reason: Optional[str] = None  # why this approver can't decide it (maker / client's RM)
    pending_with: list[str] = []  # who can (Triam UAT 01-12-2026)
    documents: list[dict] = []  # supporting documents filed with the amendment (Triam UAT 27-11-2026)
