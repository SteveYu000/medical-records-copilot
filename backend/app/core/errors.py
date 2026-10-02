from fastapi import HTTPException


def fail(code: int, message: str, **details):
    raise HTTPException(code, detail={"message": message, **details})
