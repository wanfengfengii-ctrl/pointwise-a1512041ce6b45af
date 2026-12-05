import json
import unittest
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException, RemoteDisconnected
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock, Thread

from tests.dual_bench import ALPHA, BETA, FlowCase, cell

STAY = "stay-panel"
HOP_HEADERS = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
               "te", "trailer", "transfer-encoding", "upgrade", "host", "content-length"}


@dataclass(frozen=True)
class Exchange:
    method: str
    path: str
    headers: tuple
    body: bytes | None
    status: int
    reply: bytes


class ReplyRelay:
    """Forward requests to one local peer and optionally suppress a completed reply."""

    def __init__(self, target):
        if target[0] != "127.0.0.1":
            raise ValueError("Use a loopback peer")
        self.target = target
        self._lock = Lock()
        self._exchanges = []
        self._skip = None

    def drop_reply(self, number):
        with self._lock:
            if number <= len(self._exchanges):
                raise ValueError("The reply has already arrived")
            self._skip = number

    def exchanges(self):
        with self._lock:
            return tuple(self._exchanges)

    def __enter__(self):
        relay = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                relay._forward(self)

            def do_POST(self):
                relay._forward(self)

            def log_message(self, format, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = self.server.server_address
        self.url = f"http://{self.address[0]}:{self.address[1]}"
        self.thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02})
        try:
            self.thread.start()
        except BaseException:
            self.server.server_close()
            raise
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()

    def _forward(self, incoming):
        size = int(incoming.headers.get("Content-Length", 0))
        body = incoming.rfile.read(size) if size else None
        headers = {k: v for k, v in incoming.headers.items() if k.lower() not in HOP_HEADERS}
        connection = HTTPConnection(*self.target, timeout=5)
        try:
            connection.request(incoming.command, incoming.path, body=body, headers=headers)
            response = connection.getresponse()
            payload = response.read()
        except (OSError, HTTPException):
            incoming.send_error(502, "Peer unavailable")
            return
        finally:
            connection.close()

        with self._lock:
            self._exchanges.append(Exchange(incoming.command, incoming.path, tuple(headers.items()),
                                            body, response.status, payload))
            drop = len(self._exchanges) == self._skip
        if drop:
            incoming.close_connection = True
            return
        incoming.send_response(response.status)
        for name, value in response.getheaders():
            if name.lower() not in HOP_HEADERS | {"date", "server"}:
                incoming.send_header(name, value)
        incoming.send_header("Content-Length", str(len(payload)))
        incoming.end_headers()
        incoming.wfile.write(payload)


def prepare_plates(case):
    case.benches.open_piece(STAY)
    retained = case.stroke(ALPHA, STAY)
    bottom = case.stroke()
    top = case.stroke(layer="finish", color="yellow")
    confirmed = case.proof()
    cue = {"stay_piece_id": STAY, "stay_cell": [0, 0], "travel_cell": [0, 0], "color": "blue"}
    return cue, retained, bottom, top, confirmed


class OrdinaryCueControl(FlowCase):
    def test_plain_install_keeps_ordinary_clear_and_originals(self):
        _, retained, bottom, top, confirmed = prepare_plates(self)
        released = self.dispatch(confirmed)
        self.assertEqual(released["dispatch"]["format"], 1)
        self.assertEqual(self.proof(ALPHA, STAY)["cells"][0], cell(0, 0, "blue", retained["mark_id"]))
        install = self.install_body(released)
        addr = self.benches.servers[BETA][0].server_address
        with ReplyRelay(addr) as relay:
            relay.drop_reply(1)
            connection = HTTPConnection(*relay.address, timeout=5)
            try:
                connection.request("POST", "/benches/beta/installations", json.dumps(install),
                                   headers={"Content-Type": "application/json"})
                with self.assertRaises(RemoteDisconnected):
                    connection.getresponse()
            finally:
                connection.close()
            (exchange,) = relay.exchanges()
            self.assertEqual(exchange.status, 201)
        receipt = json.loads(exchange.reply)
        self.assertEqual(self.install_lookup(released), receipt)
        self.assertEqual(self.proof(BETA)["cells"][0], cell(0, 0, "yellow", top["mark_id"]))
        self.benches.stop(ALPHA)
        cleared = self.stroke(BETA, layer="finish", color=None)
        self.benches.reopen(BETA)
        self.assertEqual(self.post(BETA, "/benches/beta/installations", install), receipt)
        self.assertEqual(self.piece(BETA)["version"], cleared["version"])
        visible = self.proof(BETA)["cells"][0]
        self.assertEqual(visible, cell(0, 0, "blue", bottom["mark_id"]))
        proof_id = confirmed["proof_id"]
        original = self.get(BETA, f"/proofs/{proof_id}")
        self.assertEqual(original, confirmed)
        print(json.dumps({"dispatch_id": released["dispatch_id"], "first_installation": receipt,
                          "visible_after_clear": visible}, ensure_ascii=False, sort_keys=True), flush=True)


if __name__ == "__main__":
    # The ordinary release control above stays the baseline workday. The pairing/handover
    # acceptance suite lives in tests.test_cue_handover (also collected by check_project);
    # import it here so `python3 -B -m tests.cue_workday` runs the complete cue workday.
    from tests.test_cue_handover import (
        CueLostReplyRelayTests,
        CuePairContractTests,
        CueWorkdayFlowTests,
    )

    unittest.main()
