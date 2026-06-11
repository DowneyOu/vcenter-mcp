from typing import Literal, Optional

Target = Literal["dcs", "foreman"]


def _usage(capacity: int, free: int) -> dict:
    used = capacity - free
    pct = round((1 - free / capacity) * 100, 1) if capacity else 0.0
    return {
        "capacity_tb": round(capacity / 1024**4, 2),
        "free_tb": round(free / 1024**4, 2),
        "used_tb": round(used / 1024**4, 2),
        "used_pct": pct,
        "alert": pct > 80,
    }


def register(mcp, client) -> None:
    @mcp.tool()
    async def list_vms(
        target: Target = "dcs",
        clusters: Optional[str] = None,
        power_states: Optional[str] = None,
        datastores: Optional[str] = None,
    ) -> list:
        """列出 VM。可選過濾:clusters / power_states(POWERED_ON|POWERED_OFF|SUSPENDED) / datastores,多值用逗號分隔。"""
        params = []
        for key, val in (("clusters", clusters), ("power_states", power_states), ("datastores", datastores)):
            if val:
                params += [(key, v.strip()) for v in val.split(",")]
        qs = "?" + "&".join(f"{k}={v}" for k, v in params) if params else ""
        return await client.request(target, "GET", f"/api/vcenter/vm{qs}")

    @mcp.tool()
    async def get_vm_detail(vm_id: str, target: Target = "dcs") -> dict:
        """取得 VM 詳細資訊:CPU、記憶體、磁碟、NIC、VMware Tools 狀態。"""
        detail = await client.request(target, "GET", f"/api/vcenter/vm/{vm_id}")
        try:
            detail["tools"] = await client.request(target, "GET", f"/api/vcenter/vm/{vm_id}/tools")
        except Exception:
            detail["tools"] = None
        return detail

    @mcp.tool()
    async def get_vm_power(vm_id: str, target: Target = "dcs") -> dict:
        """取得 VM 電源狀態。"""
        return await client.request(target, "GET", f"/api/vcenter/vm/{vm_id}/power")

    @mcp.tool()
    async def get_vm_guest(vm_id: str, target: Target = "dcs") -> dict:
        """取得 VM Guest OS 資訊:hostname、IP、NIC 清單(需 VMware Tools 運行中)。"""
        out = {}
        try:
            out["identity"] = await client.request(
                target, "GET", f"/api/vcenter/vm/{vm_id}/guest/identity")
        except Exception as e:
            out["identity"] = {"error": str(e)}
        try:
            out["interfaces"] = await client.request(
                target, "GET", f"/api/vcenter/vm/{vm_id}/guest/networking/interfaces")
        except Exception as e:
            out["interfaces"] = {"error": str(e)}
        return out

    @mcp.tool()
    async def list_clusters(target: Target = "dcs") -> list:
        """列出所有 cluster。"""
        return await client.request(target, "GET", "/api/vcenter/cluster")

    @mcp.tool()
    async def list_hosts(target: Target = "dcs", cluster: Optional[str] = None) -> list:
        """列出 ESXi host;可選 cluster 過濾。回傳含 connection_state / power_state。"""
        qs = f"?clusters={cluster}" if cluster else ""
        return await client.request(target, "GET", f"/api/vcenter/host{qs}")

    @mcp.tool()
    async def list_datastores(target: Target = "dcs") -> list:
        """列出所有 datastore,含使用率(used_pct,>80% 標 alert)。"""
        rows = await client.request(target, "GET", "/api/vcenter/datastore")
        for r in rows:
            cap, free = r.get("capacity"), r.get("free_space")
            if cap and free is not None:
                r.update(_usage(cap, free))
        return rows

    @mcp.tool()
    async def get_datastore_usage(datastore_id: str, target: Target = "dcs") -> dict:
        """取得單一 datastore 的容量與使用率。"""
        d = await client.request(target, "GET", f"/api/vcenter/datastore/{datastore_id}")
        cap, free = d.get("capacity"), d.get("free_space")
        if cap and free is not None:
            d.update(_usage(cap, free))
        return d

    @mcp.tool()
    async def list_networks(
        target: Target = "dcs",
        network_type: Optional[str] = None,
    ) -> list:
        """列出網路 portgroup;network_type 可為 STANDARD_PORTGROUP / DISTRIBUTED_PORTGROUP / OPAQUE_NETWORK。"""
        qs = f"?types={network_type}" if network_type else ""
        return await client.request(target, "GET", f"/api/vcenter/network{qs}")

    @mcp.tool()
    async def list_resource_pools(target: Target = "dcs") -> list:
        """列出所有 resource pool。"""
        return await client.request(target, "GET", "/api/vcenter/resource-pool")

    @mcp.tool()
    async def list_datacenters(target: Target = "dcs") -> list:
        """列出所有 datacenter。"""
        return await client.request(target, "GET", "/api/vcenter/datacenter")

    @mcp.tool()
    async def list_folders(
        target: Target = "dcs",
        folder_type: Optional[str] = None,
    ) -> list:
        """列出 folder;folder_type 可為 VIRTUAL_MACHINE / DATASTORE / HOST / NETWORK / DATACENTER。"""
        qs = f"?type={folder_type}" if folder_type else ""
        return await client.request(target, "GET", f"/api/vcenter/folder{qs}")

    @mcp.tool()
    async def list_tags(target: Target = "dcs") -> list:
        """列出所有 tag(回傳 tag id 清單)。"""
        return await client.request(target, "GET", "/api/cis/tagging/tag")

    @mcp.tool()
    async def get_object_tags(
        object_type: Literal["VirtualMachine", "ClusterComputeResource", "HostSystem", "Datastore"],
        object_id: str,
        target: Target = "dcs",
    ) -> list:
        """查詢某個物件(VM/cluster/host/datastore)掛了哪些 tag。"""
        return await client.request(
            target, "POST",
            "/api/cis/tagging/tag-association?action=list-attached-tags",
            json={"object_id": {"type": object_type, "id": object_id}},
        )

    @mcp.tool()
    async def get_appliance_health(target: Target = "dcs") -> dict:
        """取得 vCenter appliance 整體健康與儲存健康。"""
        return {
            "system": await client.request(target, "GET", "/api/appliance/health/system"),
            "storage": await client.request(target, "GET", "/api/appliance/health/storage"),
        }

    @mcp.tool()
    async def get_vcenter_version(target: Target = "dcs") -> dict:
        """取得 vCenter 版本資訊(也可當連線 health check)。"""
        return await client.request(target, "GET", "/api/appliance/system/version")

    @mcp.tool()
    async def get_resource_summary(target: Target = "dcs") -> dict:
        """彙總整個 vCenter:host 數、VM 數(開機/關機)、datastore 總容量與使用率。"""
        hosts = await client.request(target, "GET", "/api/vcenter/host")
        vms = await client.request(target, "GET", "/api/vcenter/vm")
        dss = await client.request(target, "GET", "/api/vcenter/datastore")
        cap = sum(d.get("capacity", 0) for d in dss)
        free = sum(d.get("free_space", 0) for d in dss)
        powered_on = sum(1 for v in vms if v.get("power_state") == "POWERED_ON")
        return {
            "target": target,
            "hosts": len(hosts),
            "vms_total": len(vms),
            "vms_powered_on": powered_on,
            "vms_powered_off": len(vms) - powered_on,
            "datastores": len(dss),
            "storage": _usage(cap, free) if cap else None,
        }

    @mcp.tool()
    async def get_vms_high_usage(
        target: Target = "dcs",
        min_cpu: int = 16,
        min_memory_gb: int = 64,
    ) -> list:
        """找出高配 VM(CPU 核心數 >= min_cpu 或記憶體 GB >= min_memory_gb)。"""
        vms = await client.request(target, "GET", "/api/vcenter/vm")
        out = []
        for v in vms:
            cpu = v.get("cpu_count", 0)
            mem_gb = round(v.get("memory_size_MiB", 0) / 1024, 1)
            if cpu >= min_cpu or mem_gb >= min_memory_gb:
                out.append({
                    "vm": v.get("vm"), "name": v.get("name"),
                    "cpu_count": cpu, "memory_gb": mem_gb,
                    "power_state": v.get("power_state"),
                })
        out.sort(key=lambda x: (x["cpu_count"], x["memory_gb"]), reverse=True)
        return out
