"""Identify a broker portfolio without putting raw account IDs in logs or keys."""

from dataclasses import dataclass
from hashlib import sha256
import json

from data.cache_state import AccountEntries
from data.order_store import OrderStore


@dataclass(frozen=True)
class AccountScope:
    name: str
    members: tuple[str, ...]


def broker_scope(broker) -> AccountScope | None:
    accounts = getattr(broker, "trading_accounts", None)
    if not isinstance(accounts, dict) or not accounts:
        return None
    name = broker.name.removeprefix("retrying:")

    def identifier(value):
        raw = json.dumps(value, sort_keys=True, separators=(",", ":"))
        return name + ":" + sha256(raw.encode()).hexdigest()[:24]

    return AccountScope(identifier(accounts), tuple(identifier(a) for a in sorted(set(accounts.values()))))


class PendingOrders(OrderStore):
    """Hold all member slots until risk booking and final status commit together."""

    def __init__(self, cache, broker_name, *, portfolio="", members=()):
        super().__init__(cache, portfolio)
        self.owner = portfolio or broker_name
        self.pending_key = "pending_order:" + self.owner
        self.before_key = "position_before:" + self.owner
        self.check_key = "position_check:" + self.owner
        self.quantity_key = "pending_order_qty:" + self.owner
        self.member_keys = tuple("pending_owner:" + key for key in members)
        name = broker_name.removeprefix("retrying:")
        self.legacy_keys = ("pending_order:" + name, "pending_order:retrying:" + name) if portfolio else ()

    def generation(self):
        # Include every member so switching market sets cannot replay an old decision.
        keys = tuple("generation:" + key for key in (self.member_keys or (self.owner,)))
        values = self.cache.load_risk_state_many(keys)
        return {key: values.get(key, "") for key in keys}

    def pending(self):
        if not self.member_keys:
            return self.cache.load_risk_state(self.pending_key)
        keys = (self.pending_key, self.check_key) + self.legacy_keys + self.member_keys
        state = self.cache.load_risk_state_many(keys)
        if any(state.get(key) for key in self.legacy_keys):
            raise RuntimeError("旧版未决委托缺少账户信息，请先人工核对")
        pending = state.get(self.pending_key)
        expected = self.owner if pending or state.get(self.check_key) else ""
        if any(state.get(key, "") != expected for key in self.member_keys):
            raise RuntimeError("账户存在其他组合的未决委托或标记不完整，请先核对")
        return pending

    def reserve(self, pending, quantity):
        self.cache.save_risk_state_many({
            self.pending_key: pending, self.quantity_key: str(quantity),
            **dict.fromkeys(self.member_keys, self.owner),
        })

    def clear(self, check=None):
        self.cache.save_risk_state(self.pending_key, "")
        values = {self.quantity_key: "", self.before_key: ""}
        if check:
            values[self.check_key] = json.dumps(check)
        else:
            values.update(dict.fromkeys(self.member_keys, ""))
        self.cache.save_risk_state_many(values)

    def confirm(self):
        self.cache.save_risk_state_many(dict.fromkeys((self.check_key,) + self.member_keys, ""))


class PortfolioState(AccountEntries):
    """Account-specific operational state on the caller's cache transaction."""

    def __init__(self, cache, scope: str):
        super().__init__(cache, scope)
        self.prefix = "portfolio:" + scope + ":"

    def load_risk_state(self, key):
        return self.cache.load_risk_state(self.prefix + key)

    def save_risk_state_many(self, values):
        records = {self.prefix + key: value for key, value in values.items()}
        # Existing monitoring readers display the last reporting portfolio.
        if "risk_operational_snapshot" in values:
            records["risk_operational_snapshot"] = values["risk_operational_snapshot"]
        self.cache.save_risk_state_many(records)
