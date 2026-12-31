"""Order log persistence. Caller owns the transaction shared with risk updates."""


class OrderStore:
    def __init__(self, cache, portfolio):
        self.cache = cache
        self.prefix = portfolio + ":" if portfolio else ""

    def insert(self, order_id, symbol, side, qty, price, status, created):
        self.cache.conn.execute(
            "INSERT INTO order_log VALUES (?,?,?,?,?,?,?)",
            (self.prefix + order_id, symbol, side, qty, price, status, created),
        )

    def active_rows(self, order_id):
        return self.cache.conn.execute(
            "SELECT rowid, symbol, side, status, qty FROM order_log "
            "WHERE order_id=? AND status IN ('PENDING','SUBMITTED','PARTIAL') LIMIT 2",
            (self.prefix + order_id,),
        ).fetchall()

    def acknowledge(self, rowid, order_id, status, qty, price):
        updated = self.cache.conn.execute(
            "UPDATE order_log SET order_id=?, status=?, qty=?, price=? WHERE rowid=?",
            (self.prefix + order_id, status, qty, price, rowid),
        )
        if updated.rowcount != 1:
            raise RuntimeError("未能确认委托回执")

    def update(self, rowid, status, qty, price):
        updated = self.cache.conn.execute(
            "UPDATE order_log SET status=?, qty=?, price=? WHERE rowid=?",
            (status, qty, price, rowid),
        )
        if updated.rowcount != 1:
            raise RuntimeError("未能更新未决委托日志")

    def slippage(self, order_id, symbol, side, signal_price, fill_price, percent, created):
        self.cache.conn.execute(
            "INSERT INTO slippage_log VALUES (?,?,?,?,?,?,?)",
            (self.prefix + order_id, symbol, side, signal_price, fill_price, percent, created),
        )
