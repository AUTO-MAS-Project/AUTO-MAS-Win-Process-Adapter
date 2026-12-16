"""通用进程游戏配置与设备配置。"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

from auto_mas_core import (
    DualKeyCollection,
    ExecutablePath,
    FolderPath,
    GameDeviceEntry,
    GameEntry,
    UiVisibility,
    Virtual,
    collection,
    ui,
    virtual_field,
)
from pydantic import Field, StrictStr


class WinProcessDevice(GameDeviceEntry):
    """一个配置目标的稳定设备身份，进程退出后仍保留。"""

    class Info(GameDeviceEntry.Info):
        index: Annotated[StrictStr, ui(visibility=UiVisibility.DISABLE)] = Field(
            default="client", description="客户端设备编号"
        )

    info: Info = Field(default_factory=Info)  # pyright: ignore[reportIncompatibleVariableOverride]


class WinProcessGame(GameEntry):
    """通用进程 / 客户端配置。"""

    class Ui(GameEntry.Ui):
        summary: Virtual[dict[str, dict[str, int]]] = None

    class Info(GameEntry.Info):
        type: Annotated[Literal["client"], ui(visibility=UiVisibility.HIDE)] = Field(  # pyright: ignore[reportIncompatibleVariableOverride]
            default="client", description="模拟器或客户端"
        )
        path: Annotated[ExecutablePath, ui(span=24)] = Field(
            default=None, description="游戏可执行文件"
        )
        launch_path: Annotated[ExecutablePath, ui(span=16)] = Field(
            default=None, description="启动器路径，留空直接启动游戏"
        )
        launch_with_launcher: Annotated[bool, ui(span=8)] = Field(
            default=True, description="已设置启动器时通过启动器启动"
        )
        arguments: Annotated[list[str], ui(widget="textarea")] = Field(
            default_factory=list, description="启动参数，每行一个参数"
        )
        working_directory: Annotated[FolderPath, ui(span=24)] = Field(
            default=None, description="工作目录，留空使用启动程序所在目录"
        )
        wait_time: Annotated[int, Field(ge=1, le=9999), ui(span=12)] = Field(
            default=60, description="操作最大等待时间（秒）"
        )
        force_kill: Annotated[bool, ui(span=12)] = Field(
            default=False, description="关闭时强制结束目标进程"
        )

    ui: Ui = Field(default_factory=Ui)  # pyright: ignore[reportIncompatibleVariableOverride]
    info: Info = Field(default_factory=Info, description="游戏信息")  # pyright: ignore[reportIncompatibleVariableOverride]
    devices: DualKeyCollection[WinProcessDevice] = collection(  # pyright: ignore[reportIncompatibleVariableOverride]
        WinProcessDevice, collection_type=DualKeyCollection
    )

    @property
    def executable(self) -> Path:
        """取得配置的实际游戏路径，未配置时拒绝操作。"""
        if self.info.path is None:
            raise ValueError("尚未配置游戏可执行文件")
        return self.info.path

    @property
    def launcher(self) -> Path | None:
        """仅在通过另一个程序启动时跟踪游戏进程。"""
        if self.info.launch_with_launcher and self.info.launch_path != self.info.path:
            return self.info.launch_path
        return None

    @virtual_field("ui.summary")
    def _summary(self) -> dict[str, dict[str, int]]:
        """按显示顺序提供插件摘要词条及插值，随配置回读。"""
        summary = {"timeout": {"seconds": self.info.wait_time}}
        summary["via_launcher" if self.launcher else "direct_launch"] = {}
        if self.info.force_kill:
            summary["force_close"] = {}
        return summary


@WinProcessGame.connect(phase="runtime", group="info")
async def rebuild_on_configuration_change(sender, event):
    """只在目标进程身份改变时重建，启动器和参数在下次启动时读取。"""
    if event.field == "path" and event.value != event.old_value:
        from auto_mas_core.host.core import GameManager

        await GameManager.rebuild_control(sender)


GAME_TYPE_KEY = "win_process"
