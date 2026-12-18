import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, Mock, patch

from auto_mas_core import ConfigCollection, DeviceStatus
from auto_mas_core.adapters.game import TRIGGER_TICKET, game_control_created
from auto_mas_core.host.config_errors import ReportableError
from auto_mas_core.utils import ProcessManager

from win_process_adapter.plugin import Plugin


class DefaultClientTest(unittest.IsolatedAsyncioTestCase):
    async def test_new_target_has_one_offline_client(self):
        executable = (
            Path(self.enterContext(TemporaryDirectory())).resolve() / "offline-game.exe"
        )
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

    async def test_launcher_timeout_keeps_game_offline_until_cleanup(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        game, launcher = root / "game.exe", root / "launcher.exe"
        game.touch()
        launcher.touch()
        plugin = Plugin()
        entry = plugin.game_class.build(
            info={"path": str(game), "launch_path": str(launcher)}
        )
        await entry.activate()
        control = plugin.control_class(config=entry)
        await control.ensure_devices()
        device = entry.devices["client"]
        child = Mock(pid=12345, returncode=None, wait=AsyncMock())

        async def launch(manager, program, *args, **kwargs):
            if program == launcher:
                manager.process = child
                raise TimeoutError
            manager.process = Mock(returncode=None)

        with (
            patch("psutil.process_iter", return_value=[]),
            patch.object(
                ProcessManager, "open_process", autospec=True, side_effect=launch
            ),
            patch.object(ProcessManager, "show_window") as show,
            patch.object(ProcessManager, "close") as close,
        ):
            with self.assertRaises(TimeoutError):
                await control.open(device.uid, ticket=TRIGGER_TICKET)
            self.assertEqual(device.info.status, DeviceStatus.OFFLINE)
            with self.assertRaisesRegex(ReportableError, "启动器.*12345"):
                await control.open(device.uid, ticket=TRIGGER_TICKET)
            with self.assertRaises(RuntimeError):
                await control.show(device.uid, ticket=TRIGGER_TICKET)
            await control.close(device.uid, ticket=TRIGGER_TICKET)
            show.assert_not_awaited()
            close.assert_not_awaited()

            entry.info.launch_path = None
            await entry.commit()
            with self.assertRaisesRegex(ReportableError, "启动器.*12345"):
                await control.open(device.uid, ticket=TRIGGER_TICKET)
            child.terminate.assert_not_called()
            await control.stop_process(device.uid, ticket=TRIGGER_TICKET)
            child.terminate.assert_called_once()
            await control.open(device.uid, ticket=TRIGGER_TICKET)
            self.assertEqual(device.info.status, DeviceStatus.ONLINE)

    async def test_refresh_only_counts_clients_in_current_session(self):
        game = Path(self.enterContext(TemporaryDirectory())).resolve() / "game.exe"
        game.touch()
        plugin = Plugin()
        entry = plugin.game_class.build(info={"path": str(game)})
        await entry.activate()
        control = plugin.control_class(config=entry)
        await control.ensure_devices()
        device = entry.devices["client"]

        info = {"exe": str(game), "create_time": 1}
        other = Mock(pid=os.getpid() + 1, info=info)
        local = Mock(pid=os.getpid(), info=info)
        local.as_dict.return_value = info
        local.is_running.return_value = True
        processes = [other]
        current = []
        with (
            patch("psutil.process_iter", return_value=processes),
            patch(
                "win_process_adapter.control.iter_scoped_process_info",
                return_value=current,
            ),
        ):
            await control.refresh()
            self.assertEqual(device.info.status, DeviceStatus.OFFLINE)

            processes.append(local)
            current.append((local, info))
            await control.refresh()
            self.assertEqual(device.info.status, DeviceStatus.ONLINE)

            await control.close_resources()
            current.append((Mock(pid=os.getpid() + 2), info))
            with self.assertRaisesRegex(RuntimeError, "多个进程"):
                await control.refresh()

    async def test_summary_matches_actual_launch_program(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        game, launcher = root / "game.exe", root / "launcher.exe"
        game.touch()
        launcher.touch()
        plugin = Plugin()
        targets = ConfigCollection.build([plugin.game_class])
        await targets.activate()

        for path, enabled, program in (
            (None, True, game),
            (launcher, True, launcher),
            (launcher, False, game),
            (game, True, game),
        ):
            with self.subTest(path=path, enabled=enabled):
                uid = targets.add(
                    plugin.game_class,
                    payload={
                        "info": {
                            "path": str(game),
                            "launch_path": str(path) if path else None,
                            "launch_with_launcher": enabled,
                            "arguments": ["--profile", "My Game"],
                            "wait_time": 45,
                            "force_kill": True,
                        }
                    },
                )
                await targets.commit()
                entry = targets[uid]
                control = plugin.control_class(config=entry)
                await control.ensure_devices()
                device = entry.devices["client"]
                summary = entry.model_dump(mode="json", context={"audience": "api"})[
                    "ui"
                ]["summary"]
                mode = "via_launcher" if program == launcher else "direct_launch"
                self.assertEqual(
                    summary, {"timeout": {"seconds": 45}, mode: {}, "force_close": {}}
                )
                self.assertNotIn(
                    "ui", entry.model_dump(mode="json", context={"audience": "persist"})
                )

                with (
                    patch("psutil.process_iter", return_value=[]),
                    patch.object(ProcessManager, "open_process") as launch,
                    patch.object(
                        ProcessManager,
                        "is_running",
                        side_effect=lambda: launch.await_count > 0,
                    ),
                ):
                    await control.open(device.uid, ticket=TRIGGER_TICKET)
                    self.assertEqual(
                        launch.await_args.args, (program, "--profile", "My Game")
                    )
                    tracked = launch.await_args.kwargs.get("target_process")
                    self.assertEqual(
                        tracked.exe if tracked else None,
                        str(game) if program == launcher else None,
                    )
                    self.assertEqual(device.info.status, DeviceStatus.ONLINE)
