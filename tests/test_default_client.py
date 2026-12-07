import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from auto_mas_core import ConfigCollection, DeviceStatus
from auto_mas_core.adapters.game import game_control_created

from win_process_adapter.plugin import Plugin


class DefaultClientTest(unittest.IsolatedAsyncioTestCase):
    async def test_new_target_has_one_offline_client(self):
        executable = Path(self.enterContext(TemporaryDirectory())) / "offline-game.exe"
        executable.touch()
        plugin = Plugin()
        targets = ConfigCollection.build([plugin.game_class])
        await targets.activate()

        with patch.object(plugin, "instances", return_value=()):
            await plugin.on_enable()
            try:
                target_uid = targets.add(
                    plugin.game_class,
                    payload={
                        "info": {"name": "New Windows target", "path": str(executable)}
                    },
                )
                await targets.commit()
                target = targets[target_uid]
                control = plugin.control_class(config=target)
                await game_control_created.send_async(target, control=control)

                (client,) = target.devices.values()
                self.assertEqual(client.info.index, "client")
                self.assertEqual(client.info.name, target.info.name)
                self.assertEqual(client.info.status, DeviceStatus.OFFLINE)
            finally:
                await plugin.on_disable()
