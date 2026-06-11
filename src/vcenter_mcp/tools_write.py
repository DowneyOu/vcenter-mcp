from typing import Literal

Target = Literal["dcs", "foreman"]
PowerAction = Literal["start", "stop", "reset", "suspend"]


def register(mcp, client) -> None:
    @mcp.tool()
    async def vm_power_action(
        vm_id: str,
        action: PowerAction,
        target: Target = "dcs",
        confirm: bool = False,
    ) -> dict:
        """對 VM 執行電源操作(start/stop/reset/suspend)。
        confirm=False(預設)只回報 dry-run 計畫,不實際執行;confirm=True 才真正執行。"""
        power = await client.request(target, "GET", f"/api/vcenter/vm/{vm_id}/power")
        current = power.get("state")
        if not confirm:
            return {
                "dry_run": True,
                "target": target,
                "vm_id": vm_id,
                "action": action,
                "current_state": current,
                "note": "未執行。要真正執行請帶 confirm=true。",
            }
        await client.request(target, "POST", f"/api/vcenter/vm/{vm_id}/power?action={action}")
        return {"dry_run": False, "executed": action, "vm_id": vm_id, "target": target,
                "prev_state": current}

    @mcp.tool()
    async def update_vm_cpu(
        vm_id: str,
        count: int,
        target: Target = "dcs",
        confirm: bool = False,
    ) -> dict:
        """修改 VM 的 vCPU 核心數。confirm=False 只回報 dry-run。
        若 VM 開機且未啟用 CPU hot-add,dry-run 會警告需先關機。"""
        cpu = await client.request(target, "GET", f"/api/vcenter/vm/{vm_id}/hardware/cpu")
        power = await client.request(target, "GET", f"/api/vcenter/vm/{vm_id}/power")
        old, state = cpu.get("count"), power.get("state")
        hot_add = cpu.get("hot_add_enabled", False)
        warning = None
        if state == "POWERED_ON" and not hot_add:
            warning = "VM 開機中且未啟用 CPU hot-add,需先關機才能修改。"
        if not confirm:
            return {
                "dry_run": True, "target": target, "vm_id": vm_id,
                "field": "cpu_count", "old": old, "new": count,
                "power_state": state, "hot_add_enabled": hot_add,
                "warning": warning,
                "note": "未執行。要真正執行請帶 confirm=true。",
            }
        await client.request(target, "PATCH", f"/api/vcenter/vm/{vm_id}/hardware/cpu",
                             json={"count": count})
        return {"dry_run": False, "vm_id": vm_id, "target": target,
                "field": "cpu_count", "old": old, "new": count}

    @mcp.tool()
    async def update_vm_memory(
        vm_id: str,
        size_mib: int,
        target: Target = "dcs",
        confirm: bool = False,
    ) -> dict:
        """修改 VM 記憶體(單位 MiB)。confirm=False 只回報 dry-run。
        若 VM 開機且未啟用 memory hot-add,dry-run 會警告需先關機。"""
        mem = await client.request(target, "GET", f"/api/vcenter/vm/{vm_id}/hardware/memory")
        power = await client.request(target, "GET", f"/api/vcenter/vm/{vm_id}/power")
        old, state = mem.get("size_MiB"), power.get("state")
        hot_add = mem.get("hot_add_enabled", False)
        warning = None
        if state == "POWERED_ON" and not hot_add:
            warning = "VM 開機中且未啟用 memory hot-add,需先關機才能修改。"
        if not confirm:
            return {
                "dry_run": True, "target": target, "vm_id": vm_id,
                "field": "memory_MiB", "old": old, "new": size_mib,
                "power_state": state, "hot_add_enabled": hot_add,
                "warning": warning,
                "note": "未執行。要真正執行請帶 confirm=true。",
            }
        await client.request(target, "PATCH", f"/api/vcenter/vm/{vm_id}/hardware/memory",
                             json={"size_MiB": size_mib})
        return {"dry_run": False, "vm_id": vm_id, "target": target,
                "field": "memory_MiB", "old": old, "new": size_mib}
