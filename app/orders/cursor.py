"""The cursor of GET /orders: where the previous page ended.

Opaque to the client, so the ordering can change later without breaking anyone. Not signed:
the company always comes from the token, so an edited cursor only moves inside one's own orders.
"""

import base64

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, NaiveDatetime, ValidationError


class Cursor(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    at: NaiveDatetime  # created_at of the last order of the page
    id: int = Field(ge=1, le=2**31 - 1)  # its id, which decides between equal times
    status: str | None  # the filter the page was asked with

    def encode(self) -> str:
        return base64.urlsafe_b64encode(self.model_dump_json().encode()).decode()


def decode(value: str, status: str | None) -> Cursor:
    try:
        cursor = Cursor.model_validate_json(base64.urlsafe_b64decode(value.encode()))
    except (ValueError, ValidationError):
        raise HTTPException(422, "Invalid cursor")
    if cursor.status != status:
        raise HTTPException(422, "This cursor belongs to a different status filter")
    return cursor
