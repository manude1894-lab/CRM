"""Pydantic schemas: Account."""
import re

from pydantic import BaseModel, Field, ConfigDict, field_validator
from typing import Literal, Optional
from datetime import date, datetime
from app.schemas.phone import MobilePairRules, number_validator
from app.schemas.identity import passport_validator


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_FYE_RE = re.compile(r"^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")


class _ClientFieldRules(BaseModel):
    """BRD §5–§8 field formats, shared by create and update so they can't drift apart.

    Formats only — whether a field is *mandatory* is checked by account_service.missing_mandatory()
    at Submit (BRD §12 step 11), because each section is saved on its own before the profile is complete.
    """

    @field_validator("trn_vat_number", "corp_tax_registration_number", mode="before", check_fields=False)
    @classmethod
    def _tax_number(cls, v):
        """Triam 16-11-2026: letters and digits (a foreign VAT number may start with letters, e.g. GB), no spaces
        or symbols, kept in capitals. A UAE number must be 15 digits: checked in account_service with the country."""
        if v in (None, ""):
            return v
        v = str(v).strip().upper()
        if not v.isalnum() or not v.isascii():
            raise ValueError("must contain letters and digits only (no spaces or symbols)")
        return v

    @field_validator("client_category", mode="before", check_fields=False)
    @classmethod
    def _category(cls, v):
        if v in (None, ""):
            return None
        if v not in ("Under Formation", "Existing"):
            raise ValueError("must be 'Under Formation' or 'Existing'")
        return v

    @field_validator("lei_number", mode="before", check_fields=False)
    @classmethod
    def _lei(cls, v):
        if v in (None, ""):
            return None
        v = str(v).strip().upper()
        if not v.isalnum() or len(v) > 20:
            raise ValueError("must be up to 20 letters and digits")
        return v

    @field_validator("individual_email", "contact_email", mode="before", check_fields=False)
    @classmethod
    def _email(cls, v):
        if v in (None, ""):
            return v
        v = str(v).strip()
        if not _EMAIL_RE.match(v):
            raise ValueError("is not a valid email address")
        return v

    @field_validator("financial_year_end", mode="before", check_fields=False)
    @classmethod
    def _fye(cls, v):
        # Stored as MM-DD (sorts and compares cleanly); displayed as DD-MMM per BRD §14.
        if v in (None, ""):
            return v
        v = str(v).strip()
        if not _FYE_RE.match(v):
            raise ValueError("must be a month and day (MM-DD)")
        return v

    @field_validator("search_name", mode="before", check_fields=False)
    @classmethod
    def _search_name(cls, v):
        if v is None:
            return v
        v = " ".join(str(v).split())
        return v or None


class AddressBlock(BaseModel):
    line1: Optional[str] = None
    line2: Optional[str] = None
    landmark: Optional[str] = None
    zip: Optional[str] = None
    po_box: Optional[str] = None
    city: Optional[str] = None
    country: Optional[str] = None


class AccountImportRow(BaseModel):
    account_type: Optional[str] = None
    licensing_authority_other: Optional[str] = Field(None, max_length=100)
    kyc_verified_by: Optional[str] = Field(None, max_length=150)
    is_pep: Optional[bool] = None
    search_name: Optional[str] = Field(None, max_length=120)
    company_name: str = Field(..., min_length=1, max_length=255)
    country: Optional[str] = None
    tags: Optional[str] = None
    single_point_of_contact: Optional[str] = None
    anchor_entity: Optional[str] = None
    non_anchor_entities: Optional[list[str]] = None
    registration_number: Optional[str] = Field(None, max_length=30)
    incorporation_date: Optional[date] = None
    license_number: Optional[str] = None
    risk_rating: Optional[str] = None
    spoc_id: Optional[int] = None
    non_anchor_rm_ids: Optional[list[int]] = None

    licensing_authority: Optional[str] = None
    license_start_date: Optional[date] = None
    license_expiry_date: Optional[date] = None
    regulatory_license_expiry_date: Optional[date] = None
    is_regulated: Optional[bool] = None
    regulator_name: Optional[str] = None
    regulator_other: Optional[str] = None
    license_category: Optional[str] = None
    license_activities: Optional[str] = None

    registered_address: Optional[AddressBlock] = None
    operating_address: Optional[AddressBlock] = None

    trn_vat_number: Optional[str] = Field(None, max_length=20)
    corp_tax_registered: Optional[bool] = None
    corp_tax_registration_number: Optional[str] = Field(None, max_length=20)

    financial_year_end: Optional[str] = None

    has_introducer: Optional[bool] = None
    introducer_name: Optional[str] = None

    profile_status: Optional[str] = None

    engagement_letter_signed: Optional[bool] = None
    engagement_letter_valid_until: Optional[date] = None

    aml_classification: Optional[str] = None
    edd_reason: Optional[str] = Field(None, max_length=250)
    cdd_completion_date: Optional[date] = None

    date_of_birth: Optional[date] = None
    country_of_birth: Optional[str] = None
    nationality: Optional[str] = None
    passport_number: Optional[str] = None
    passport_expiry_date: Optional[date] = None
    screening_date: Optional[date] = None
    country_of_residence: Optional[str] = None
    residential_address: Optional[AddressBlock] = None
    individual_mobile_country_code: Optional[str] = None
    individual_mobile_number: Optional[str] = Field(None, max_length=12)
    individual_email: Optional[str] = None
    uae_visa_number: Optional[str] = None
    uae_visa_expiry: Optional[date] = None
    client_category: Optional[str] = None  # "Under Formation" | "Existing"
    contact_mobile_country_code: Optional[str] = None
    contact_mobile_number: Optional[str] = Field(None, max_length=12)
    contact_email: Optional[str] = None
    nature_of_business: Optional[str] = Field(None, max_length=1000)
    lei_number: Optional[str] = Field(None, max_length=20)
    lei_expiry_date: Optional[date] = None
    is_one_time_service: Optional[bool] = None
    nature_of_services_sought: Optional[list[str]] = None


class DuplicateMatch(BaseModel):
    id: int
    company_name: str
    score: int


class AccountBulkUpdateRequest(BaseModel):
    ids: list[int] = Field(..., min_length=1)
    spoc_id: Optional[int] = None
    risk_rating: Optional[str] = None


class BulkUpdateResult(BaseModel):
    id: int
    status: str  # "ok" | "error"
    message: Optional[str] = None


class AccountImportRequest(BaseModel):
    rows: list[AccountImportRow]
    dry_run: bool = True


class AccountImportRowResult(BaseModel):
    row_index: int
    company_name: str
    status: str  # "ok" | "duplicate" | "error"
    message: Optional[str] = None
    account_id: Optional[int] = None


class AccountImportResponse(BaseModel):
    dry_run: bool
    created: int
    skipped: int
    results: list[AccountImportRowResult]


class AccountBase(_ClientFieldRules):
    account_type: str = "Corporate"  # Corporate / Individual
    search_name: Optional[str] = Field(None, max_length=120)
    licensing_authority_other: Optional[str] = Field(None, max_length=100)
    kyc_verified_by: Optional[str] = Field(None, max_length=150)
    company_name: str = Field(..., min_length=1, max_length=255)
    country: Optional[str] = None
    tags: Optional[str] = None
    single_point_of_contact: Optional[str] = None
    anchor_entity: Optional[str] = None
    non_anchor_entities: Optional[list[str]] = None
    registration_number: Optional[str] = Field(None, max_length=30)
    incorporation_date: Optional[date] = None
    license_number: Optional[str] = Field(None, max_length=30)
    risk_rating: Optional[str] = None
    owner_id: Optional[int] = None
    spoc_id: Optional[int] = None
    non_anchor_rm_ids: Optional[list[int]] = None

    licensing_authority: Optional[str] = None
    license_start_date: Optional[date] = None
    license_expiry_date: Optional[date] = None
    regulatory_license_expiry_date: Optional[date] = None
    is_regulated: Optional[bool] = None
    regulator_name: Optional[str] = None
    regulator_other: Optional[str] = Field(None, max_length=100)
    license_category: Optional[str] = Field(None, max_length=100)
    license_activities: Optional[str] = Field(None, max_length=250)

    registered_address: Optional[AddressBlock] = None
    operating_address: Optional[AddressBlock] = None

    trn_vat_number: Optional[str] = Field(None, max_length=20)
    corp_tax_registered: Optional[bool] = None
    corp_tax_registration_number: Optional[str] = Field(None, max_length=20)

    financial_year_end: Optional[str] = None

    has_introducer: Optional[bool] = None
    introducer_name: Optional[str] = None

    profile_status: str = "New"

    engagement_letter_signed: Optional[bool] = None
    engagement_letter_valid_until: Optional[date] = None

    aml_classification: Optional[str] = None
    edd_reason: Optional[str] = Field(None, max_length=250)
    cdd_completion_date: Optional[date] = None

    is_pep: Optional[bool] = None  # direct-editable only for Individual accounts (no parties to roll up from)

    # Individual client (BRD §6)
    date_of_birth: Optional[date] = None
    country_of_birth: Optional[str] = None
    nationality: Optional[str] = None
    passport_number: Optional[str] = None
    passport_expiry_date: Optional[date] = None
    screening_date: Optional[date] = None
    country_of_residence: Optional[str] = None
    residential_address: Optional[AddressBlock] = None
    individual_mobile_country_code: Optional[str] = None
    individual_mobile_number: Optional[str] = Field(None, max_length=12)
    individual_email: Optional[str] = None
    uae_visa_number: Optional[str] = None
    uae_visa_expiry: Optional[date] = None
    client_category: Optional[str] = None  # "Under Formation" | "Existing"
    contact_mobile_country_code: Optional[str] = None
    contact_mobile_number: Optional[str] = Field(None, max_length=12)
    contact_email: Optional[str] = None
    nature_of_business: Optional[str] = Field(None, max_length=1000)
    lei_number: Optional[str] = Field(None, max_length=20)
    lei_expiry_date: Optional[date] = None
    is_one_time_service: Optional[bool] = None
    nature_of_services_sought: Optional[list[str]] = None
    br_person_met: Optional[str] = Field(None, max_length=255)
    br_meeting_date: Optional[date] = None
    br_meeting_time: Optional[str] = Field(None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    br_meeting_place: Optional[str] = Field(None, max_length=255)
    br_meeting_mode: Optional[Literal["Face to Face", "Video Call"]] = None
    br_rationale: Optional[str] = Field(None, max_length=4000)


class AccountCreate(AccountBase, MobilePairRules):
    # Triam UAT 12-11-2026: mobile numbers are digits only and carry their country code.
    MOBILE_PAIRS = (("contact_mobile_country_code", "contact_mobile_number"),
                    ("individual_mobile_country_code", "individual_mobile_number"))
    _mobile_digits = number_validator("contact_mobile_number", "individual_mobile_number")
    _passport = passport_validator("passport_number")  # Triam 20-11-2026
    prospect_id: Optional[int] = None  # BRD §4A — the prospect this client is created from
    # BRD §3 duplicate exception — only honoured for users with client.approve.
    allow_duplicate: bool = False
    duplicate_reason: Optional[str] = Field(None, max_length=255)


class AccountUpdate(_ClientFieldRules, MobilePairRules):
    # Triam UAT 12-11-2026: mobile numbers are digits only and carry their country code.
    MOBILE_PAIRS = (("contact_mobile_country_code", "contact_mobile_number"),
                    ("individual_mobile_country_code", "individual_mobile_number"))
    _mobile_digits = number_validator("contact_mobile_number", "individual_mobile_number")
    _passport = passport_validator("passport_number")  # Triam 20-11-2026
    PARTIAL = True
    account_type: Optional[str] = None
    search_name: Optional[str] = Field(None, max_length=120)
    licensing_authority_other: Optional[str] = Field(None, max_length=100)
    kyc_verified_by: Optional[str] = Field(None, max_length=150)
    company_name: Optional[str] = None
    country: Optional[str] = None
    tags: Optional[str] = None
    single_point_of_contact: Optional[str] = None
    anchor_entity: Optional[str] = None
    non_anchor_entities: Optional[list[str]] = None
    registration_number: Optional[str] = Field(None, max_length=30)
    incorporation_date: Optional[date] = None
    license_number: Optional[str] = Field(None, max_length=30)
    risk_rating: Optional[str] = None
    owner_id: Optional[int] = None
    spoc_id: Optional[int] = None
    non_anchor_rm_ids: Optional[list[int]] = None

    licensing_authority: Optional[str] = None
    license_start_date: Optional[date] = None
    license_expiry_date: Optional[date] = None
    regulatory_license_expiry_date: Optional[date] = None
    is_regulated: Optional[bool] = None
    regulator_name: Optional[str] = None
    regulator_other: Optional[str] = Field(None, max_length=100)
    license_category: Optional[str] = Field(None, max_length=100)
    license_activities: Optional[str] = Field(None, max_length=250)

    registered_address: Optional[AddressBlock] = None
    operating_address: Optional[AddressBlock] = None

    trn_vat_number: Optional[str] = Field(None, max_length=20)
    corp_tax_registered: Optional[bool] = None
    corp_tax_registration_number: Optional[str] = Field(None, max_length=20)

    financial_year_end: Optional[str] = None

    has_introducer: Optional[bool] = None
    introducer_name: Optional[str] = None

    profile_status: Optional[str] = None

    engagement_letter_signed: Optional[bool] = None
    engagement_letter_valid_until: Optional[date] = None

    aml_classification: Optional[str] = None
    edd_reason: Optional[str] = Field(None, max_length=250)
    cdd_completion_date: Optional[date] = None

    is_pep: Optional[bool] = None

    date_of_birth: Optional[date] = None
    country_of_birth: Optional[str] = None
    nationality: Optional[str] = None
    passport_number: Optional[str] = None
    passport_expiry_date: Optional[date] = None
    screening_date: Optional[date] = None
    country_of_residence: Optional[str] = None
    residential_address: Optional[AddressBlock] = None
    individual_mobile_country_code: Optional[str] = None
    individual_mobile_number: Optional[str] = Field(None, max_length=12)
    individual_email: Optional[str] = None
    uae_visa_number: Optional[str] = None
    uae_visa_expiry: Optional[date] = None
    client_category: Optional[str] = None  # "Under Formation" | "Existing"
    contact_mobile_country_code: Optional[str] = None
    contact_mobile_number: Optional[str] = Field(None, max_length=12)
    contact_email: Optional[str] = None
    nature_of_business: Optional[str] = Field(None, max_length=1000)
    lei_number: Optional[str] = Field(None, max_length=20)
    lei_expiry_date: Optional[date] = None
    is_one_time_service: Optional[bool] = None
    nature_of_services_sought: Optional[list[str]] = None
    br_person_met: Optional[str] = Field(None, max_length=255)
    br_meeting_date: Optional[date] = None
    br_meeting_time: Optional[str] = Field(None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    br_meeting_place: Optional[str] = Field(None, max_length=255)
    br_meeting_mode: Optional[Literal["Face to Face", "Video Call"]] = None
    br_rationale: Optional[str] = Field(None, max_length=4000)


class AccountRead(AccountBase):
    id: int
    approval_stage: Optional[str] = None
    account_uid: str
    client_id: Optional[str] = None
    temp_id: Optional[str] = None
    prospect_id: Optional[int] = None
    status_updated_at: Optional[datetime] = None
    approved_at: Optional[datetime] = None
    status_updated_by_id: Optional[int] = None
    status_reason_code: Optional[str] = None
    status_reason: Optional[str] = None
    onboarding_invoice_wanted: Optional[bool] = None  # Invoice for Onboarding Services: Yes / No (UAT 19-11-2026)
    duplicate_override_reason: Optional[str] = None
    next_aml_review_date: Optional[date] = None
    is_pep: bool = False
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
