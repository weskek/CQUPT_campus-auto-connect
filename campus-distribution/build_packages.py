"""从明确的文件白名单生成干净发行目录和 ZIP，不复制使用者运行数据。"""
import argparse
import hashlib
import importlib.metadata
from pathlib import Path
import shutil
import sys
import zipfile

BASE = Path(__file__).resolve().parent
APP = BASE.parent / 'campus-auto-connect'
VERSION = '1.1.0'
PACKAGES = BASE / 'packages'
RELEASES = BASE / 'releases'
SOURCE_NAME = f'CampusConnect-source-v{VERSION}'
BINARY_NAME = f'CampusConnect-Windows-x64-v{VERSION}'
FORBIDDEN = {'credentials.bin', 'credentials.tmp', 'runtime.json', 'instance.lock', 'watchdog.lock', 'stop.flag'}
ACTIONS = {
    '1-配置账号密码': 'Setup', '2-后台启动': 'Start', '3-查看运行状态': 'Status',
    '4-停止程序': 'Stop', '5-单次重连测试': 'Once', '6-启用开机启动': 'EnableStartup',
    '7-取消开机启动': 'DisableStartup', '8-环境检查': 'SelfTest', '9-仅检测网络': 'Check',
    'setup': 'Setup', 'start': 'Start', 'status': 'Status', 'stop': 'Stop',
    'test-once': 'Once', 'check-only': 'Check', 'enable-startup': 'EnableStartup',
    'disable-startup': 'DisableStartup',
}


def common_assets(folder, source=False):
    folder.mkdir(parents=True, exist_ok=True)
    for name in ['manage.ps1', 'install.ps1']:
        text = (BASE / 'templates' / name).read_text(encoding='utf-8-sig')
        (folder / name).write_text(text, encoding='utf-8-sig')
    shutil.copyfile(APP / 'config.json', folder / 'config.json')
    (folder / 'requirements.txt').write_text('playwright==1.65.3\ngreenlet==3.5.6\n', encoding='ascii')
    manual = (BASE / '使用说明.md').read_text(encoding='utf-8')
    (folder / 'README.md').write_text(manual, encoding='utf-8-sig')
    (folder / '使用说明.txt').write_text(manual, encoding='utf-8-sig')
    for name, action in ACTIONS.items():
        script = ('@echo off\r\npowershell.exe -NoProfile -ExecutionPolicy Bypass -File '
                  '"%~dp0manage.ps1" -Action ' + action + '\r\npause\r\n')
        (folder / (name + '.cmd')).write_bytes(script.encode('ascii'))
    installer = ('@echo off\r\npowershell.exe -NoProfile -ExecutionPolicy Bypass -File '
                 '"%~dp0install.ps1"\r\npause\r\n')
    (folder / 'install-dependencies.cmd').write_bytes(installer.encode('ascii'))
    if source:
        (folder / '0-安装源码版依赖.cmd').write_bytes(installer.encode('ascii'))
    (folder / 'VERSION.txt').write_text(VERSION + '\n', encoding='ascii')


def add_notices(folder):
    notices = [f'CampusConnect {VERSION}', 'Bundled/runtime third-party components:',
               'Python 3.10.18 - https://www.python.org/',
               'Playwright 1.65.3 - https://playwright.dev/',
               'greenlet 3.5.6 - https://greenlet.readthedocs.io/',
               'Playwright includes its Node.js driver; upstream licenses remain included in its driver directory.',
               'Built with PyInstaller 6.22.3 - https://pyinstaller.org/',
               'See third-party-licenses and the bundled driver directory for upstream notices.']
    (folder / 'THIRD-PARTY-NOTICES.txt').write_text('\n'.join(notices) + '\n', encoding='utf-8')
    target = folder / 'third-party-licenses'
    target.mkdir(exist_ok=True)
    for dist_name in ['playwright', 'greenlet']:
        distribution = importlib.metadata.distribution(dist_name)
        for relative in distribution.files or []:
            if '.dist-info/' in str(relative).replace('\\', '/') and ('license' in relative.name.lower() or 'copying' in relative.name.lower()):
                original = Path(distribution.locate_file(relative))
                if original.is_file():
                    shutil.copyfile(original, target / (dist_name + '-' + original.name))
    python_license = Path(sys.base_prefix) / 'LICENSE.txt'
    if python_license.is_file():
        shutil.copyfile(python_license, target / 'Python-LICENSE.txt')


def prepare():
    source = PACKAGES / SOURCE_NAME
    binary = PACKAGES / BINARY_NAME
    if source.exists() or binary.exists():
        raise RuntimeError('发行目录已存在，请先完成验证或手动清理确认的构建目录。')
    common_assets(source, source=True)
    for name in ['campus_connect.py', 'browser_login.py']:
        shutil.copyfile(APP / name, source / name)
    tests = source / 'tests'
    tests.mkdir()
    for path in (APP / 'tests').glob('test_*.py'):
        shutil.copyfile(path, tests / path.name)
    frozen = BASE / '.build' / 'frozen' / 'CampusConnect'
    if not (frozen / 'CampusConnect.exe').is_file():
        raise RuntimeError('尚未完成 EXE 构建。')
    shutil.copytree(frozen, binary)
    common_assets(binary)
    add_notices(source)
    add_notices(binary)
    print('干净发行目录已生成。')


def archive():
    RELEASES.mkdir(exist_ok=True)
    checksums = []
    for name in [BINARY_NAME, SOURCE_NAME]:
        folder = PACKAGES / name
        paths = sorted(p for p in folder.rglob('*') if p.is_file())
        for path in paths:
            relative = path.relative_to(folder)
            if path.name in FORBIDDEN or path.name.startswith(('campus.log', 'watchdog.log')) or '.venv' in relative.parts or '__pycache__' in relative.parts:
                raise RuntimeError('发行目录含运行数据或环境缓存：' + str(relative))
        archive_path = RELEASES / (name + '.zip')
        with zipfile.ZipFile(archive_path, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for path in paths:
                archive.write(path, path.relative_to(PACKAGES))
        with zipfile.ZipFile(archive_path) as archive:
            bad = archive.testzip()
            if bad:
                raise RuntimeError('压缩包校验失败：' + bad)
        digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
        checksums.append(digest + '  ' + archive_path.name)
        print(archive_path.name, f'{archive_path.stat().st_size / 1024**2:.1f} MiB', 'files:', len(paths))
    (RELEASES / 'SHA256SUMS.txt').write_text('\n'.join(checksums) + '\n', encoding='ascii')
    shutil.copyfile(BASE / '使用说明.md', RELEASES / '使用说明.md')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['prepare', 'archive'])
    args = parser.parse_args()
    prepare() if args.action == 'prepare' else archive()
