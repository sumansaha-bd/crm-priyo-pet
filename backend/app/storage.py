"""Private files. Nothing is public; readers get a short-lived signed URL."""
import time
import uuid
from pathlib import Path
from urllib.parse import quote

from .config import cfg
from .db import session
from .errors import fail
from .security import sign

MAX_BYTES = 15 * 1024 * 1024
TYPES = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp", "pdf": "application/pdf"}


def _s3():
    import boto3
    return boto3.client("s3", endpoint_url=cfg.s3_endpoint or None,
                        aws_access_key_id=cfg.s3_access_key or None, aws_secret_access_key=cfg.s3_secret_key or None)


def sniff(b):
    """Trust the bytes, not the file name."""
    if b[:3] == b"\xff\xd8\xff":
        return "jpg"
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "webp"
    if b[:5] == b"%PDF-":
        return "pdf"


def save(upload, folder, allow_pdf=False):
    data = upload.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        fail(413, "File is larger than 15 MB", "ফাইলটি ১৫ MB-এর বেশি")
    ext = sniff(data)
    if not ext or (ext == "pdf" and not allow_pdf):
        fail(415, "Upload a JPG, PNG or WebP image" + (" or a PDF" if allow_pdf else ""), "JPG, PNG, WebP" + (" বা PDF" if allow_pdf else "") + " ফাইল দিন")
    key = f"{folder}/{uuid.uuid4().hex}.{ext}"
    if cfg.s3_bucket:
        _s3().put_object(Bucket=cfg.s3_bucket, Key=key, Body=data, ContentType=TYPES[ext])
    elif cfg.files_in_db:
        with session() as db:
            db.run("INSERT INTO files(key, data) VALUES (%s, %s)", [key, data])
    else:
        p = Path(cfg.storage_dir) / key
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return key


def read(key):
    if cfg.s3_bucket:
        return _s3().get_object(Bucket=cfg.s3_bucket, Key=key)["Body"].read()
    if cfg.files_in_db:
        with session() as db:
            data = db.val("SELECT data FROM files WHERE key=%s", [key])
        if data is None:
            raise FileNotFoundError(key)
        return data
    return (Path(cfg.storage_dir) / key).read_bytes()


def url(key):
    if not key:
        return None
    if cfg.s3_bucket:
        return _s3().generate_presigned_url("get_object", Params={"Bucket": cfg.s3_bucket, "Key": key}, ExpiresIn=cfg.signed_url_seconds)
    exp = int(time.time()) + cfg.signed_url_seconds
    return f"/api/files/{quote(key)}?exp={exp}&sig={sign('file', key, exp)}"
