import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    bases: dict[str, str]
    user: str
    password: str
    enable_write: bool
    host: str
    port: int
    allowed_hosts: list[str]


def load_config() -> Config:
    # 反向代理(nginx)會以容器名/網域連入,需列入 allowed_hosts 才不會被
    # MCP 的 DNS-rebinding 防護擋下(回 421)。逗號分隔,預設含容器名與 apigw 網域。
    raw_hosts = os.environ.get(
        "MCP_ALLOWED_HOSTS",
        "vcenter-mcp:8000,vcenter-mcp,apigw.example.com",
    )
    return Config(
        bases={
            "dcs": os.environ["VCENTER_DCS_BASE"],
            "foreman": os.environ["VCENTER_FOREMAN_BASE"],
        },
        user=os.environ["VCENTER_USER"],
        password=os.environ["VCENTER_PASSWORD"],
        enable_write=os.environ.get("VCENTER_ENABLE_WRITE", "false").lower() == "true",
        host=os.environ.get("MCP_HOST", "0.0.0.0"),
        port=int(os.environ.get("MCP_PORT", "8000")),
        allowed_hosts=[h.strip() for h in raw_hosts.split(",") if h.strip()],
    )
