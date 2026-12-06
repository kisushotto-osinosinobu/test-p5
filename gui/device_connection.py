"""Pure device selection and LDPlayer launch policy for the controller layer."""

from __future__ import annotations

import re
from pathlib import Path


def select_device(devices, address: str, explicit_adb: bool):
    """Return one matching device, or None when it has not appeared yet."""
    if address:
        matches = [device for device in devices if device.address == address]
    elif explicit_adb:
        matches = list(devices)
    else:
        matches = [
            device
            for device in devices
            if any(
                marker in f"{device.name} {device.adb_path}".casefold()
                for marker in ("ldplayer", "雷电", "leidian", "dnplayer")
            )
        ]
    unique = {device.address: device for device in matches}
    if len(unique) > 1:
        choices = "、".join(sorted(unique))
        raise RuntimeError(f"检测到多个模拟器（{choices}），请先选择连接地址")
    return next(iter(unique.values()), None)


def instance_index(address: str) -> int | None:
    match = re.fullmatch(r"emulator-(\d+)", address or "")
    if not match:
        return None
    port = int(match.group(1))
    if port < 5554 or (port - 5554) % 2:
        return None
    return (port - 5554) // 2


def launch_command(home: Path, address: str) -> tuple[list[str], str]:
    """Never substitute LDPlayer's default instance for a selected one."""
    console = next(
        (
            home / name
            for name in ("ldconsole.exe", "dnconsole.exe")
            if (home / name).is_file()
        ),
        None,
    )
    index = 0 if not address else instance_index(address)
    if index is None:
        raise RuntimeError(
            f"无法从连接地址 {address} 确定雷电实例；请先启动该实例或重新选择地址"
        )
    if console is not None:
        return [str(console), "launch", "--index", str(index)], f"雷电实例 {index}"
    player = home / "dnplayer.exe"
    if index == 0 and player.is_file():
        return [str(player)], "雷电默认实例"
    raise RuntimeError(f"找不到雷电实例 {index} 的启动程序：{home}")
