from decimal import localcontext

import pytest
from fastapi import HTTPException

from api.services.native_amounts import budget_amount, exact_amount, fixed, negated


def test_mark_rounding_and_budget_floor_are_distinct():
    with localcontext() as ctx:
        ctx.prec = 6
        assert exact_amount("1234567.0000005000") == "1234567.0000005"
        assert exact_amount("1E-9") == "0.000000001"
        assert exact_amount("100.00") == "100"
        assert fixed("1234567.0000005") == "1234567.000001"
        assert negated("1234567.0000005") == "-1234567.000001"
        assert budget_amount("1234567.0000005") == "1234567.000000"
        assert budget_amount("1E-6") == "0.000001"


@pytest.mark.parametrize("value", ["0", "-1", "NaN", "Infinity", "1E20", "bad"])
def test_invalid_budget_is_rejected(value):
    with pytest.raises(HTTPException) as exc:
        budget_amount(value)
    assert exc.value.status_code == 409
