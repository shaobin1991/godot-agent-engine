# 收集诊断信息

[English](support.md) | 简体中文

在已安装的运行包或已配置的源码环境中执行：

```powershell
.venv\Scripts\python.exe agent/tools/collect_diagnostics.py
```

命令在 `agent/artifacts/diagnostics/`（或配置的外部产物根目录）生成新 ZIP，包含系统/架构、Python/Node 版本、四个随包程序摘要和已知检查的有界状态摘要，不会自动上传。

默认不收集日志、工程源码、客户端/本地配置、环境变量、图像、模型对话和资源备份。需要附带近期日志片段时显式执行：

```powershell
.venv\Scripts\python.exe agent/tools/collect_diagnostics.py --include-logs
```

最多包含八份已知会话/任务/服务日志，每份限制末尾 128 KiB。疑似凭据行、本地路径和 URL 会脱敏，但无法识别所有任意秘密，分享前仍应检查 ZIP。重定向文件会跳过，日志使用编号文件名，已有输出包不会覆盖；可用 `--output 新路径.zip` 指定位置。

反馈问题时说明包版本、客户端版本、调用的工具/操作、预期与实际结果，以及生成示例能否复现。只分享检查后的诊断包，私有工程资产和原始模型对话另行保留。
