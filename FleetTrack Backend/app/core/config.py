"""Application settings, read from environment variables or a .env file."""
import json
from functools import lru_cache
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy import URL


class LegacyIds(BaseSettings):
    """Ids that the desktop app hard-codes. Defaults are the Open Miracle / Balance seed values;
    override them with ``LEGACY_*`` variables if your database differs."""

    model_config = SettingsConfigDict(env_prefix="LEGACY_", env_file=".env", extra="ignore")

    # Account groups
    group_sundry_debtors: int = 26
    group_sundry_creditors: int = 22
    group_cash_in_hand: int = 27
    group_bank_account: int = 28
    group_bank_od: int = 29
    group_duties_and_taxes: int = 20

    # Ledgers
    ledger_cash: int = 1
    ledger_salary_advance: int = 3
    ledger_salary: int = 4
    ledger_pdc_payable: int = 6
    ledger_pdc_receivable: int = 7
    ledger_discount_allowed: int = 8
    ledger_discount_received: int = 9
    ledger_forex_gain_loss: int = 12
    ledger_salik: int = 1822
    ledger_traffic_fine: int = 1823

    # Voucher types
    voucher_opening_balance: int = 1
    voucher_opening_stock: int = 2
    # Sales Invoice voucher types the rental screens use (typeOfVoucher = "Sales Invoice").
    voucher_rental_invoice: int = 31
    voucher_salik_invoice: int = 32
    voucher_fine_invoice: int = 33

    # Sales item types (tbl_SalesDetailItemType) whose amounts go to a fixed income ledger instead of
    # the invoice's sales account: 6 = Salik toll -> Salik ledger, 8 = traffic fine -> fine ledger.
    item_type_ledgers: dict[int, int] = {6: 1822, 8: 1823}

    # Contract statuses (VT_StatusMaster). 8 = open is what the FleetTrack backend used; confirm the
    # closed ids against your database.
    contract_status_open: int = 8
    contract_status_closed: int = 9
    contract_vehicle_status_active: int = 10
    contract_vehicle_status_closed: int = 11

    # Tax used when a line has no tax ("NA" in the desktop app)
    tax_none: int = 1

    # Role whose users bypass privilege checks
    admin_role_id: int = 1


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "Balance ERP API"
    api_prefix: str = "/api/v1"
    environment: str = "development"

    # Either a full SQLAlchemy URL...
    database_url: str | None = None
    # ...or the SQL Server parts (same names FleetTrack uses).
    db_host: str | None = None
    db_port: int = 1433
    db_name: str | None = None
    db_username: str | None = None
    db_password: str | None = None
    db_driver: str = "ODBC Driver 18 for SQL Server"
    db_trust_server_certificate: bool = False
    db_echo: bool = False

    # Session cookie (signed, HttpOnly). The secret must be at least 32 characters.
    session_secret: str = Field(default="dev-only-session-secret-change-me-now!!", min_length=32)  # replace in production
    session_cookie_name: str = "balance_session"
    session_ttl_seconds: int = Field(default=8 * 60 * 60, ge=60)
    session_cookie_secure: bool = False
    session_cookie_samesite: str = "lax"
    session_cookie_domain: str | None = None

    # Store passwords written through the API as plain text, as the desktop app did. Leave this
    # off: the web app replaces the desktop client, and legacy plain-text passwords are upgraded
    # to hashes automatically when their owners next sign in.
    legacy_plaintext_passwords: bool = False

    # Uploaded vehicle and contract documents are stored on disk under this folder.
    upload_dir: str = "./uploads"
    max_upload_mb: int = Field(default=10, ge=1, le=100)

    # Outgoing mail (printed invoices, payslips). Leave smtp_host empty to turn email off.
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from: str | None = None
    smtp_starttls: bool = True

    log_level: str = "INFO"

    # Comma-separated in .env (CORS_ORIGINS=http://a,http://b); a JSON list also works.
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:3000", "http://127.0.0.1:3000"]

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value):
        if isinstance(value, str):
            text = value.strip()
            if text.startswith("["):
                return json.loads(text)
            return [v.strip() for v in text.split(",") if v.strip()]
        return value

    @property
    def sqlalchemy_url(self) -> str | URL:
        if self.database_url:
            return self.database_url
        if not (self.db_host and self.db_name):
            return "sqlite:///./balance_dev.db"
        return URL.create(
            "mssql+pyodbc",
            username=self.db_username,
            password=self.db_password,
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
            query={
                "driver": self.db_driver,
                "Encrypt": "yes",
                "TrustServerCertificate": "yes" if self.db_trust_server_certificate else "no",
            },
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()


@lru_cache
def get_legacy_ids() -> LegacyIds:
    return LegacyIds()
