from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from . import tools_read, tools_write
from .client import VCenterClient
from .config import load_config

cfg = load_config()
client = VCenterClient(cfg)

# 允許反向代理(nginx)以容器名/網域連入;保留 localhost 以利本機測試。
_allowed = cfg.allowed_hosts + ["127.0.0.1:*", "localhost:*", "[::1]:*"]
_security = TransportSecuritySettings(
    enable_dns_rebinding_protection=True,
    allowed_hosts=_allowed,
    allowed_origins=[f"http://{h}" for h in _allowed] + [f"https://{h}" for h in _allowed],
)

mcp = FastMCP(
    "vcenter",
    stateless_http=True,
    json_response=True,
    transport_security=_security,
)
mcp.settings.host = cfg.host
mcp.settings.port = cfg.port

tools_read.register(mcp, client)
if cfg.enable_write:
    tools_write.register(mcp, client)


def main() -> None:
    mcp.run(transport="streamable-http")


if __name__ == "__main__":
    main()
