# 构建档位检查

[English](capabilities.md) | 简体中文

这是维护者使用的构建档位回归诊断，不是额外用户配置步骤。正常 MCP 配置统一选择完整编辑器，预览工作器自动检查所需类。手动只读诊断方式如下：

```powershell
.venv\Scripts\python.exe agent/tools/inspect_engine.py --binary bin/godot.windows.editor.x86_64.agent_editor.exe --requirements agent/examples/engine-requirements.json
```

输入声明必需的类、物理维度及可选的导出模板文件名：

```json
{"classes": ["Node3D"], "physics": ["2d", "3d"], "export_templates": ["web_nothreads_release.zip"]}
```

各字段均可省略，每个列表最多 64 个不重复字符串。模板必须是单独的 `.zip` 或 `.exe` 文件名。`--templates-dir` 可覆盖模板根目录，工具会检查其下对应引擎版本的子目录。不指定时，按 Windows Godot 的默认数据目录或可执行文件旁的自包含 `editor_data` 目录查找。

JSON 报告包含实际二进制路径与哈希、引擎元数据、必需类是否存在、默认物理配置、重力探针、物理回调中的实际积分状态类名和模板文件状态。本地构建清单中的可执行文件哈希匹配时，才附上其记录的源码提交、构建选项及编译生成的模块清单。没有匹配清单时，`enabled_modules` 保持 null；注册类本身不能代表完整模块列表。

工具在已忽略的产物目录生成空工程并启动临时进程，不加载用户工程或执行其脚本。有 GDScript 时，以 headless 探针检查 2D/3D 刚体是否受重力移动；没有 GDScript 时，若不能确认缺少后端，则物理执行保持未验证。完整编辑器的独立验证还会检查地面碰撞与资源操作。

| 状态 | 退出码 | 含义 |
|---|---|---|
| `compatible` | 0 | 请求的类和重力检查通过 |
| `missing` | 2 | 必需的类、物理能力或模板缺失 |
| `unverified` | 3 | 必需执行无法检查，或模板存在但导出和源码兼容性尚未验证 |

模板文件存在不代表对应源码构建匹配或已成功导出。工具不安装模板、不执行导出；检查的是二进制默认配置，不是工程自定义设置或玩法。headless 预检不能代替实际图形绘制检查。

构建原生服务和完整编辑器后运行 `agent/tools/verify_engine_preflight.py`，验证类/物理差异、非法要求、缺失及未验证模板。若存在可选精简预览编辑器，也验证其差异；否则报告明确记录 `not_built`。运行发行包不要求构建精简档位。
