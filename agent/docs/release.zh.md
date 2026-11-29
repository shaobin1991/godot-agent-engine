# Windows 开发者预览版

[English](release.md) | 简体中文

当前源码面向`0.1.0-alpha.2`：Windows x64、可信本地工程和外部STDIO MCP宿主，默认15个补充工具，旧诊断功能显式开启。已有alpha.1包仍是旧模式；新ZIP需要当前输入对应的完整发布回归，源码修改不会更新旧包。运行包包含完整编辑器、可选诊断服务、Python工具、固定Node工具、Python离线依赖与声明，不含源码历史、编译器、游戏资产、导出模板或本地配置。

## 准备候选包

按[构建与使用](../README.zh.md)构建编辑器及服务，安装锁定的 Node 依赖，然后执行：

```powershell
.venv\Scripts\python.exe agent/tools/verify_release.py
.venv\Scripts\python.exe agent/tools/package_release.py
```

回归脚本串行执行、保留日志，遇到首个失败停止。首次窗口隐藏检查在非活动桌面执行，并清理所属进程。`--resume` 仅在记录的工具、worker、锁文件和程序输入完全相同时复用已通过检查；不能代替目标宿主验收。

打包脚本要求当前输入对应的回归通过，下载固定版本 Python wheel，要求 npm audit 通过，按明确目录清单及四个可执行文件构建 ZIP，再核对 CRC 和逐文件摘要。未提交源码会明确记录，不冒充干净的 tag 构建。ZIP 和 SHA-256 文件位于已忽略的 `agent/artifacts/release-package/`。

解压到新的固定验收目录，不复制源码环境里的 `.venv` 或本地配置，运行 `setup-release.bat --check` 和 `setup-release.bat --verify`。成功只证明该机器上干净目录安装与 SDK 客户端调用通过，不证明另一台电脑的运行环境、驱动和防护行为。重复验收沿用固定目录；程序被隔离时不通过搬目录绕过检测。

## 示例证明什么

`release_smoke.py`通过上游MCP添加节点并保存修改后的场景，再用默认扩展打开同一个结果，检查新增节点属性、动作输入、精确步进、PNG像素变化和快照画面恢复。真实场景setter拒绝一次组合修改，验证声明状态回滚，不使用实验工具。上游编辑完成后的源文件及缓存必须保持不变；图像与结果存放在忽略产物中。

上游工具仍固定为 `@coding-solo/godot-mcp` 0.1.1，SDK 和 Zod 通过 overrides 分别固定为 1.32.2、4.6.7。修改时重新生成锁文件并复验。对应通告为 [SDK DNS rebinding](https://github.com/advisories/GHSA-w48q-cv73-mx4w)、[SDK 重定向处理](https://github.com/advisories/GHSA-6prh-2h8m-c8cw)和 [Zod 资源消耗](https://github.com/advisories/GHSA-mrhx-c7xc-m3w5)。DNS 问题明确不影响 STDIO；发行包仍更新受影响依赖，而不是默默沿用旧锁。

## 正式公开前还需验收

使用一个支持的模型 MCP 宿主实际接收图像，在另一台 Windows 机器或用户环境重复安装，审查已知问题和声明，并确定源码版本/tag及发布摘要。代码签名和自动发布 CI 可以后续补充；未签名状态应明确说明。这些脚本不推送、不打 tag、不创建 GitHub Release，也不修改客户端配置。

候选包实现进仓库；带日期的结果、机器报告和截图放在忽略产物或外部本地记录中。用户安装及恢复步骤见[发行包说明](../release/README.zh.md)。
