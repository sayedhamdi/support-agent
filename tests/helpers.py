"""Starts the real, unmodified server.py for tests."""
import json
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Runs server.py as it is, minus one thing: Python's HTTP server looks up its own host name when it starts,
# and that DNS lookup can take many seconds on some Macs. The tests start about 80 servers.
WITHOUT_LOOKUP = ("import runpy, socket, sys; socket.getfqdn = lambda name='': name; "
                  "sys.argv.pop(0); runpy.run_path(sys.argv[0], run_name='__main__')")


class Server:
    def __init__(self, folder, data=ROOT / "data", faults=False, seed=1):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.url, self.ledger_file = f"http://127.0.0.1:{port}", Path(folder) / "ledger.jsonl"
        self.command = [sys.executable, "-c", WITHOUT_LOOKUP, str(ROOT / "server.py"), "--data", str(data), "--port", str(port),
                   "--ledger", str(self.ledger_file), "--seed", str(seed)] + (["--faults"] if faults else [])
        self.start("--reset")

    def start(self, *extra):
        """Without --reset the server rebuilds its state from the ledger, as after a restart."""
        self.process = subprocess.Popen(self.command + list(extra), stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL)  # it complains whenever a test kills the agent
        for _ in range(200):
            try:
                urllib.request.urlopen(self.url + "/health", timeout=5).read()
                return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError("server.py did not start")

    def ledger(self):
        if not self.ledger_file.exists():
            return []
        return [json.loads(line) for line in self.ledger_file.read_text(encoding="utf-8").splitlines()]

    def stop(self):
        self.process.kill()
        self.process.wait()


class ServerCase:
    """Mixin for unittest: self.folder is a fresh folder, self.serve() starts a server in it."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def serve(self, **options):
        server = Server(self.folder, **options)
        self.addCleanup(server.stop)
        return server
