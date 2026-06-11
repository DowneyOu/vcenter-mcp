import time

import httpx

from .config import Config

# vCenter session token 預設 30 分鐘過期;留 buffer 提早重取。
TOKEN_TTL_SECONDS = 30 * 60
TOKEN_REFRESH_BUFFER = 60


class VCenterClient:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        # verify=False 對應原 skill 的 curl -sk(reverse proxy 用自簽憑證)
        self._http = httpx.AsyncClient(verify=False, timeout=30.0)
        self._tokens: dict[str, tuple[str, float]] = {}

    def _base(self, target: str) -> str:
        try:
            return self.cfg.bases[target]
        except KeyError:
            raise ValueError(f"unknown target '{target}', expected one of {list(self.cfg.bases)}")

    async def _token(self, target: str) -> str:
        cached = self._tokens.get(target)
        if cached and cached[1] > time.time() + TOKEN_REFRESH_BUFFER:
            return cached[0]
        r = await self._http.post(
            f"{self._base(target)}/api/session",
            auth=(self.cfg.user, self.cfg.password),
            headers={"Content-Type": "application/json"},
        )
        r.raise_for_status()
        token = r.json()
        self._tokens[target] = (token, time.time() + TOKEN_TTL_SECONDS)
        return token

    async def request(self, target: str, method: str, path: str, **kwargs):
        base = self._base(target)
        token = await self._token(target)
        r = await self._http.request(
            method, f"{base}{path}",
            headers={"vmware-api-session-id": token}, **kwargs,
        )
        if r.status_code == 401:
            self._tokens.pop(target, None)
            token = await self._token(target)
            r = await self._http.request(
                method, f"{base}{path}",
                headers={"vmware-api-session-id": token}, **kwargs,
            )
        r.raise_for_status()
        return r.json() if r.content else None

    async def aclose(self) -> None:
        await self._http.aclose()
