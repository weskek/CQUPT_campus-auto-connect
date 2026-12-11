# 重庆邮电大学（研究生江南分院）校园网自动连接

Windows 后台校园网重连工具，适配登录地址 `http://192.168.200.2/`。检测到外网不可用时，通过独立的 Microsoft Edge 窗口操作校园网认证页面；网络恢复后回到后台监测。项目针对所示校园门户页面编写，不能保证适用于其他学校或认证系统。

## 功能

- 支持联通、移动、电信和教师账号类型。
- 连续检测失败后尝试网页认证；失败时持续重试，直到网络恢复或用户手动停止。
- 通过实际浏览器访问外网验证网络状态，不只依赖门户的“在线”显示。
- 使用当前 Windows 用户的 DPAPI 加密保存凭据；程序不会把密码写进源码或日志。
- 可选择 Windows 用户登录后自动启动。

## 快速开始

需要 Windows 10/11 64 位、Microsoft Edge 和 Python 3.10 或以上版本。

1. 下载或克隆本仓库。
2. 进入 `campus-auto-connect`，双击 `install-dependencies.cmd` 安装 Playwright 依赖。
3. 双击 `setup.cmd`，输入自己的账号和密码，并选择运营商。
4. 双击 `start.cmd` 启动后台监测；通过 `status.cmd` 查看状态，用 `stop.cmd` 停止。
5. 如需登录 Windows 后自动运行，可先确认后台启动正常，再运行 `enable-startup.cmd`。

Python 依赖固定在 [requirements.txt](campus-auto-connect/requirements.txt)；配置脚本会建立本地虚拟环境并生成 `runtime.json`。

## 直接下载使用

免 Python Windows 成品包已放在仓库中，普通用户不需要安装 Python，也不需要自行生成 ZIP：

- [下载免 Python Windows 版 v1.1.0](campus-distribution/releases/CampusConnect-Windows-x64-v1.1.0.zip)
- [查看使用说明](campus-distribution/使用说明.md)
- [查看 SHA256 校验值](campus-distribution/releases/SHA256SUMS.txt)

需要查看或修改源码时，直接进入本仓库的 [`campus-auto-connect/`](campus-auto-connect/) 目录。构建缓存、个人凭据与运行数据会被忽略；本目录中的公开成品 ZIP 则已随仓库提供。

## 隐私与使用边界

首次运行前请确认自己有权使用对应校园网账号，并遵守学校网络管理规定。凭据在本机通过 Windows DPAPI 加密；请不要把 `credentials.bin`、`runtime.json`、运行日志或个人账号信息上传到公开仓库。门户使用 HTTP 时，认证传输仍受门户本身协议限制。

程序仅负责认证页面操作，不能自动选择或修复 Wi-Fi/网线，也无法处理校园网络故障、欠费、终端数量限制、验证码或门户改版。电脑关机、休眠或程序被系统终止时，后台任务无法继续。

## 仓库结构

- `campus-auto-connect/`：程序源码、Windows 启动脚本和安装说明。
- `campus-distribution/`：发行包构建脚本、模板和面向使用者的说明。
- `LICENSE`：MIT License。

## 许可证

本项目按 MIT License 发布，详见 [LICENSE](LICENSE)。
