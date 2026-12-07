import argparse
from contextlib import closing, contextmanager
from http.client import HTTPConnection
import json
from tempfile import TemporaryDirectory
from threading import Thread

from serve_api import api_server, initialize_service

FROM = "version:west"
TO = "version:east"
OLD = {"2": "rec:A", "23": "rec:B", "6": "rec:A", "63": "rec:B"}
NEW = {"2": "rec:A", "24": "rec:B", "6": "rec:C", "64": "rec:B"}
BRIDGE = {"operation_id": "swap", "from_version": FROM, "to_version": TO}


def check(actual, expected):
    if actual != expected:
        raise AssertionError(f"expected {expected!r}, got {actual!r}")


@contextmanager
def running(directory):
    service = initialize_service(directory, allow_drill=True)
    with api_server(service, "127.0.0.1", 0) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()

        def send(route, *, status=200, **body):
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as conn:
                if route == "ready":
                    conn.request("GET", "/ready")
                else:
                    conn.request("POST", f"/{route}", json.dumps(body), {"Content-Type": "application/json"})
                with conn.getresponse() as response:
                    payload = json.load(response)
                    if isinstance(status, tuple):
                        if response.status not in status:
                            raise AssertionError(f"{route}: expected one of {status}, got {response.status}")
                        return response.status, payload
                    check((route, response.status), (route, status))
                    return payload

        try:
            check(send("ready"), {"ready": True})
            yield send
        finally:
            server.shutdown()
            thread.join()


def activate(send, operation_id, proof_id, **parameters):
    return send("activate", operation_id=operation_id, line_id="museum", proof_id=proof_id, **parameters)


def open_call(send, call_id):
    send("open_call", call_id=call_id, line_id="museum")


def press(send, call_id, operation_id, digit, **parameters):
    return send("digit", call_id=call_id, operation_id=operation_id, digit=digit, **parameters)


def prepare(send, old=OLD, new=NEW):
    for proof_id, table in (("west", old), ("east", new)):
        send("proof_table", proof_id=proof_id, entries=[list(item) for item in table.items()])
    check(activate(send, "opening", "west")["version"], FROM)


def swap(send, transport="normal", **parameters):
    return activate(send, "swap", "east", transport=transport, **parameters)


def playbacks(send, call_id):
    return send("playback", call_id=call_id)["playback"]


def verify_origin(send, playback, selection_id, basis, rec, tick):
    check(playback["bridge"], {**BRIDGE, "basis": basis})
    check((playback["selection_id"], playback["version"], playback["recording_version"], playback["tick"], playback["sequence"]),
          (selection_id, None if basis == "joint" else TO, rec, tick, 1))
    original = send("recording", version=rec)
    check((playback["asset_id"], playback["digest"]), (original["asset_id"], original["digest"]))


def baseline(directory):
    with running(directory) as send:
        prepare(send)
        check(swap(send, "hold_unknown")["state"], "pending")
        open_call(send, "held")
        first = press(send, "held", "first", "2", tick=10)
        check((first["state"], first["selection"], first["playback"]), ("pending", None, None))
        check(send("clock", tick=12)["settled"], [])
        check(playbacks(send, "held"), [])
        check(swap(send, "lose_reply")["state"], "pending")
    with running(directory) as send:
        receipt = send("status", operation_id="swap")
        check((receipt["state"], receipt["version"], receipt["applied_tick"]), ("active", TO, 12))
        open_call(send, "new")
        press(send, "new", "first", "2")
        new_play = press(send, "new", "tail", "4")["playback"]
        check((new_play["version"], new_play["recording_version"]), (TO, "rec:B"))
        send("close_call", call_id="held")
        check(send("history_query", call_id="held")["playback"], [])
    return {"held_key": first["state"], "cutover": receipt, "new_playback": new_play}


def joint_timeout(directory):
    with running(directory) as send:
        prepare(send)
        for call_id in ("ordinary", "joint", "divergent"):
            open_call(send, call_id)
        press(send, "ordinary", "first", "2", tick=9)
        check(swap(send, "hold_unknown", bridge_from_version=FROM)["state"], "pending")
        first = press(send, "joint", "first", "2", tick=10)
        selection = first["selection"]
        selection_id = selection["selection_id"]
        check((first["state"], first["playback"], selection["first_tick"], selection["deadline"], selection["version"], selection["bridge"]),
              ("waiting", None, 10, 12, None, BRIDGE))
        check(press(send, "ordinary", "tail", "3")["playback"]["version"], FROM)
        different = press(send, "divergent", "first", "6")["selection"]["selection_id"]
        press(send, "joint", "rejected", "4", tick=11, status=422)
        check(send("selection", call_id="joint", selection_id=selection_id)["selection"], selection)
    with running(directory) as send:
        check(press(send, "joint", "first", "2", tick=11)["selection"], selection)
        press(send, "joint", "first", "3", status=422)
        check(press(send, "joint", "at-deadline", "9", tick=12)["state"], "unselected")
        result = send("selection", call_id="divergent", selection_id=different)
        check((result["state"], result["resolved_tick"], result["playback"]), ("unselected", 12, None))
        playback, = playbacks(send, "joint")
        verify_origin(send, playback, selection_id, "joint", "rec:A", 12)
        send("close_call", call_id="joint")
        check(send("history_query", call_id="joint")["playback"], [playback])
    return playback


def crossing(directory):
    with running(directory) as send:
        prepare(send)
        activate(send, "wrong-source", "east", transport="hold", bridge_from_version=TO, status=422)
        check(swap(send, "hold", bridge_from_version=FROM)["state"], "pending")
        swap(send, "hold", bridge_from_version=TO, status=422)
        open_call(send, "crossing")
        original = press(send, "crossing", "first", "2", tick=10)["selection"]
        press(send, "crossing", "tail", "4", tick=11, status=422)
        send("clock", tick=11)
        check(swap(send, "lose_reply", bridge_from_version=FROM)["state"], "pending")
        check(send("status", operation_id="swap", probe="blocked")["state"], "pending")
    with running(directory) as send:
        check(send("status", operation_id="swap", probe="blocked")["state"], "pending")
        tail_status, _ = press(send, "crossing", "tail", "4", tick=11, status=(200, 422))
        open_call(send, "after")
        press(send, "after", "first", "2")
        ordinary = press(send, "after", "tail", "4")["playback"]
        check((ordinary["version"], ordinary["recording_version"], ordinary.get("bridge")), (TO, "rec:B", None))
        receipt = send("status", operation_id="swap")
        check((receipt["state"], receipt["version"], receipt["applied_tick"], receipt["bridge"]),
              ("active", TO, 11, BRIDGE))
        policy = receipt["bridge_policy"]
        check(policy in ("joint", "target"), True)
        check(tail_status, 422 if policy == "joint" else 200)
        check(activate(send, "same-edition-again", "east")["version"], TO)
        send("clock", tick=12)
        resumed = press(send, "crossing", "first", "2", tick=13)["selection"]
        check((resumed["selection_id"], resumed["first_tick"], resumed["deadline"]),
              (original["selection_id"], 10, 12))
        send("clock", tick=12)
        playback, = playbacks(send, "crossing")
        expected = ("rec:A", 12) if policy == "joint" else ("rec:B", 11)
        verify_origin(send, playback, original["selection_id"], policy, *expected)
        check(swap(send, bridge_from_version=FROM), receipt)
        send("close_call", call_id="crossing")
    with running(directory) as send:
        check(send("history_query", call_id="crossing")["playback"], [playback])
    return {"cutover": receipt, "playback": playback}


def disagreement(directory):
    with running(directory) as send:
        original = send("recording", version="rec:A")
        send("intake", recording_id="copy", title=original["title"], asset_id=original["asset_id"], content=original["content"])
        prepare(send, {"2": "rec:A", "5": "rec:A"}, {"2": "rec:A", "24": "rec:B", "5": "rec:copy"})
        swap(send, "hold_unknown", bridge_from_version=FROM)
        open_call(send, "retry")
        for operation, digit in (("timing", "2"), ("origin", "5")):
            result = press(send, "retry", operation, digit, tick=10)
            check((result["state"], result["selection"], result["playback"]), ("pending", None, None))
        check(playbacks(send, "retry"), [])
        send("clock", tick=12)
        swap(send, bridge_from_version=FROM)
        result = press(send, "retry", "timing", "2")["selection"]
        check((result["version"], result["first_tick"], result["deadline"]), (TO, 12, 14))
    return result


def main():
    parser = argparse.ArgumentParser(description="Run the tour requests over loopback HTTP")
    parser.add_argument("mode", choices=("baseline", "bridge"))
    args = parser.parse_args()
    cases = (baseline,) if args.mode == "baseline" else (joint_timeout, crossing, disagreement)
    for case in cases:
        with TemporaryDirectory(prefix="yuqiao-bridge-") as directory:
            result = case(directory)
        print(json.dumps({"scenario": case.__name__, "result": result}, ensure_ascii=False))


if __name__ == "__main__":
    main()
