"""Per-share, non-annualized expectations. Missing costs are not zero."""
from decimal import Decimal, localcontext


def expected_prices(estimate):
    if estimate is None:
        return None
    with localcontext() as ctx:
        ctx.prec = 50
        weighted = sum(case.target * case.probability_pct
                       for case in (estimate.bear, estimate.base, estimate.bull)) / 100

        def gain(price):
            return str(((price / estimate.current - 1) * 100).quantize(Decimal("0.0001")))

        net = None
        if estimate.dividend is not None and estimate.fees is not None:
            net = gain(weighted + estimate.dividend - estimate.fees)
        return dict(weighted=format(weighted, "f"), price_pct=gain(weighted), net_pct=net)
