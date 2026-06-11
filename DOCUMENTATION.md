# vCenter MCP Server — 完整文件

透過 reverse proxy（`apigw`）操作 VMware vCenter 8.0 REST API 的 **MCP（Model Context Protocol）server**。
讓 Claude Code / Claude Desktop 等 MCP client 能用結構化 tool 查詢與（選用）操作兩座 vCenter，
而不需自己拼 `curl`、管 session token。

- **語言/框架**：Python 3.12 + `mcp`（FastMCP）+ `httpx`
- **傳輸**：streamable-HTTP（stateless）
- **部署**：Docker，跑在 `apigw` 上，藏在既有 nginx 後面，由 nginx 加 basic auth 反向代理
- **管轄對象**：兩座 vCenter（DCS / Foreman）

---

## 目錄

1. [背景與動機](#背景與動機)
2. [整體架構](#整體架構)
3. [專案結構](#專案結構)
4. [Tool 清單](#tool-清單read--write)
5. [設定（環境變數）](#設定環境變數)
6. [部署（apigw）](#部署apigw)
7. [與 nginx 的整合](#與-nginx-的整合)
8. [Client 接法（Claude Code）](#client-接法claude-code)
9. [安全模型](#安全模型)
10. [維運與疑難排解](#維運與疑難排解)
11. [本機開發](#本機開發)
12. [已知限制](#已知限制)
13. [部署過程踩過的坑](#部署過程踩過的坑開發筆記)

---

## 背景與動機

原本查 vCenter 是靠一份 **skill**（Markdown 指示），由 LLM 每次自己拼 `curl`、自己取 session token、自己解析 JSON。
這種做法：

- 密碼可能落在指令/文件裡
- LLM 可能拼錯參數、忘記 token 過期重取
- 無型別保證、無錯誤處理、無狀態

把它升級成 **MCP server** 後，這些邏輯（token 快取/重取、錯誤處理、JSON 解析、參數型別）全部移進 server code，
LLM 只發結構化 tool 呼叫。Skill 與 MCP 兩者可並存：MCP 管「能做什麼」（能力層），skill 管「何時怎麼組合」（編排層）。

---

## 整體架構

```
┌──────────────┐   HTTPS + Basic Auth      ┌───────────────────────── apigw ─────────────────────────┐
│ MCP Client   │  (正式憑證（受信任公開 CA）)        │                                                                 │
│ (Claude Code │ ────────────────────────► │  nginx (vcenter-proxy 容器)  :443                               │
│  / Desktop)  │   POST /mcp               │    location = /mcp  → basic auth → proxy_pass                   │
└──────────────┘                           │            │                                                    │
                                           │            ▼ (docker network: vcenter-proxy_default)             │
                                           │   vcenter-mcp 容器  :8000 (僅內部 expose,不對外開 port)          │
                                           │            │                                                    │
                                           │            ├── /vcenter/  ─► DCS vCenter (dcs-vcenter)        │
                                           │            └── /foreman/  ─► Foreman vCenter (foreman-vcenter)          │
                                           │       (MCP 透過同一台 nginx 的既有 /vcenter /foreman 反代上游)    │
                                           └─────────────────────────────────────────────────────────────────┘
```

重點：

- **MCP 容器不對外開 port**，只 `expose: 8000` 在內部 docker network。對外存取一律經 nginx。
- nginx 同時還是兩座 vCenter 的 reverse proxy（`/vcenter`、`/foreman`），MCP 的上游就是打回這台 nginx。
- nginx 與 MCP 是**兩個獨立的 docker compose project**，互不干擾（見[與 nginx 的整合](#與-nginx-的整合)）。

### 兩座 vCenter

| target | vCenter | 版本 | Clusters | VMs（約） | 用途 |
|--------|---------|------|----------|-----------|------|
| `dcs` | dcs-vcenter.example.com | 8.0.x | N (DRS+HA) | ~N | shared infrastructure |
| `foreman` | foreman-vcenter.example.com | 8.0.x | N | ~N | Foreman/Puppet managed |

幾乎所有 tool 都有 `target` 參數（預設 `dcs`），切換成 `foreman` 即查另一座。

---

## 專案結構

```
vcenter-mcp/
├── Dockerfile               # python:3.12-slim;build 階段用 ARG 帶 proxy 抓 PyPI
├── docker-compose.yml       # 接 vcenter-proxy_default 外部網路,不對外開 port
├── pyproject.toml           # 套件定義(mcp, httpx)
├── .env.example             # 環境變數範本(只放假值!)
├── .gitignore               # 排除 .env / .DS_Store / venv 等
├── README.md                # 速覽版說明
├── DOCUMENTATION.md          # 本文件(完整版)
└── src/vcenter_mcp/
    ├── __init__.py
    ├── config.py            # 從環境變數載入設定(含 allowed_hosts)
    ├── client.py            # httpx 非同步 client + session token 快取/重取
    ├── server.py            # FastMCP 入口,註冊 tools,設定 transport security
    ├── tools_read.py        # 18 個唯讀 tool
    └── tools_write.py       # 3 個寫入 tool(預設不註冊)
```

### 模組職責

- **config.py** — `load_config()` 讀環境變數，回傳 frozen `Config`。重點欄位：
  `bases`（dcs/foreman 的 proxy base URL）、`user`/`password`、`enable_write`、`host`/`port`、`allowed_hosts`。
- **client.py** — `VCenterClient`：
  - `verify=False`（reverse proxy 上游用自簽，等同原 skill 的 `curl -sk`）
  - **token 快取**：每個 target 各存一份，TTL 30 分鐘、提早 60 秒重取
  - **401 自動重取**：收到 401 時清掉 token、重取一次再打
- **server.py** — 建 FastMCP（`stateless_http=True`，所以單次 HTTP 即可呼叫 tool，不必先 initialize），
  設定 DNS-rebinding 防護的 `allowed_hosts`/`allowed_origins`，註冊 read tools；`enable_write=true` 才註冊 write tools。

---

## Tool 清單（read / write）

依你的要求，tool 明確分成**唯讀（read-only / get 類）**與**需寫入權限（開關機 / 改 spec）**兩組。
write 組**預設不註冊**，要 `VCENTER_ENABLE_WRITE=true` 才會出現。

### Read tools（18 個，永遠可用）

| Tool | 說明 |
|------|------|
| `list_vms` | 列 VM，可過濾 clusters / power_states / datastores（逗號分隔多值） |
| `get_vm_detail` | 單台 VM 的 CPU/記憶體/磁碟/NIC + VMware Tools 狀態 |
| `get_vm_power` | VM 電源狀態 |
| `get_vm_guest` | Guest OS hostname/IP/NIC（需 Tools 運行中） |
| `list_clusters` | 列所有 cluster |
| `list_hosts` | 列 ESXi host（可 cluster 過濾），含 connection/power state |
| `list_datastores` | 列 datastore，**自動算使用率**（`used_pct`，>80% 標 `alert`） |
| `get_datastore_usage` | 單一 datastore 容量與使用率 |
| `list_networks` | 列 portgroup（可依型別過濾） |
| `list_resource_pools` | 列 resource pool |
| `list_datacenters` | 列 datacenter |
| `list_folders` | 列 folder（可依型別過濾） |
| `list_tags` | 列所有 tag |
| `get_object_tags` | 查某物件（VM/cluster/host/datastore）掛了哪些 tag |
| `get_appliance_health` | vCenter appliance 系統 + 儲存健康 |
| `get_vcenter_version` | vCenter 版本（也可當連線 health check） |
| `get_resource_summary` | **彙總**：host 數、VM 開/關機數、datastore 總容量與使用率 |
| `get_vms_high_usage` | 找高配 VM（CPU ≥ min_cpu 或 RAM ≥ min_memory_gb） |

### Write tools（3 個，`VCENTER_ENABLE_WRITE=true` 才註冊）

| Tool | 說明 |
|------|------|
| `vm_power_action` | VM 電源操作（start/stop/reset/suspend） |
| `update_vm_cpu` | 改 vCPU 核心數 |
| `update_vm_memory` | 改記憶體（MiB） |

**所有 write tool 都有 `confirm` 雙重保護**：

- `confirm=false`（預設）：只回 **dry-run** —— 顯示「現況 → 預計變更」，**不實際執行**。
  改 CPU/記憶體時若 VM 開機且未啟用 hot-add，dry-run 會額外**警告需先關機**。
- `confirm=true`：才真正送出變更。

這讓「LLM 不小心呼叫到 write tool」最多只會得到一份計畫，不會誤動到 production VM。

---

## 設定（環境變數）

複製 `.env.example` 為 `.env` 並填入真實值（`.env` 已被 `.gitignore`，不會進 git）。

| 變數 | 必填 | 說明 |
|------|:----:|------|
| `VCENTER_DCS_BASE` | ✓ | DCS vCenter 的 proxy base URL |
| `VCENTER_FOREMAN_BASE` | ✓ | Foreman vCenter 的 proxy base URL |
| `VCENTER_USER` | ✓ | vSphere 帳號（如 `xxx@vsphere.local`） |
| `VCENTER_PASSWORD` | ✓ | 密碼。**含 `$` 時，在 docker compose 的 `env_file` 內要跳脫成 `$$`** |
| `VCENTER_ENABLE_WRITE` | | `true` 才註冊 write tools（預設 `false`） |
| `MCP_HOST` / `MCP_PORT` | | 監聽位址（預設 `0.0.0.0:8000`） |
| `MCP_ALLOWED_HOSTS` | | 允許連入的 Host（反代用容器名/網域連入時需列入，否則 421，見排錯） |
| `BUILD_HTTP_PROXY` 等 | | **僅 build 階段**：封閉內網抓 PyPI 用，不進 repo（見部署） |

> ⚠️ **`.env.example` 只能放假值。** 範本檔會進 git，絕不可把真實密碼當「範例」寫進去。

---

## 部署（apigw）

部署位置：`apigw` 的 `/opt/vcenter-mcp/`。

> **apigw 是封閉內網主機** —— 連不到 Docker Hub / PyPI 公網。
> - base image：靠 docker daemon 既有 proxy 設定（`/etc/systemd/system/docker.service.d/http-proxy.conf`）自動走 proxy pull。
> - build 階段裝 PyPI 套件：靠 `BUILD_HTTP_PROXY` 等 build args 帶 proxy（位址問網管，**不寫死進 repo**）。

```bash
# 1. 取得程式碼到 /opt/vcenter-mcp/(rsync 或 git clone)

# 2. 設定環境
cp .env.example .env
# 編輯 .env:填 VCENTER_PASSWORD(含 $ 寫成 $$)

# 3. 封閉環境 build 前設定內部 proxy
export BUILD_HTTP_PROXY=http://<proxy-host>:<port>
export BUILD_HTTPS_PROXY=http://<proxy-host>:<port>

# 4. build + 啟動
docker compose up -d --build
docker compose logs -f
```

啟動成功的日誌會看到 `Uvicorn running on http://0.0.0.0:8000`。

---

## 與 nginx 的整合

### 為什麼互不干擾

MCP（project `vcenter-mcp`）與 nginx（project `vcenter-proxy`）是**兩個獨立的 compose project**，
docker compose 以 **project label** 隔離各自的容器。所以：

- 在 `/opt/vcenter-proxy` 下 `docker compose up -d` **只會動 nginx**，compose 不會碰、也不會發現 MCP 容器（已實測：只報 `vcenter-proxy Running`）。
- 在 `/opt/vcenter-mcp` 下 `docker compose up -d` **只會動 MCP**。
- 兩者唯一交集是 nginx 設定檔裡的 `location = /mcp`（轉發到 MCP 容器）—— 那是設定內容，不是 compose 管理對象。

### MCP 如何接上 nginx 網路

`docker-compose.yml` 用 external network 接上 nginx 既有網路，nginx 才能用容器名連到 MCP：

```yaml
networks:
  proxy:
    external: true
    name: vcenter-proxy_default
```

### nginx 端設定

- 設定檔：`/opt/vcenter-proxy/nginx/conf.d/vcenter.conf` 內新增 `location = /mcp`（**精確比對**，避免與 app 路徑互相 redirect）。
- basic auth 密碼檔：`/opt/vcenter-proxy/nginx/conf.d/.htpasswd-mcp`（帳號 `mcp`）。
  - 因 nginx 只 `include *.conf`，`.htpasswd-mcp` 不會被誤當設定載入。
- 關鍵指令：`proxy_pass http://vcenter-mcp:8000/mcp;`、`proxy_buffering off`（streamable-HTTP/SSE）、
  `proxy_redirect ~^http://...$  https://$host/...`（把 app 內部回的 307/301 改寫成對外 https）。

改完設定後**只 reload，不重啟容器**：

```bash
docker exec vcenter-proxy nginx -t       # 先測語法
docker exec vcenter-proxy nginx -s reload
```

---

## Client 接法（Claude Code）

因為 apigw 已換上 **正式憑證（受信任公開 CA）**（公開受信任 CA），client 端不需要任何自簽憑證信任設定。

### 用 CLI 加入（建議）

```bash
claude mcp add vcenter https://apigw.example.com/mcp \
  --transport http --scope user \
  --header "Authorization: Basic <base64(mcp:<密碼>)>"
```

- `--scope user`：所有專案都可用。
- basic auth header 產生：`printf 'mcp:<密碼>' | base64`

### 或手動寫 `.mcp.json` / `~/.claude.json`

```json
{
  "mcpServers": {
    "vcenter": {
      "type": "http",
      "url": "https://apigw.example.com/mcp",
      "headers": { "Authorization": "Basic <base64(mcp:<密碼>)>" }
    }
  }
}
```

### 驗證連線

```bash
claude mcp get vcenter      # 應顯示 ✓ Connected
```

### 純 curl 驗證（不經 client）

因 server 是 stateless，單一 curl 直接 `tools/call` 即可，**不必先 initialize**：

```bash
curl -s -u "mcp:<密碼>" \
  -X POST https://apigw.example.com/mcp \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"get_resource_summary","arguments":{"target":"dcs"}}}'
```

> 兩個 `Accept` 值（`application/json` 與 `text/event-stream`）都必要，少了會被 streamable-HTTP 擋。

---

## 安全模型

| 層 | 機制 | 說明 |
|----|------|------|
| 傳輸 | TLS（正式憑證（受信任公開 CA）） | client 與 nginx 之間全程加密、可驗證 |
| 認證 | nginx basic auth（帳號 `mcp`） | MCP server 本身**無內建認證**，全靠 nginx 這層 |
| 暴露面 | MCP 容器不對外開 port | 只 `expose` 在內部網路，外部一律經 nginx |
| Host 防護 | DNS-rebinding 防護 | `MCP_ALLOWED_HOSTS` 白名單，擋 Host header 攻擊 |
| 寫入防護 | write 預設關閉 + dry-run | `enable_write=false` 時連 tool 都不註冊；開了也要 `confirm=true` 才動手 |

### ⚠️ 需注意的點

- **basic auth 密碼以 base64 存在 client 的 `~/.claude.json`**。base64 只是編碼、**不是加密**。
  該檔權限應為 `600`。若要更嚴謹可改走 mTLS 或短期可輪替 token。
- **vCenter 真實密碼存在 host 的 `/opt/vcenter-mcp/.env`（權限 600）**。曾在開發過程一度寫進範本檔（已修正），
  **建議將該組 vCenter 密碼輪替一次**較穩妥。
- repo 內**不放任何密碼/憑證/內網 proxy IP**；proxy 位址走 build 變數，密碼走 `.env`（皆不進 git）。

---

## 維運與疑難排解

### 常用指令

```bash
# 狀態 / 日誌
docker ps --filter name=vcenter-mcp
docker logs -f vcenter-mcp

# 重啟 / 重建
cd /opt/vcenter-mcp && docker compose up -d              # 套用 .env 變更
cd /opt/vcenter-mcp && docker compose up -d --build      # 改了程式碼

# 容器內直接驗證(繞過 nginx)
docker exec vcenter-mcp python -c "..."   # 用 mcp client 打 vcenter-mcp:8000
```

### 常見錯誤

| 症狀 | 原因 | 解法 |
|------|------|------|
| client `✗ Failed to connect`，curl 要加 `-k` 才通 | TLS 憑證不受信任 | 換正式 CA 憑證（已做）；或 client 設 `NODE_EXTRA_CA_CERTS` |
| HTTP **421 Invalid Host header** | Host 不在白名單 | 把該 Host 加進 `MCP_ALLOWED_HOSTS` |
| HTTP **401** | basic auth 失敗 | 檢查 `Authorization` header / htpasswd |
| HTTP **307/301 redirect loop** | nginx location 與 app 路徑斜線不一致 | nginx 用 `location = /mcp` 精確比對 + `proxy_redirect` |
| 密碼變空字串、log 出現 `variable xxx is not set` | compose `env_file` 把 `$` 當變數展開 | `.env` 內密碼的 `$` 跳脫成 `$$` |
| build 抓不到 base image / PyPI timeout | apigw 封閉內網 | daemon proxy（base image）+ `BUILD_HTTP_PROXY`（PyPI） |

---

## 本機開發

```bash
cd vcenter-mcp
python3 -m venv .venv && source .venv/bin/activate
pip install -e .

cp .env.example .env   # 填本機可連的 base URL 與密碼
python -m vcenter_mcp.server     # 預設聽 0.0.0.0:8000
```

本機測 MCP handshake 可用 `mcp` 套件的 `streamablehttp_client` + `ClientSession`。

---

## 已知限制

- vSAN 進階 API（health detail、performance counters）需 vSAN Management API，目前環境未啟用。
- write tool 僅涵蓋電源、CPU、記憶體；磁碟/網路/快照等尚未實作。
- token 快取在記憶體（容器重啟即失效，無妨——會自動重取）。
- `verify=False`：MCP → vCenter（上游 reverse proxy）這段不驗憑證；對外 client → nginx 那段才是受信任 TLS。

---

## 部署過程踩過的坑（開發筆記）

留作未來維護參考：

1. **apigw 封閉內網** —— 第一次 build 直接失敗（連不到 Docker Hub）。解法：daemon 既有 proxy pull base image、build args 帶 proxy 裝 PyPI。
2. **密碼含 `$`** —— compose `env_file` 把形如 `$ecret` 的密碼，`$` 後面當成變數名展開成空字串。解法：`.env` 內把 `$` 跳脫成 `$$`（例 `$$ecret`）。
3. **DNS-rebinding 421** —— FastMCP 預設只信任 `localhost/127.0.0.1`，nginx 用容器名連入被擋。解法：`MCP_ALLOWED_HOSTS` 白名單。
4. **路徑 redirect loop** —— `location /mcp/` 與 app 的 `/mcp` 互相 301/307。解法：`location = /mcp` 精確比對 + `proxy_redirect` 修正 scheme。
5. **TLS 自簽憑證** —— Claude Code（Node）嚴格驗 TLS，curl 的 `-k` 在 client 端沒用。解法：換 正式憑證（受信任公開 CA）（最正規，client 端零設定）。
6. **範本檔誤放真密碼** —— `.env.example` 的註解一度用真實密碼當「跳脫範例」。已改成假值；建議輪替該組密碼。
