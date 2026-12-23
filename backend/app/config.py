import os
import time
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# The clinic's clock, whatever the server is set to.
os.environ["TZ"] = "Asia/Dhaka"
time.tzset()
# libpq sends this when it connects. Unlike "options", connection poolers accept it.
os.environ["PGTZ"] = "Asia/Dhaka"

BASE = Path(__file__).resolve().parent.parent


class Config(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: str = "production"
    hosted: bool = False  # serverless host: no permanent disk, no Redis, no background worker
    database_url: str = "postgresql://priyo:priyo@localhost:5432/priyo"
    database_url_unpooled: str = ""  # direct connection for migrations and backups, when database_url goes through a pooler
    redis_url: str = "redis://localhost:6379/0"
    secret_key: str = ""
    base_url: str = "http://localhost:8000"
    vercel_project_production_url: str = ""
    cron_secret: str = ""
    session_hours: int = 12
    require_admin_2fa: bool = True

    # private file storage: local folder, or S3 / Cloudflare R2 when a bucket is set
    storage_dir: str = str(BASE / "storage")
    s3_bucket: str = ""
    s3_endpoint: str = ""
    s3_access_key: str = ""
    s3_secret_key: str = ""
    signed_url_seconds: int = 600

    # messaging. In dry-run nothing leaves the server; messages are logged as "simulated".
    messaging_dry_run: bool = True
    wa_phone_number_id: str = ""
    wa_token: str = ""
    wa_app_secret: str = ""
    wa_verify_token: str = ""
    wa_api_version: str = "v24.0"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    # generic HTTP gateway: POST form with these field names
    sms_url: str = ""
    sms_api_key: str = ""
    sms_sender_id: str = ""
    sms_field_key: str = "api_key"
    sms_field_sender: str = "senderid"
    sms_field_to: str = "number"
    sms_field_text: str = "message"
    sms_inbound_token: str = ""

    # online payment; a gateway is offered only when its keys are set
    sslcz_store_id: str = ""
    sslcz_store_password: str = ""
    sslcz_url: str = "https://securepay.sslcommerz.com"  # test: https://sandbox.sslcommerz.com
    bkash_app_key: str = ""
    bkash_app_secret: str = ""
    bkash_username: str = ""
    bkash_password: str = ""
    bkash_url: str = "https://tokenized.pay.bka.sh/v1.2.0-beta"  # test: https://tokenized.sandbox.bka.sh/v1.2.0-beta
    nagad_merchant_id: str = ""
    nagad_merchant_number: str = ""
    nagad_public_key: str = ""  # Nagad's gateway key
    nagad_private_key: str = ""  # the merchant's key
    nagad_url: str = "https://api.mynagad.com"

    backup_dir: str = str(BASE / "backups")
    backup_s3_bucket: str = ""
    backup_keep_days: int = 30
    tasks_inline: bool = False  # run background jobs in-process (development/tests)
    sentry_dsn: str = ""
    static_dir: str = str(BASE.parent / "frontend" / "dist")

    @property
    def direct_url(self):
        return self.database_url_unpooled or self.database_url

    @property
    def files_in_db(self):
        return self.hosted and not self.s3_bucket

    @property
    def dev(self):
        return self.env != "production"


cfg = Config()
if cfg.hosted:
    cfg.tasks_inline = True
    if "base_url" not in cfg.model_fields_set and cfg.vercel_project_production_url:
        cfg.base_url = "https://" + cfg.vercel_project_production_url
if not cfg.secret_key:
    if not cfg.dev:
        raise RuntimeError("SECRET_KEY must be set in production")
    cfg.secret_key = "development-only-secret-key-not-for-production"
