"""在真实 Edge 中路由模拟门户，测试表单、注销和外网恢复；不访问真实校园网。"""
import sys
from pathlib import Path
import unittest
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import browser_login as b

LOGIN_HTML = '''<!doctype html><meta charset="utf-8">
<!--Dr.COMWebLoginID_0.htm-->
<script>var authsuccess='Dr.COMWebLoginID_3.htm';</script>
<form name="f1" method="post" action="/submit">
<input type="radio" name="network" value="@xyw" checked>教师
<input type="radio" name="network" value="@unicom">联通
<input name="DDDDD"><input type="password" name="upass">
<input type="checkbox" name="C1">同意
<input type="checkbox" name="savePassword" checked>保存密码
<input type="submit" value="登录"></form>'''
ONLINE_HTML = '''<!doctype html><meta charset="utf-8"><form action="/logout">
<input type="submit" name="logout" value="注销"></form>'''


class BrowserFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(channel='msedge', headless=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()

    def setUp(self):
        self.context = self.browser.new_context()
        self.external_online = False
        self.start_stale = False
        self.recover_after_submit = True
        self.submitted = []
        self.logout_count = 0
        self.context.route('**/*', self.route)

    def tearDown(self):
        self.context.close()

    def route(self, route):
        url = urlsplit(route.request.url)
        if url.hostname == '192.168.200.2':
            if url.path == '/submit':
                self.submitted.append(parse_qs(route.request.post_data or ''))
                self.external_online = self.recover_after_submit
                html = ONLINE_HTML
            elif url.path == '/logout':
                self.logout_count += 1
                self.start_stale = False
                html = LOGIN_HTML
            else:
                html = ONLINE_HTML if self.start_stale else LOGIN_HTML
            route.fulfill(status=200, content_type='text/html; charset=utf-8', body=html)
        elif url.hostname == 'connectivitycheck.platform.hicloud.com':
            route.fulfill(status=204 if self.external_online else 503, body='')
        elif url.hostname == 'www.baidu.com':
            route.fulfill(status=200 if self.external_online else 503, body='baidu' if self.external_online else 'offline')
        else:
            route.abort()

    def run_flow(self):
        return b.run_portal_flow(self.context, {'account': 'demo@unicom', 'password': 'dummy'},
                                 {'browser_timeout_seconds': 5, 'browser_verify_seconds': 1})

    def test_real_dom_click_selects_unicom_and_confirms_external_network(self):
        self.assertEqual(self.run_flow(), 'online')
        self.assertEqual(len(self.submitted), 1)
        values = self.submitted[0]
        self.assertEqual(values['network'], ['@unicom'])
        self.assertEqual(values['DDDDD'], ['demo'])
        self.assertEqual(values['upass'], ['dummy'])
        self.assertIn('C1', values)
        self.assertNotIn('savePassword', values)

    def test_browser_online_does_not_submit_or_logout(self):
        self.external_online = True
        self.start_stale = True
        self.assertEqual(self.run_flow(), 'online')
        self.assertEqual(self.submitted, [])
        self.assertEqual(self.logout_count, 0)

    def test_stale_session_is_logged_out_before_login(self):
        self.start_stale = True
        self.assertEqual(self.run_flow(), 'online')
        self.assertEqual(self.logout_count, 1)
        self.assertEqual(len(self.submitted), 1)

    def test_portal_success_without_external_network_is_failure(self):
        self.recover_after_submit = False
        with self.assertRaises(b.BrowserLoginError):
            self.run_flow()
        self.assertEqual(len(self.submitted), 1)

    def test_credentials_are_never_filled_on_other_host(self):
        page = self.context.new_page()
        page.goto('https://www.baidu.com/')
        with self.assertRaises(b.BrowserLoginError):
            b.ensure_gateway(page)


if __name__ == '__main__':
    unittest.main()
