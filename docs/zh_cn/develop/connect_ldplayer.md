# 第一步：连接雷电模拟器

连接入口为 `tools/connect_ldplayer.py`。它使用 MaaFramework 的
`Toolkit.find_adb_devices` 和 `AdbController`，连接成功后保存截图。
此步骤不执行游戏点击，也不需要 OCR 模型。
`assets/resource/model/` 用于识别模型，不用于存放连接代码。

## 准备

1. 启动雷电模拟器，等待 Android 系统进入桌面。
2. 在雷电设置中开启 ADB 调试，选择本地连接（具体名称随版本变化）。
3. 安装 64 位 Python 3.10 或更新版本，推荐 Python 3.12。
4. 在项目根目录打开 PowerShell，创建独立环境并安装依赖：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r tools/requirements-connect.txt
```

若安装的是其他 Python 版本，请相应修改 `-3.12`；若 `py` 指向已删除的
Python，请改用有效的 Python 可执行文件完整路径。

## 连接和验证

```powershell
.\.venv\Scripts\python.exe tools/connect_ldplayer.py
```

默认只自动选择识别为雷电的设备。检测到多个不同地址时会提示明确选择。
成功后输出“连接及截图成功”，截图保存在 `debug/ldplayer.png`，
截图短边为 720，与项目 `assets/interface.json` 的 Android 配置一致。
程序完成验证后退出；下一次运行会重新连接。

自动搜索失败时，可指定雷电自带的 ADB。以下安装路径是本机检测到的路径，
换电脑时应修改：

```powershell
.\.venv\Scripts\python.exe tools/connect_ldplayer.py --adb "D:\311_GameApp\LDPlayer9\adb.exe" --list
.\.venv\Scripts\python.exe tools/connect_ldplayer.py --adb "C:\LDPlayer\LDPlayer9\adb.exe" --address emulator-5554
```

`--address` 使用 `--list` 输出的设备地址；`emulator-5554` 只是本机实例，
不要假设每台电脑都相同。同时提供 `--adb` 和 `--address` 时，也支持直接
连接尚未被自动发现的 ADB 地址。

可用 `--screenshot "路径.png"` 更改截图保存位置。失败时返回非零退出码，
详细日志在项目 `debug/` 中。脚本不会自动修改模拟器设置或关闭 ADB 服务。

## 后续开发

连接脚本与模板的 `agent/main.py` 职责不同：后者是由通用 UI 启动的自定义
识别/动作服务，不能直接作为独立的连接入口。
使用通用 UI 时，现有 `assets/interface.json` 中的“安卓端”已声明 `Adb`
控制器，可由 UI 选择设备并连接；开发脚本用于独立排查连接与获取截图。
后续可以把 `connect_device()` 返回的控制器绑定到 `Tasker`，再加载
`assets/resource` 执行实际 Pipeline。

参考：[模板开发文档](https://github.com/MaaXYZ/MaaPracticeBoilerplate/blob/main/docs/zh_cn/develop/how_to_develop.md)、
[MaaFramework Python 示例](https://github.com/MaaXYZ/MaaFramework/blob/main/sample/python/demo1.py)。
