# 宿主平台后端

[English](platforms.md) | 简体中文

Windows 和 Linux x64 分别提供安装流程。[Linux 指南](linux.zh.md)列出了依赖和验收命令。macOS 支持尚未完成。

Linux 开发版在 WSL 1 的 Ubuntu 24.04 x86_64 中使用 Xvfb 和 Mesa llvmpipe 验证。尚未验证原生桌面 GPU 渲染和 Wayland。

| 能力 | Windows | Linux | macOS |
|---|---|---|---|
| 宿主文件锁 | `msvcrt` 字节锁 | POSIX `flock` | POSIX `flock`，未实机验证 |
| 私有路径与环境 | AppData/cache/temp | HOME/XDG/temp | 兼容 HOME/Library 的布局，未实机验证 |
| 可执行文件定位 | Windows 文件名 | LinuxBSD 文件名 | macOS 文件名，应用包封装待实现 |
| 所属 worker 进程树 | Job Object、挂起启动及关闭清理 | 每个工作进程由独立的子进程收割器管理 | 未实现 |
| 原生诊断服务 | 已实现并验证 | WSL 中 GCC 无渲染构建及原生通信实测通过 | 共用 POSIX 实现，未实机验证 |
| 无窗口渲染场景会话 | 已实现并验证 | Xvfb 与 OpenGL | 待实现 |
| 原生服务构建配置 | Visual Studio | GCC/Clang 无渲染配置 | Apple 工具链配置，未实机验证 |
| 完整 Editor 安装分发 | Windows 安装包流程 | 开发版 tar.gz 包，联网安装 | 待实现 |

`host_platform.py` 通过 Windows 或 POSIX 适配器选择宿主能力。共用调度、资源事务和会话代码使用这些能力，不直接导入系统 DLL 或文件锁 API。Windows 进程所有权实现在 `owned_process_windows.py`；`owned_process.py` 保留共用进程接口、取消/截止时间循环及输出限制。资源验证和诊断 STDIO 客户端也使用所属进程接口。

文件锁需要互斥同一进程内独立打开的文件及其他进程的竞争，持锁流关闭时释放。POSIX 使用 `flock`，不使用关闭其他描述符时释放行为不同的进程关联记录锁。该机制协调协作式本地写入者，不承诺任意网络文件系统或不参与互斥的编辑器具有相同语义。

worker 使用私有用户数据、缓存和临时路径。Linux 使用 HOME/XDG 环境变量；macOS 通过 worker 用户数据目录内的私有 HOME 派生 Library 路径，与 Godot 的 OS 后端一致。POSIX 复制保留可执行权限。宿主命名辅助函数选择源码构建的文件名，不负责安装缺失的二进制或组装 macOS 应用包。

Linux 在启动每条命令前由 `owned_process_linux.py` 注册独立的子进程收割器。控制套接字断开时，监督进程负责终止并回收后代进程，包括另起会话的子进程。任务日志中的 PID 指向监督进程。工作进程清除桌面显示环境变量，图形任务使用独立的 Xvfb 服务并关闭 TCP 监听。

各宿主执行 `python agent/tools/verify_host_platform.py`，检查共用模块导入、文件锁、私有目录及所有权边界。Windows 运行回归还需覆盖真实场景、渲染、取消和后代进程。POSIX 工具层测试不替代这些运行验收，macOS 必须在真实 macOS 环境中验证。

## 原生通信后端

`AgentPlatform` 提供手动复位的唤醒信号和有界等待。Windows 使用内核事件，并在需要时处理消息队列；POSIX 使用非阻塞、执行时关闭的管道和 `poll`，等待被信号中断时仍保留原截止时间。TCP 暴露读写就绪需求，不把系统套接字类型泄漏到共用分派。STDIO 通过后端工厂创建：Windows 保留可取消的管道线程，POSIX 使用非阻塞描述符及独立取消唤醒。接收端关闭和输出超限均明确返回失败。

`build_native.py` 选择当前桌面宿主工具链，其无渲染诊断配置不替代完整 Editor。`verify_native_platform.py --binary PATH --output DIRECTORY` 检查相同通信契约，包括独立 WebSocket 客户端。
