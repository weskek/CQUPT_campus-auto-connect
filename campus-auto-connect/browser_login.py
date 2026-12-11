"""通过真实 Edge 页面完成认证；不保存浏览器用户数据或登录截图。"""
import time
from urllib.parse import urlsplit

GATEWAY = 'http://192.168.200.2/'


class BrowserLoginError(Exception):
    pass


def check_stopped(stop_requested):
    if stop_requested():
        raise BrowserLoginError('收到停止请求，已取消浏览器登录')


def ensure_gateway(page):
    if urlsplit(page.url).hostname != '192.168.200.2':
        raise BrowserLoginError('页面跳转到了其他地址，未向该页面填写账号密码')


def browser_has_internet(context, timeout_ms=5000):
    """从实际浏览器访问 HTTPS，拒绝将认证页或错误页当作外网。"""
    probe = context.new_page()
    try:
        for url, status, expected in (
            ('https://connectivitycheck.platform.hicloud.com/generate_204', 204, b''),
            ('https://www.baidu.com/', 200, b'baidu'),
        ):
            responses = []
            listener = lambda response: responses.append(response)
            probe.on('response', listener)
            try:
                try:
                    response = probe.goto(url, wait_until='domcontentloaded', timeout=timeout_ms)
                except Exception:
                    # Chromium 对 204 导航可能报告 ERR_ABORTED，但 HTTPS 响应已收到。
                    response = next((r for r in responses if r.url == url and r.status == 204), None)
                if response is None or response.status != status:
                    continue
                # 浏览器自动跟随跳转，所以还需校验最终域名。
                if urlsplit(response.url).hostname != urlsplit(url).hostname:
                    continue
                if status == 204 or expected in response.body():
                    return True
            except Exception:
                continue
            finally:
                probe.remove_listener('response', listener)
        return False
    finally:
        probe.close()


def run_portal_flow(context, credentials, settings, stop_requested=lambda: False):
    import logging
    page = context.new_page()
    page.set_default_timeout(settings.get('browser_timeout_seconds', 30) * 1000)
    page.on('dialog', lambda dialog: dialog.accept())
    check_stopped(stop_requested)
    logging.info('打开 Edge 校园网认证页面')
    page.goto(GATEWAY, wait_until='domcontentloaded')
    # 给门户脚本生成表单/在线状态的时间；不能使用 HTML 模板名称判断在线。
    page.wait_for_function('''() => [...document.querySelectorAll(
        'form[name="f1"] input[name="DDDDD"], input[name="logout"], button[name="logout"]'
    )].some(el => el.getClientRects().length > 0)''')
    check_stopped(stop_requested)
    if browser_has_internet(context):
        logging.info('浏览器确认外网正常，无需重新登录')
        return 'online'
    page.bring_to_front()
    username = page.locator('form[name="f1"] input[name="DDDDD"]:visible').first
    if not username.is_visible():
        # 上一次直接认证留下在线会话，但无外网时，按网页操作重建会话。
        logout = page.locator('input[name="logout"]:visible, button[name="logout"]:visible').first
        if not logout.is_visible():
            raise BrowserLoginError('页面未显示登录表单或注销按钮，需要检查当前认证页面')
        ensure_gateway(page)
        check_stopped(stop_requested)
        logging.info('页面显示已登录但外网不通，通过网页注销后重新认证')
        logout.click()
        page.wait_for_function('''() => [...document.querySelectorAll(
            'form[name="f1"] input[name="DDDDD"], .layui-layer-btn0'
        )].some(el => el.getClientRects().length > 0)''')
        confirmation = page.locator('.layui-layer-btn0:visible').first
        if confirmation.is_visible():
            confirmation.click()
        username.wait_for(state='visible')
    ensure_gateway(page)
    check_stopped(stop_requested)
    carrier = credentials.get('carrier', '@unicom')
    if carrier not in ('@unicom', '@cmcc', '@telecom', '@xyw'):
        raise BrowserLoginError('加密凭据中的运营商选项无效，请重新运行账号配置')
    carrier_option = page.locator('input[name="network"][value="' + carrier + '"]:visible').first
    if not carrier_option.is_visible():
        raise BrowserLoginError('认证页面没有显示所选运营商选项，请重新检查门户页面')
    carrier_option.check()
    account = credentials['account'].strip()
    for suffix in ('@unicom', '@cmcc', '@telecom', '@xyw'):
        account = account.removesuffix(suffix)
    username.fill(account)
    page.locator('form[name="f1"] input[name="upass"]:visible').first.fill(credentials['password'])
    agree = page.locator('form[name="f1"] input[name="C1"]:visible').first
    if agree.is_visible():
        agree.check()
    save = page.locator('form[name="f1"] input[name="savePassword"]:visible').first
    if save.is_visible():
        save.uncheck()
    ensure_gateway(page)
    check_stopped(stop_requested)
    carrier_name = {'@unicom': '联通', '@cmcc': '移动', '@telecom': '电信', '@xyw': '教师'}[carrier]
    logging.info('已选择%s并填写凭据，点击网页登录', carrier_name)
    page.locator('form[name="f1"] input[type="submit"]:visible, form[name="f1"] button[type="submit"]:visible').first.click()
    deadline = time.monotonic() + settings.get('browser_verify_seconds', 45)
    while time.monotonic() < deadline:
        check_stopped(stop_requested)
        page.wait_for_timeout(1000)
        if browser_has_internet(context):
            logging.info('浏览器登录后已验证外网恢复')
            return 'online'
        page.bring_to_front()
    raise BrowserLoginError('已完成网页操作，但浏览器仍无法访问外网；将冷却后重试')


def login_in_browser(credentials, settings, stop_requested=lambda: False):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise BrowserLoginError('缺少 Playwright，请运行 install-dependencies.cmd') from None
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                channel='msedge', headless=False,
                args=['--no-first-run', '--disable-save-password-bubble'],
                timeout=settings.get('browser_timeout_seconds', 30) * 1000,
            )
            try:
                # 非持久化上下文，不读取日常 Edge 资料，也不把认证 cookie 写入用户资料。
                context = browser.new_context(accept_downloads=False)
                try:
                    return run_portal_flow(context, credentials, settings, stop_requested)
                finally:
                    context.close()
            finally:
                browser.close()
    except BrowserLoginError:
        raise
    except Exception:
        # Playwright 的异常详情可能包含 fill() 值或带密码的 URL，不能输出原文。
        raise BrowserLoginError('Edge 页面操作未完成，请检查网关是否可达或是否出现验证码') from None
