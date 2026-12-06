"""使用 MaaFramework 连接雷电模拟器，并截图验证。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def select_device(devices, address=None, specified_adb=False):
    """多开时要求明确选择，避免误连其他实例。"""
    if address:
        matches = [device for device in devices if device.address == address]
    elif specified_adb:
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
    if not matches:
        raise RuntimeError(
            "未找到目标模拟器。请启动雷电，在模拟器设置中开启本地 ADB 调试；"
            "若自动搜索失败，使用 --adb 指定雷电安装目录下的 adb.exe，"
            "或同时指定 --adb 和 --address。"
        )
    # 同一设备可能由不同 ADB 路径重复发现。
    unique = {device.address: device for device in matches}
    if len(unique) != 1:
        addresses = ", ".join(unique)
        raise RuntimeError(f"发现多个实例：{addresses}。请用 --address 指定目标。")
    return next(iter(unique.values()))


def connect_device(device):
    """返回已连接的控制器，后续可绑定到 Tasker 执行 Pipeline。"""
    from maa.controller import AdbController

    controller = AdbController(
        adb_path=device.adb_path,
        address=device.address,
        screencap_methods=device.screencap_methods,
        input_methods=device.input_methods,
        config=device.config,
    )
    if not controller.post_connection().wait().succeeded or not controller.connected:
        raise RuntimeError(
            f"连接 {device.address} 失败。请检查模拟器是否启动、ADB 调试是否开启，"
            "并处理模拟器内可能出现的调试授权提示。"
        )
    if not controller.set_screenshot_target_short_side(720):
        raise RuntimeError("设置截图短边为 720 失败。")
    return controller


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adb", type=Path, help="雷电安装目录中的 adb.exe 路径")
    parser.add_argument("--address", help="设备序列号或 ADB 地址，以 --list 输出为准")
    parser.add_argument("--list", action="store_true", help="只列出设备，不连接或截图")
    parser.add_argument(
        "--screenshot",
        type=Path,
        default=ROOT / "debug" / "ldplayer.png",
        help="验证截图保存位置，默认 debug/ldplayer.png",
    )
    args = parser.parse_args(argv)
    if args.adb:
        args.adb = args.adb.expanduser().resolve()
        if not args.adb.is_file():
            parser.error(f"ADB 文件不存在：{args.adb}")

    try:
        import cv2
        from maa.toolkit import AdbDevice, Toolkit
        from maa.define import MaaAdbInputMethodEnum, MaaAdbScreencapMethodEnum

        if not Toolkit.init_option(ROOT):
            raise RuntimeError("MaaFramework 初始化失败，请查看 debug 目录日志。")
        devices = Toolkit.find_adb_devices(args.adb)
        for device in devices:
            print(f"设备：{device.name} | 地址：{device.address} | ADB：{device.adb_path}")
        if args.list:
            if not devices:
                raise RuntimeError("没有发现 ADB 设备，请检查模拟器的本地 ADB 调试设置。")
            return 0

        if args.adb and args.address and not any(
            device.address == args.address for device in devices
        ):
            # 手动指定地址时让控制器直接连接，不要求发现工具已列出它。
            device = AdbDevice(
                name="手动指定的雷电实例",
                adb_path=args.adb,
                address=args.address,
                screencap_methods=MaaAdbScreencapMethodEnum.Default,
                input_methods=MaaAdbInputMethodEnum.Default,
                config={},
            )
        else:
            device = select_device(devices, args.address, bool(args.adb))
        print(f"正在连接：{device.address}", flush=True)
        controller = connect_device(device)
        job = controller.post_screencap().wait()
        if not job.succeeded:
            raise RuntimeError("ADB 已连接，但 MaaFramework 截图失败，请查看 debug 日志。")
        image = controller.cached_image
        if image is None or image.size == 0:
            raise RuntimeError("模拟器返回了空截图。")
        # imencode + Path.write_bytes 支持 Windows 中文路径。
        success, encoded = cv2.imencode(".png", image)
        if not success:
            raise RuntimeError("截图 PNG 编码失败。")
        target = args.screenshot.expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(encoded.tobytes())
        print(f"连接及截图成功：{device.address}")
        print(f"截图尺寸：{image.shape[1]} x {image.shape[0]}")
        print(f"截图已保存：{target}")
        return 0
    except ImportError as exc:
        print(
            f"缺少依赖：{exc}。请使用当前 Python 执行 "
            f'-m pip install -r "{ROOT / "tools" / "requirements-connect.txt"}"',
            file=sys.stderr,
        )
        return 1
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
