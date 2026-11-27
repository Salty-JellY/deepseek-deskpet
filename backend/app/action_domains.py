"""A single bounded destructive confirmation and persistent undo domain."""
from collections import OrderedDict
import time

_pending: OrderedDict[str, tuple[str, float]] = OrderedDict()

def claim(device: str, domain: str):
    _pending[device] = (domain, time.monotonic() + 60)
    _pending.move_to_end(device)
    while len(_pending) > 16:
        _pending.popitem(last=False)

def owner(device: str) -> str | None:
    for key in list(_pending):
        if _pending[key][1] <= time.monotonic():
            del _pending[key]
    return _pending.get(device, (None, 0))[0]

def clear(device: str):
    _pending.pop(device, None)

def mark(conn, device: str, domain: str):
    if domain == "alarm":
        for table in ("todo_undo_rows", "todo_undo_targets", "todo_undo_meta"):
            conn.execute(f"DELETE FROM {table} WHERE device_id=?", (device,))
    else:
        conn.execute("DELETE FROM alarm_undo WHERE device_id=?", (device,))
    stale = conn.execute("SELECT device_id FROM voice_action_domains WHERE device_id<>? ORDER BY changed_at DESC LIMIT -1 OFFSET 15", (device,)).fetchall()
    for row in stale:
        for table in ("todo_undo_rows", "todo_undo_targets", "todo_undo_meta", "alarm_undo", "voice_action_domains"):
            conn.execute(f"DELETE FROM {table} WHERE device_id=?", (row[0],))
    conn.execute("DELETE FROM voice_action_domains WHERE device_id<>? AND device_id IN (SELECT device_id FROM voice_action_domains ORDER BY changed_at DESC LIMIT -1 OFFSET 15)", (device,))
    conn.execute("INSERT OR REPLACE INTO voice_action_domains VALUES(?,?,?)", (device, domain, time.time()))

def undo_allowed(conn, device: str, domain: str) -> bool:
    row = conn.execute("SELECT domain FROM voice_action_domains WHERE device_id=?", (device,)).fetchone()
    return row is None or row[0] == domain
