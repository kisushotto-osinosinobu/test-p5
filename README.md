<!-- markdownlint-disable MD033 MD041 -->
<p align="center">
  <img alt="FtbP5X-MAA" src="./assets/FtbP5X-MAA.svg" width="128" height="128" />
</p>

<div align="center">

# FtbP5X-MAA

</div>

FtbP5X-MAA 是基于 [MaaFramework](https://github.com/MaaXYZ/MaaFramework) 的 Windows 桌面工具，可连接雷电模拟器并执行 P5X 日常任务。

> **MaaFramework** 是基于图像识别技术、运用 [MAA](https://github.com/MaaAssistantArknights/MaaAssistantArknights) 开发经验去芜存菁、完全重写的新一代自动化黑盒测试框架。
> 低代码的同时仍拥有高扩展性，旨在打造一款丰富、领先、且实用的开源库，助力开发者轻松编写出更好的黑盒测试程序，并推广普及。

## 即刻开始

1. 从 [GitHub Releases](https://github.com/kisushotto-osinosinobu/test-p5/releases/latest) 下载 Windows x64 的 EXE。
2. 将 EXE 放在可写目录，双击启动。程序已内置 OCR 模型和运行库。
3. 在雷电模拟器 9 安装并登录 P5X，启用本地 ADB 调试并使用 1280×720 分辨率。在程序中勾选任务，再点击 **Link Start!**。若自动连接失败，在开始唤醒设置中选择雷电安装目录下的 `adb.exe` 和目标设备。

程序的属性页显示桌面版本和 Git 提交号。

本项目桌面工作台：[IDEA 打开、图形界面使用和后续开发步骤](./docs/zh_cn/develop/desktop_gui.md)。
架构边界和后续任务开发流程见[桌面架构说明](./docs/zh_cn/develop/architecture.md)。
源码安装、打包及雷电实机验收见 [Windows 桌面构建](./docs/zh_cn/develop/windows_build.md)。

第一个游戏流程：[开始唤醒](./docs/zh_cn/develop/wakeup.md)。

本项目开发第一步：[连接雷电模拟器并截图验证](./docs/zh_cn/develop/connect_ldplayer.md)。

请阅读 [如何开发](./docs/zh_cn/develop/how_to_develop.md)。

向本模板仓库提交改动前，请阅读 [PR 规范](./docs/zh_cn/develop/pull_request_guidelines.md)。

## 生态共建

MAA 正计划建设为一类项目，而非舟的单一软件。

若您的项目依赖于 MaaFramework，我们欢迎您将它命名为 MaaXXX, MXA, MAX 等等。当然，这是许可而不是限制，您也可以自由选择其他与 MAA 无关的名字，完全取决于您自己的想法！

同时，我们也非常欢迎您提出 PR，在 [社区项目列表](https://github.com/MaaXYZ/MaaFramework#%E7%A4%BE%E5%8C%BA%E9%A1%B9%E7%9B%AE) 中添加上您的项目！

## 常见问题

请阅读 [常见问题](./docs/zh_cn/develop/faq.md)。

## 鸣谢

本项目由 **[MaaFramework](https://github.com/MaaXYZ/MaaFramework)** 强力驱动！

感谢 [MaaFramework 贡献者](https://github.com/MaaXYZ/MaaFramework/graphs/contributors)。
