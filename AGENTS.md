# FtbP5X-MAA 开发约定

以 [MAA 的任务协议与开发流程](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/dev-v2/docs/zh-cn/protocol/task-schema.md) 为工程参考，按本项目的 Python + MaaFramework 规模实现，不复制 MAA 的游戏代码。

每项改动遵循以下顺序：

1. 先写清入口画面、目标状态、成功条件和错误恢复条件。收集实际截图，记录分辨率、识别区域、最高分以及点击后状态。
2. 稳定、简单的页面跳转优先写在 `assets/resource/pipeline/`；需要列表扫描、资源规划或特殊识别时，在 `gui/tasks/` 写业务流程，并将纯画面识别放入对应的 `gui/*.py` Vision 类。
3. 设备截图、点击、按键、等待、主界面恢复仅由 `gui/runtime.py` 提供；任务不得直接调用 ADB 或 Qt。统一按 1280×720 坐标处理截图和输入。
4. 设置的默认值、校验和旧配置迁移放在 `gui/settings.py`；顺序任务、错误跳过/停止及完成状态放在 `gui/scheduler.py`；`gui/app.py` 只收集参数和显示日志。`gui/backend.py` 是兼容入口与组合层。
5. 识别必须缩小 ROI，尽可能结合页面锚点和独立外观特征。点击前复核稳定目标，点击后确认结果。无法可靠判断时保存 `debug/recognition/` 的截图及分数，作为错误处理，不猜测成功。
6. 每个新任务或识别修正先用真实画面样本做离线回归，再在实机执行完整闭环。任务结束通过 ESC 的退出游戏确认框核实主菜单。实机失败后补充最小回归样本。
7. 提交或打包前运行 `python -m unittest discover -s tests -q`、`python -m compileall -q gui desktop.py`、`python -m ruff check gui desktop.py tests`、`python -m ruff format --check gui desktop.py tests` 和资源检查。按 [Windows 桌面构建](docs/zh_cn/develop/windows_build.md) 重建 EXE，再用新程序运行相关实机流程。

具体模块边界、识别证据与示例见 [桌面架构说明](docs/zh_cn/develop/architecture.md)。
