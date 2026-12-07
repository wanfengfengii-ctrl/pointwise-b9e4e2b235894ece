import argparse
from http.server import ThreadingHTTPServer

from dial.http_api import TourRequestHandler, initialize_service


class ReadyHandler(TourRequestHandler):
    def do_GET(self):
        if self.path == "/ready":
            self._json(200, {"ready": True})
        else:
            self._json(404, {"error": "not_found", "message": "unknown route"})


def api_server(service, host, port):
    if host != "127.0.0.1":
        raise ValueError("host must be 127.0.0.1")
    server = ThreadingHTTPServer((host, port), ReadyHandler)
    server.service = service
    return server


def main():
    parser = argparse.ArgumentParser(description="Yuqiao telephone tour HTTP service")
    parser.add_argument("--host", default="127.0.0.1", choices=("127.0.0.1",))
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data-dir", default=".pointwise-data")
    parser.add_argument("--allow-drill", action="store_true")
    args = parser.parse_args()
    service = initialize_service(args.data_dir, allow_drill=args.allow_drill)
    with api_server(service, args.host, args.port) as server:
        print(f"Listening on http://{args.host}:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == "__main__":
    main()
