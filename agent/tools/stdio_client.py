"""Launch a local native STDIO child; send JSON-RPC without console quoting."""

import json
import queue
import subprocess
import threading

from host_platform import engine_binary, process_backend
from owned_process import OwnedProcess
from paths import NATIVE_PROJECT, ensure_native_cache
from runtime_projects import ARTIFACTS


class StdioClient:
    def __init__(self, label="stdio"):
        process_backend()
        ensure_native_cache()
        actual = engine_binary("service")
        (ARTIFACTS).mkdir(exist_ok=True)
        self.log = (ARTIFACTS / f"{label}.stderr.log").open("wb")
        try:
            self.owner = OwnedProcess(
                [
                    str(actual),
                    "--quiet",
                    "--headless",
                    "--path",
                    str(NATIVE_PROJECT),
                    "--main-loop",
                    "AgentMainLoop",
                    "--",
                    "--transport",
                    "stdio",
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=self.log,
            )
        except BaseException:
            self.log.close()
            raise
        self.process = self.owner.process
        self.lines = queue.Queue()
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        for line in self.process.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def send(self, value):
        self.raw((json.dumps(value, ensure_ascii=False) + "\n").encode())

    def raw(self, value):
        self.process.stdin.write(value)
        self.process.stdin.flush()

    def read(self, timeout=5):
        line = self.lines.get(timeout=timeout)
        assert line is not None, "STDIO process closed without the expected response; inspect stderr log"
        return json.loads(line)

    def call(self, method, request_id=1, **extra):
        self.send(dict(jsonrpc="2.0", id=request_id, method=method, **extra))
        value = self.read()
        assert value["id"] == request_id and value["jsonrpc"] == "2.0", value
        return value

    def close(self):
        self.owner.close()
        if not self.process.stdin.closed:
            try:
                self.process.stdin.close()
            except BrokenPipeError:
                pass
        self.reader.join(timeout=5)
        self.process.stdout.close()
        self.log.close()


if __name__ == "__main__":
    client = StdioClient("stdio-example")
    try:
        for method in ["engine.info", "engine.capabilities", "server.shutdown"]:
            print(json.dumps(client.call(method), ensure_ascii=False, indent=2))
        assert client.process.wait(timeout=5) == 0
    finally:
        client.close()
