from typing import Annotated

from pydantic import AwareDatetime, Field

from api.schemas.decisions import SizeRequest
from api.schemas.evidence import RecordId, Strict
from api.schemas.opportunities import Note

Price = Annotated[str, Field(strict=True, min_length=1, max_length=27)]


class Terms(SizeRequest):
    account_id: RecordId
    support: Price
    lower: Price
    resistance: Price
    invalidation: Note


class Observation(Strict):
    price: Price
    source: Note
    observed_at: AwareDatetime
