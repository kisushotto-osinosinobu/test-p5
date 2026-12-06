# Windows 桌面构建

使用 Windows x64、Git 和 Python 3.12 x64。CI 固定使用 Python 3.12.10 的 Windows x64 安装包。从 Git 检出后，在仓库根目录运行以下命令。

```powershell
./setup_gui.ps1
./build_exe.ps1
```

如 Python 3.12 未注册到 `py`，用 `./setup_gui.ps1 -Python <python.exe 的绝对路径>` 指定解释器。安装脚本用 `requirements-windows.lock` 固定依赖，从官方模型包安装 OCR 模型并核对三份文件的 SHA-256。已初始化的 MaaCommonAssets 子模块也可提供同一版本的模型。

`dist/FtbP5X-MAA-<版本>+<提交号>-win-x64.exe` 是可分发的文件。Windows 文件属性记录版本、短提交号和完整提交号。存在已修改或未跟踪的文件时，版本附加 `.dirty`。默认还复制到仓库根目录，供 `start_gui.cmd` 启动。

GitHub Actions 的 `check` 工作流会执行 Ruff、单测、资源检查和打包，并在 Windows 上用 `--verify-desktop-build` 检查 Qt 界面、OCR 文件和 Pipeline 入口。通过后，从该次运行的 Artifacts 下载 `FtbP5X-MAA-Windows-x64`。

## 雷电实机验收

1. 使用新构建的 EXE，在雷电关闭时运行 `--verify-wakeup`。确认指定实例启动、ADB 可截图、进入游戏主页，并出现 ESC 退出确认框核验记录。
2. 当天赠礼还可领取时，运行 `--verify-gift`。核对从商店进入商品页、确认免费、点击 GET 及返回主页的日志。若日志显示今日已领，只证明已领取分支通过。
3. 查阅 EXE 同目录的 `debug/desktop.log`。确认任务末尾明确显示完成，或记录失败原因。
