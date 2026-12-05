"""Add the local MCP bridge to a Dafeiyu Terra production session."""

import shutil
from pathlib import Path


def with_singing(base, config):
    config = Path(config).resolve()
    server = Path(__file__).with_name("mcp.mjs")

    class SingingTerra(base):
        def rpc(self, method, params):
            if method in ("thread/start", "thread/resume") and config.is_file():
                servers = params["config"]["mcp_servers"]
                servers["dafeiyu_singing"] = {
                    "enabled": True,
                    "command": shutil.which("node"),
                    "args": [str(server), str(config)],
                    "enabled_tools": [
                        "singing_" + k
                        for k in ("catalog", "preview", "full", "status", "resume", "repair")
                    ],
                    "tools": {
                        "singing_" + k: {"approval_mode": "approve"}
                        for k in ("catalog", "preview", "full", "status", "resume", "repair")
                    },
                    "startup_timeout_sec": 30,
                    "tool_timeout_sec": 180,
                }
            return super().rpc(method, params)

    return SingingTerra
