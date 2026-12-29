from pydantic import Field
from api.schemas.wealth import Input, Money, Text


class Simulation(Input):
    revision: str = Field(pattern="^[a-f0-9]{64}$")
    account: Text
    symbol: Text
    assigned: dict[str, Money]
    frozen: dict[str, Money]
    sale: Money = Field(gt=0)
    cost: Money
    reason: str = Field(min_length=1, max_length=300)
