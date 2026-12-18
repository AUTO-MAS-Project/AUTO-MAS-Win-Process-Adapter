<!-- auto-mas:i18n
{
  "display_name_i18n": {
    "de_DE": "Windows-Prozessadapter",
    "sv_SE": "Windows-processadapter",
    "zh_TW": "通用 Windows 程序適配",
    "zh_CN": "通用 Windows 进程适配",
    "en": "Windows Process Adapter",
    "ja": "Windows プロセスアダプター"
  },
  "description_i18n": {
    "de_DE": "Verwaltet Windows-Prozesse.",
    "sv_SE": "Hantera Windows-processer.",
    "zh_TW": "通用 Windows 程序適配",
    "zh_CN": "通用 Windows 进程适配",
    "en": "Windows Process Adapter",
    "ja": "Windows プロセスアダプター"
  },
  "tags_i18n": {
    "de_DE": ["Spiel","Prozess"],
    "sv_SE": ["Spel","Process"],
    "zh_TW": ["遊戲","程序"],
    "zh_CN": [
      "游戏",
      "进程"
    ],
    "en": [
      "game",
      "process"
    ],
    "ja": [
      "ゲーム",
      "プロセス"
    ]
  }
}
-->

# Windows 通用进程游戏适配

将一个游戏可执行文件登记为稳定游戏目标，集中管理启动、关闭、窗口操作和设备占用。
可单独指定启动器、启动参数及工作目录；按完整目标路径控制进程。
游戏离线时仍保留设备身份。插件不会执行游戏内任务或判断代理结果。

## 安装与发布

发行包为 `auto-mas-win-process-adapter`，插件 ID 为 `win_process_adapter`。
适用于 Python 3.12，宿主 SDK 版本须与 [pyproject.toml](pyproject.toml) 中的 `auto-mas-core` 依赖一致。
通过插件市场安装时由宿主提供 core，独立安装时需要提供兼容的 SDK wheel。

在 [PyPI 项目设置](https://pypi.org/manage/project/auto-mas-win-process-adapter/settings/publishing/) 核对可信发布者。
项目名填 `auto-mas-win-process-adapter`，仓库所有者填 `AUTO-MAS-Project`，仓库名填 `auto-mas-plugin-game-win-process`，工作流文件名填 `publish.yml`，环境名填 `pypi`。

默认分支和 PR 按插件声明匹配主仓的 `sdk/v*` 标签，验证构建和安装。手动运行 `publish.yml` 进行双平台严格验收，不上传。发布时，在默认分支的提交上打与 `pyproject.toml` 版本一致的 `v` 标签并推送；GitHub Actions 通过 Trusted Publishing 上传分发包。
