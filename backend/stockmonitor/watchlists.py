"""Watchlist persistence."""
from __future__ import annotations

from typing import List, Optional

from .db import Database, now

DEFAULT_SYMBOLS = [
    "EURHUF=X", "HUF=X", "4GLD.DE", "^GSPC", "^STOXX", "NVDA", "4IG.BD", "^NDX", "^VIX",
    "BTC-USD", "GC=F", "MSFT", "EFGN.SW", "HOLN.SW", "SUNN.SW",
]
SORT_MODES = ("custom", "name", "change", "symbol")


class Watchlists:
    def __init__(self, db: Database):
        self.db = db

    def seed(self) -> None:
        if self.db.one("SELECT 1 FROM watchlists LIMIT 1"):
            return
        with self.db.tx() as c:
            cur = c.execute("INSERT INTO watchlists(name, position, created_at) VALUES(?,?,?)", ("Watchlist", 0, now()))
            wid = cur.lastrowid
            c.executemany(
                "INSERT INTO watchlist_items(watchlist_id, symbol, position) VALUES(?,?,?)",
                [(wid, s, i) for i, s in enumerate(DEFAULT_SYMBOLS)],
            )

    def all(self) -> List[dict]:
        lists = [dict(r) for r in self.db.query("SELECT * FROM watchlists ORDER BY position, id")]
        items = self.db.query("SELECT watchlist_id, symbol, position, group_name FROM watchlist_items ORDER BY position, id")
        by: dict = {}
        for it in items:
            by.setdefault(it["watchlist_id"], []).append({"symbol": it["symbol"], "group": it["group_name"]})
        for wl in lists:
            wl["items"] = by.get(wl["id"], [])
        return lists

    def exists(self, wid: int) -> bool:
        return self.db.one("SELECT 1 FROM watchlists WHERE id=?", (wid,)) is not None

    def create(self, name: str) -> int:
        pos = (self.db.one("SELECT COALESCE(MAX(position), -1) + 1 p FROM watchlists")["p"])
        return self.db.execute("INSERT INTO watchlists(name, position, created_at) VALUES(?,?,?)", (name, pos, now())).lastrowid

    def update(self, wid: int, name: Optional[str] = None, sort_mode: Optional[str] = None) -> None:
        if name is not None:
            self.db.execute("UPDATE watchlists SET name=? WHERE id=?", (name, wid))
        if sort_mode is not None:
            if sort_mode not in SORT_MODES:
                raise ValueError("invalid sort mode")
            self.db.execute("UPDATE watchlists SET sort_mode=? WHERE id=?", (sort_mode, wid))

    def delete(self, wid: int) -> None:
        if (self.db.one("SELECT COUNT(*) n FROM watchlists")["n"]) <= 1:
            raise ValueError("cannot delete the last watchlist")
        self.db.execute("DELETE FROM watchlists WHERE id=?", (wid,))

    def reorder_lists(self, ids: List[int]) -> None:
        with self.db.tx() as c:
            c.executemany("UPDATE watchlists SET position=? WHERE id=?", [(i, wid) for i, wid in enumerate(ids)])

    def add_item(self, wid: int, symbol: str, group: str = "") -> None:
        pos = self.db.one("SELECT COALESCE(MAX(position), -1) + 1 p FROM watchlist_items WHERE watchlist_id=?", (wid,))["p"]
        self.db.execute(
            "INSERT OR IGNORE INTO watchlist_items(watchlist_id, symbol, position, group_name) VALUES(?,?,?,?)",
            (wid, symbol, pos, group),
        )

    def remove_item(self, wid: int, symbol: str) -> None:
        self.db.execute("DELETE FROM watchlist_items WHERE watchlist_id=? AND symbol=?", (wid, symbol))

    def set_group(self, wid: int, symbol: str, group: str) -> None:
        self.db.execute("UPDATE watchlist_items SET group_name=? WHERE watchlist_id=? AND symbol=?", (group, wid, symbol))

    def reorder_items(self, wid: int, symbols: List[str]) -> None:
        with self.db.tx() as c:
            c.executemany(
                "UPDATE watchlist_items SET position=? WHERE watchlist_id=? AND symbol=?",
                [(i, wid, s) for i, s in enumerate(symbols)],
            )
