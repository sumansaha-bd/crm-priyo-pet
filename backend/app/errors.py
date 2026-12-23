from fastapi import HTTPException


def fail(status, en, bn=None, **extra):
    raise HTTPException(status, {"en": en, "bn": bn or en, **extra})
