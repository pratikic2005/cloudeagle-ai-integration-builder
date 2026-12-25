"""Runs ONE generated connector against the mock transport. Executed as `python -I harness_runner.py` in a
separate process: network is disabled before the generated module is imported, and only raw facts are
printed (checks are computed by the parent process, builder/harness.py).

Input (stdin JSON): connector_path, mock_path, fixture, scenario, credential_scopes, secret_ref, datasets, window.
"""
import importlib.util
import json
import logging
import socket
import sys


def _blocked(*_a, **_k):
    raise RuntimeError("network access is disabled in the test harness")


# Block name resolution and outbound connects at the lowest Python level, keeping socket classes intact so
# stdlib modules (ssl, http.client) still import. Defence in depth: the client is also given a mock transport.
socket.socket.connect = _blocked  # type: ignore[method-assign]
socket.socket.connect_ex = _blocked  # type: ignore[method-assign]
socket.create_connection = _blocked  # type: ignore[assignment]
socket.getaddrinfo = _blocked  # type: ignore[assignment]


def _load(path: str, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod  # dataclasses look the module up while the class body executes
    spec.loader.exec_module(mod)
    return mod


class _ListHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, record):
        self.lines.append(f"{record.levelname} {record.getMessage()}")


def main() -> None:
    cfg = json.load(sys.stdin)
    host = cfg["fixture"]["base_url"].split("://", 1)[1].split("/", 1)[0]
    try:
        socket.create_connection((host, 443))
        network_blocked = False
    except RuntimeError:
        network_blocked = True

    mock = _load(cfg["mock_path"], "mock_transport")
    connector = _load(cfg["connector_path"], "generated_connector")
    fixture = cfg["fixture"]
    transport = mock.MockTransport(fixture, cfg["scenario"], cfg["credential_scopes"])

    class Secrets:
        resolved = []

        def resolve(self, ref):
            self.resolved.append(ref)
            if ref != cfg["secret_ref"]:
                raise connector.ConnectorError("auth_config", f"unknown secret reference {ref}")
            return fixture["synthetic_token"]

    handler = _ListHandler()
    logger = logging.getLogger("harness.connector")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    logger.addHandler(handler)
    waits = []
    secrets = Secrets()
    client = connector.Client(transport, secrets, sleep=waits.append, logger=logger)
    result = connector.run(client, cfg["datasets"], window_start=cfg["window"]["start"], window_end=cfg["window"]["end"])
    json.dump({"network_blocked": network_blocked, "result": result, "requests": transport.requests,
               "logs": handler.lines, "waits": waits, "secret_refs_resolved": sorted(set(secrets.resolved)),
               "connector_limits": {"MAX_RETRIES": connector.MAX_RETRIES, "MAX_PAGES": connector.MAX_PAGES},
               "declared_scopes": connector.REQUIRED_SCOPES},
              sys.stdout)


if __name__ == "__main__":
    main()
