"""Windows 通用进程游戏适配插件。"""

from __future__ import annotations

from auto_mas_core import PLUGIN_API_VERSION

from .plugin import Plugin

PLUGIN = Plugin

__all__ = ["PLUGIN", "PLUGIN_API_VERSION", "Plugin"]
