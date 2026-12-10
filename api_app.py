import os
import socket
import sys
from pathlib import Path

from decouple import config

project_root = Path(__file__).resolve().parent
for package_root in (project_root / "libs" / "ktem", project_root / "libs" / "kotaemon"):
    if str(package_root) not in sys.path:
        sys.path.insert(0, str(package_root))

os.environ.setdefault("GRADIO_ANALYTICS_ENABLED", "False")
api_data_path = config(
    "KH_API_APP_DATA_PATH",
    default=str(project_root / "ktem_app_data" / "react"),
)
os.environ.setdefault("KH_APP_DATA_PATH", api_data_path)
os.environ.setdefault(
    "THEFLOW_TEMP_PATH",
    str(Path(os.environ["KH_APP_DATA_PATH"]) / "flow_tmp"),
)
from ktem.api.app import app

if __name__ == "__main__":
    import uvicorn

    host = config("KH_API_HOST", default="0.0.0.0")
    port = config("KH_API_PORT", default=8000, cast=int)

    class AddressReportingServer(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            if not self.started:
                return

            print(f"本机访问地址: http://127.0.0.1:{port}", flush=True)
            if host in {"0.0.0.0", "::"}:
                addresses = sorted(
                    {
                        item[4][0]
                        for item in socket.getaddrinfo(
                            socket.gethostname(), None, socket.AF_INET
                        )
                        if not item[4][0].startswith("127.")
                        and not item[4][0].startswith("169.254.")
                    }
                )
                for address in addresses:
                    print(f"局域网访问地址: http://{address}:{port}", flush=True)

    server = AddressReportingServer(
        uvicorn.Config(app, host=host, port=port)
    )
    server.run()

__all__ = ["app"]
