"""The survey's wire format and safe, client-visible errors."""

import json
from typing import Literal

from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

KEY_PATTERN = r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
MAX_BYTES = 4096
Rating = Literal["Good", "OK", "Poor"]


class Submission(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    rating: Rating
    submission_key: str = Field(pattern=KEY_PATTERN)


class Record(BaseModel):
    response_id: str
    rating: Rating
    created_at_utc: str


class Receipt(Record):
    replayed: bool


class Detail(Record):
    business_date: str


class Listing(BaseModel):
    page: int
    page_size: int
    total: int
    items: list[Record]


class Page(Listing):
    business_date: str
    snapshot: str


class Overview(BaseModel):
    business_date: str
    timezone: str
    snapshot: str
    as_of_utc: str
    total: int
    counts: dict[Rating, int]
    responses: Listing


class Problem(Exception):
    def __init__(self, status: int, code: str, message: str, field: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.field = field


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate property")
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError("Invalid JSON number")


async def read_submission(request: Request) -> Submission:
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BYTES:
            raise Problem(413, "body_too_large", "The request exceeds 4 KiB.")
        data.extend(chunk)
    content_types = request.headers.getlist("content-type")
    if len(content_types) != 1 or content_types[0].split(";")[0].strip().lower() != "application/json":
        raise Problem(415, "unsupported_media_type", "Send JSON encoded as UTF-8.")
    try:
        obj = json.loads(data.decode(), object_pairs_hook=unique_object, parse_constant=reject_constant)
    except (ValueError, RecursionError):
        raise Problem(400, "malformed_json", "Send a valid JSON object.") from None
    try:
        return Submission.model_validate(obj)
    except ValidationError as exc:
        field = exc.errors(include_input=False)[0]["loc"]
        if field == ("rating",):
            raise Problem(422, "invalid_rating", "Choose Good, OK or Poor.", "rating") from None
        if field == ("submission_key",):
            raise Problem(422, "invalid_key", "Use a valid submission key.", "submission_key") from None
        raise Problem(422, "invalid_submission", "Check the submission fields.") from None


def params(request: Request, *allowed: str) -> dict[str, str]:
    query = request.query_params
    if len(query.multi_items()) != len(query) or set(query) - set(allowed):
        raise Problem(422, "invalid_query", "Check the request parameters.")
    return dict(query)
