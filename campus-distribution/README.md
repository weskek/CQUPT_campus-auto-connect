# 校园网自动连接发行包

用户使用说明见 [使用说明.md](使用说明.md)。最终可分享文件位于 releases 文件夹。给其他人时发送干净的 ZIP，不要发送 campus-auto-connect 中已配置的个人运行目录。

本目录保留打包脚本和模板；临时构建环境、构建缓存和验证环境在发行验证后删除。

## 重新构建

在本目录使用 64 位 Python 3.10+ 建立隔离环境并安装 requirements-build.txt：

```powershell
python -m venv .build-env
.\.build-env\Scripts\python.exe -m pip install -r requirements-build.txt
.\.build-env\Scripts\python.exe -m PyInstaller --noconfirm --onedir --console --name CampusConnect --collect-all playwright --noupx --distpath .build/frozen --workpath .build/analysis --specpath .build ../campus-auto-connect/campus_connect.py
.\.build-env\Scripts\python.exe -B build_packages.py prepare
```

对 packages 中两个目录执行验证。清理验证生成的 credentials.bin、runtime.json、日志、锁文件、stop.flag 和 .venv，确认所有测试进程已退出，然后执行：

```powershell
.\.build-env\Scripts\python.exe -B build_packages.py archive
```

脚本使用文件白名单准备发行目录，压缩前拒绝个人运行数据和环境缓存，压缩后检查 ZIP 内容完整性并生成 SHA256SUMS.txt。它不会复制本人的凭据或固定 Conda 路径。
