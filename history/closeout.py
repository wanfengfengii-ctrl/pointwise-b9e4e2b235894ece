from sqlite3 import Connection

from dial.sessions import seal_call
from history.playback_log import collect_playback_log, freeze_playback_log
from history.receipts import CloseReceipt, read_close_receipt, save_close_receipt


def close_call(db: Connection, call_id: str, tick: int) -> CloseReceipt:
    existing = read_close_receipt(db, call_id)
    if existing is not None:
        return existing
    call = seal_call(db, call_id, tick)
    entries = collect_playback_log(db, call_id)
    receipt = save_close_receipt(db, CloseReceipt(call_id, call.closed_tick, len(entries)))
    freeze_playback_log(db, call_id, entries)
    return receipt
