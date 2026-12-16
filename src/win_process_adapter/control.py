"""Windows 客户端的设备身份、进程占用及窗口控制。"""

from __future__ import annotations

import asyncio
import hashlib
import os
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import BinaryIO
from uuid import UUID

from auto_mas_core import DeviceStatus, DeviceSubscribeError, GameControl, LockTicket
from auto_mas_core.host.config_errors import ReportableError
from auto_mas_core.host.utils_common_process_operations import iter_scoped_process_info
from auto_mas_core.utils import ProcessInfo, ProcessManager, file_lock

from .schema import WinProcessDevice, WinProcessGame


def _find_client(executable: Path) -> ProcessInfo | None:
    """仅接管当前 Windows 会话内完整路径唯一匹配的进程。"""
    path = executable.resolve()
    target = None
    for proc, info in iter_scoped_process_info(["exe"], current_session_only=True):
        exe = info["exe"]
        if not exe or Path(exe).resolve() != path:
            continue
        if target is not None:
            raise RuntimeError("同一游戏路径存在多个进程，无法确定应控制的目标")
        target = ProcessInfo(pid=proc.pid, exe=exe)
    return target


class WinProcessControl(GameControl[WinProcessGame, WinProcessDevice]):
    """配置保存目标身份，控制器在运行期跟踪真实进程。"""

    def __init__(self, config: WinProcessGame | None = None) -> None:
        super().__init__(config=config)
        self._process = ProcessManager()
        self._via_launcher = False
        self._operation = asyncio.Lock()
        self._resource_file: BinaryIO | None = None

    @property
    def busy(self) -> bool:
        return self._operation.locked()

    async def ensure_devices(self) -> None:
        entry = self.config
        if "client" not in entry.devices:
            entry.devices.add(
                WinProcessDevice,
                payload={"info": {"index": "client", "name": entry.info.name}},
            )
            await entry.devices.commit()

    async def _refresh(self) -> bool:
        entry = self.config
        await self.ensure_devices()
        # 尚未绑定目标时，ProcessManager 会回退到启动器本身的存活状态。
        running = (
            not self._via_launcher or self._process.target_process is not None
        ) and await self._process.is_running()
        if not running and entry.info.path is not None:
            target = await asyncio.to_thread(_find_client, entry.info.path)
            if target is not None:
                await self._process.search_process(
                    target, timeout_seconds=1, owned=False
                )
                running = await self._process.is_running()

        device = entry.devices["client"]
        status = DeviceStatus.ONLINE if running else DeviceStatus.OFFLINE
        if device.info.status != status:
            device.info.status = status
            await device.commit()
        return running

    async def refresh(self) -> None:
        async with self.operation_scope(self._operation):
            await self._refresh()

    async def _on_device_subscribed(
        self, device_uid: UUID, expect: object | None
    ) -> None:
        if expect is not None:
            raise TypeError("Windows 进程设备不接受模拟器设置")
        identity = os.path.normcase(str(self.config.executable.resolve()))
        digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        directory = Path(tempfile.gettempdir()) / "AUTO-MAS" / "win-process-locks"
        directory.mkdir(parents=True, exist_ok=True)
        handle = (directory / digest).open("a+b")
        try:
            file_lock.acquire(handle)
        except OSError as error:
            handle.close()
            raise DeviceSubscribeError("该游戏已被其他托管或 MAS 进程占用") from error
        self._resource_file = handle

    async def _on_device_unsubscribed(self, device_uid: UUID) -> None:
        handle = self._resource_file
        if handle is not None:
            try:
                file_lock.release(handle)
            finally:
                handle.close()
                self._resource_file = None

    def _check_device(self, device_uid: UUID, ticket: LockTicket) -> None:
        self.check_subscription(device_uid, ticket)
        if device_uid not in self.config.devices:
            raise KeyError("游戏设备不存在")

    async def _refresh_for_launch(self) -> bool:
        """先识别延迟出现的游戏，仅在剩下启动器时拒绝重试。"""
        if await self._refresh():
            return True
        child = self._process.launched_process
        if self._via_launcher and child is not None and child.returncode is None:
            raise ReportableError(
                f"请先退出仍在运行的启动器（PID {child.pid}），再启动游戏。"
            )
        return False

    async def _launch(self, program: Path, *args: str, **options) -> None:
        executable = self.config.executable
        via_launcher = program.resolve() != executable.resolve()
        if options.get("target_process") is None and via_launcher:
            options["target_process"] = ProcessInfo(exe=str(executable))
        options["breakaway"] = True
        previous = self._process.launched_process
        try:
            async with asyncio.timeout(self.config.info.wait_time):
                await self._process.open_process(program, *args, **options)
                if not await self._process.is_running():
                    raise RuntimeError("游戏启动后已经退出")
        finally:
            # 等待游戏超时或被取消时，仍要保留已创建的启动器供显式清理。
            if self._process.launched_process is not previous:
                self._via_launcher = via_launcher
            await self._refresh()

    async def open(self, device_uid: UUID, *, ticket: LockTicket) -> None:
        self._check_device(device_uid, ticket)
        async with self.operation_scope(self._operation):
            if await self._refresh_for_launch():
                return
            entry = self.config
            program = entry.launcher or entry.executable
            await self._launch(
                program,
                *entry.info.arguments,
                cwd=entry.info.working_directory or program.parent,
            )

    async def close(self, device_uid: UUID, *, ticket: LockTicket) -> None:
        info = self.config.info
        await self._close(
            device_uid, ticket, force=info.force_kill, timeout=info.wait_time
        )

    async def _close(
        self, device_uid: UUID, ticket: LockTicket, *, force: bool, timeout: int | None
    ) -> None:
        self._check_device(device_uid, ticket)
        async with self.operation_scope(self._operation):
            if not await self._refresh() and not force:
                return
            try:
                async with asyncio.timeout(timeout):
                    if force:
                        await self._process.kill()
                    else:
                        await self._process.close()
            finally:
                running = await self._refresh()
            if running:
                raise RuntimeError("无法确认游戏进程已经关闭")

    async def _window_action(
        self,
        device_uid: UUID,
        ticket: LockTicket,
        action: Callable[[], Awaitable[bool]],
    ) -> None:
        self._check_device(device_uid, ticket)
        async with self.operation_scope(self._operation):
            if not await self._refresh() or not await action():
                raise RuntimeError("游戏窗口不可用或窗口操作失败")

    async def show(self, device_uid: UUID, *, ticket: LockTicket) -> None:
        await self._window_action(device_uid, ticket, self._process.show_window)

    async def hide(self, device_uid: UUID, *, ticket: LockTicket) -> None:
        await self._window_action(device_uid, ticket, self._process.hide_window)

    async def minimize(self, device_uid: UUID, *, ticket: LockTicket) -> None:
        await self._window_action(device_uid, ticket, self._process.minimize_window)

    async def maximize(self, device_uid: UUID, *, ticket: LockTicket) -> None:
        self._check_device(device_uid, ticket)
        async with self.operation_scope(self._operation):
            hwnd = self._process.main_hwnd if await self._refresh() else None
            if hwnd is None:
                raise RuntimeError("游戏窗口不可用")
            import win32con
            import win32gui

            win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
            if win32gui.GetWindowPlacement(hwnd)[1] != win32con.SW_SHOWMAXIMIZED:
                raise RuntimeError("游戏窗口最大化失败")

    async def close_resources(self) -> None:
        """解除进程观察，显式关闭由设备操作入口负责。"""
        async with self.operation_scope(self._operation):
            await self._process.clear()

    # [即将移除] 以下入口供旧专项的 ClientProcess 转发，待调用方迁移到标准设备操作后删除。
    def checked_process(self, uid: UUID, *, ticket: LockTicket) -> ProcessManager:
        self._check_device(uid, ticket)
        return self._process

    def _target(self, target: ProcessInfo) -> ProcessInfo:
        executable = self.config.executable.resolve()
        if target.exe is not None and Path(target.exe).resolve() != executable:
            raise ValueError("专项请求的游戏进程与所选游戏目标不一致")
        return ProcessInfo(pid=target.pid, exe=str(executable), cmdline=target.cmdline)

    async def start_process(
        self, uid: UUID, program: Path | str, *args: str, ticket: LockTicket, **options
    ) -> None:
        self._check_device(uid, ticket)
        async with self.operation_scope(self._operation):
            await self._refresh_for_launch()
            if options.get("target_process") is not None:
                options["target_process"] = self._target(options["target_process"])
            await self._launch(Path(program), *args, **options)

    async def track_process(
        self, uid: UUID, target: ProcessInfo, *args, ticket: LockTicket, **options
    ) -> None:
        self._check_device(uid, ticket)
        async with self.operation_scope(self._operation):
            await self._process.search_process(self._target(target), *args, **options)

    async def stop_process(self, uid: UUID, *, ticket: LockTicket) -> None:
        await self._close(uid, ticket, force=True, timeout=None)

    async def start_protocol(
        self, uid: UUID, url: str, target: ProcessInfo, *, ticket: LockTicket
    ) -> None:
        self._check_device(uid, ticket)
        async with self.operation_scope(self._operation):
            await self._refresh_for_launch()
            try:
                async with asyncio.timeout(self.config.info.wait_time):
                    await self._process.open_protocol(url, self._target(target))
            finally:
                await self._refresh()


async def search_installed() -> list[WinProcessGame]:
    """Windows 客户端由手动创建或主程序配置升级登记。"""
    return []
