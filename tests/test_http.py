"""Real HTTP server + real handlers; only Google is fake."""
import hashlib
import http.client
import json
import shutil
import tempfile
import threading
import unittest
import urllib.parse
from pathlib import Path

from fakes import CLIENT_JSON, FakeGog, FakeGoogle

import server


def start(env):
    fake = FakeGoogle()
    config = server.Config({'GOOGLE_SIGNIN_SERVICE': 'off', **env})
    app = server.App(config, transport=fake)
    app.broker.gog = FakeGog()
    srv, app = server.serve(config, app)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, app, fake


class Client:
    def __init__(self, port, host=None, origin=None):
        self.port, self.host = port, host or f'127.0.0.1:{port}'
        self.origin = origin or f'http://{self.host}'
        self.cookie = self.csrf = None

    def send(self, method, path, body=None, headers=None, browser=True):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        h = {'Host': self.host}
        if browser:
            if self.cookie:
                h['Cookie'] = self.cookie
            if method == 'POST':
                h.update({'Origin': self.origin, 'Sec-Fetch-Site': 'same-origin', 'X-CSRF-Token': self.csrf or ''})
        h.update(headers or {})
        raw = None
        if body is not None:
            raw = json.dumps(body).encode()
            h['Content-Type'] = 'application/json'
        conn.request(method, path, raw, h)
        response = conn.getresponse()
        data = response.read()
        cookie = response.getheader('Set-Cookie')
        conn.close()
        try:
            value = json.loads(data)
        except ValueError:
            value = data.decode('utf-8', 'replace')
        return response.status, value, cookie

    def bootstrap(self, extra=None):
        status, value, cookie = self.send('POST', '/api/session', {}, {'X-Wizard-Request': 'bootstrap', **(extra or {})})
        assert status == 201, value
        self.cookie, self.csrf = cookie.split(';')[0], value['csrf']
        return cookie

    def mcp(self, name, args=None, headers=None):
        status, value, _ = self.send('POST', '/mcp', {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': name, 'arguments': args or {}}},
                                     headers, browser=False)
        assert status == 200, value
        return value['result']['structuredContent']


class LoopbackOwner(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.grants_file = Path(cls.dir) / 'grants.json'
        cls.srv, cls.app, cls.fake = start({'PORT': '0', 'DATA_DIR': cls.dir + '/data', 'GOOGLE_DEV_MODE': 'loopback-single-owner',
                                            'WIZARD_GRANTS_FILE': str(cls.grants_file)})
        cls.port = cls.srv.server_address[1]
        # The server learns its port only after binding; rebuild the host lists for tests.
        config = cls.app.config
        config.port = cls.port
        config.local_hosts = {f'127.0.0.1:{cls.port}', f'localhost:{cls.port}'}
        config.trusted_hosts = set(config.local_hosts)
        config.trusted_origins = {f'http://{h}' for h in config.local_hosts}
        cls.owner = Client(cls.port)
        cls.owner.bootstrap()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def connect(self, sub, email, ops):
        status, value, _ = self.owner.send('POST', '/api/oauth/start', {'operations': ops})
        self.assertEqual(status, 200, value)
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(value['authorization_url']).query))
        self.assertEqual(query['redirect_uri'], f'http://127.0.0.1:{self.port}/oauth/callback')
        self.fake.last_nonce = query['nonce']
        self.fake.issue('code-' + sub, sub, email, sorted(query['scope'].split()))
        status, page, _ = self.owner.send('GET', '/oauth/callback?' + urllib.parse.urlencode({'state': query['state'], 'code': 'code-' + sub}))
        self.assertEqual(status, 200)
        self.assertIn('is connected', page)
        return self.owner.send('GET', '/api/oauth/status')[1]['result']['account']

    def test_1_setup_paste_connect_grant_and_agent_call(self):
        status, home, _ = self.owner.send('GET', '/api/home')
        self.assertEqual(status, 200)
        self.assertEqual(home['setup']['current'], 'project')
        status, saved, _ = self.owner.send('POST', '/api/setup/client', {'json': CLIENT_JSON})
        self.assertEqual(status, 200, saved)
        self.assertEqual(saved['check']['result'], 'ok')
        account = self.connect('111', 'owner@gmail.com', ['gmail.search', 'gmail.read'])

        # The agent sees the account and the services switched on for it, never a token.
        agent = Client(self.port)
        seen = agent.mcp('google_status')
        self.assertEqual(seen['accounts'][0]['email'], 'owner@gmail.com')
        self.assertEqual(seen['accounts'][0]['services'], [])  # the 0.1-style sign-in asked only for typed operations
        self.assertEqual(agent.mcp('google_run', {'args': ['gmail', 'search', 'lunch']})['error']['code'], 'service_off')
        # The owner switches Gmail on: Google has not been asked for it yet, so the page is told to ask.
        status, value, _ = self.owner.send('POST', f'/api/accounts/{account}/service', {'service': 'gmail', 'on': True})
        self.assertEqual((status, value['error']['code']), (409, 'consent_needed'))
        status, value, _ = self.owner.send('POST', '/api/oauth/start', {'account': account, 'services': ['gmail']})
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(value['authorization_url']).query))
        self.assertIn('https://www.googleapis.com/auth/gmail.modify', query['scope'].split())
        self.fake.last_nonce = query['nonce']
        self.fake.issue('code-111b', '111', 'owner@gmail.com', sorted(query['scope'].split()))
        status, page, _ = self.owner.send('GET', '/oauth/callback?' + urllib.parse.urlencode({'state': query['state'], 'code': 'code-111b'}))
        self.assertEqual(status, 200, page)
        status, home, _ = self.owner.send('GET', '/api/home')
        gmail = next(sv for sv in home['accounts'][0]['services'] if sv['id'] == 'gmail')
        self.assertEqual((gmail['granted'], gmail['on']), (True, True))
        found = agent.mcp('google_run', {'args': ['gmail', 'search', 'lunch']})
        self.assertEqual((found['account'], found['exit_code']), ('owner@gmail.com', 0))
        self.assertEqual(self.app.broker.gog.runs[-1]['roots'], ['gmail'])
        # Draft only: gog itself refuses sending, replying, forwarding and mail settings for agents.
        extra = self.app.broker.gog.runs[-1]['extra']
        self.assertIn('--gmail-no-send', extra)
        self.assertIn('gmail.settings', ''.join(extra))
        self.assertNotIn('--readonly', extra)
        for flag in ('--gmail-no-send=false', '--no-gmail-no-send', '--readonly=false', '--disable-commands='):
            refused = agent.mcp('google_run', {'args': ['gmail', 'send', '--to', 'a@example.com', flag]})
            self.assertEqual(refused['error']['code'], 'flag_refused', flag)
        # Switching it off stops the agent at once.
        status, _, _ = self.owner.send('POST', f'/api/accounts/{account}/service', {'service': 'gmail', 'on': False})
        self.assertEqual(status, 200)
        self.assertEqual(agent.mcp('google_run', {'args': ['gmail', 'search', 'lunch']})['error']['code'], 'service_off')
        self.assertEqual(agent.mcp('google_help')['commands'], [])
        # No response anywhere carries a token or the client secret.
        everything = json.dumps([home, seen, found, self.owner.send('GET', '/api/home')[1]])
        for secret in ('fake-secret-for-tests', 'rt-111', 'at-111'):
            self.assertNotIn(secret, everything)

    def test_2_apps_use_wizard_grants_or_an_access_key(self):
        token = 'grant-token-for-music-app'
        self.grants_file.write_text(json.dumps({'incoming': [{'from': 'music', 'sha256': hashlib.sha256(token.encode()).hexdigest()}], 'enforce': False}))
        app = Client(self.port)
        status, value, _ = app.send('GET', '/consumer/v1/status', headers={'X-Wizard-Grant': token}, browser=False)
        self.assertEqual((status, value['caller']), (200, 'app:music'))
        status, value, _ = app.send('POST', '/consumer/v1/call', {'operation': 'gmail.search'}, {'X-Wizard-Grant': token}, browser=False)
        self.assertEqual((status, value['error']['code']), (403, 'grant_required'))
        status, value, _ = app.send('GET', '/consumer/v1/status', headers={'X-Wizard-Grant': 'forged'}, browser=False)
        self.assertEqual(status, 401)
        status, made, _ = self.owner.send('POST', '/api/keys', {'client': 'app:planner'})
        status, value, _ = app.send('GET', '/consumer/v1/status', headers={'Authorization': 'Bearer ' + made['key']}, browser=False)
        self.assertEqual(value['caller'], 'app:planner')
        # Owner browser credentials never work on the app API.
        status, _, _ = app.send('GET', '/consumer/v1/status', headers={'Cookie': self.owner.cookie, 'Authorization': 'Bearer ' + made['key']}, browser=False)
        self.assertEqual(status, 403)

    def test_3_mcp_is_box_only(self):
        c = Client(self.port)
        for headers in ({'Origin': c.origin}, {'X-Forwarded-For': '1.2.3.4'}, {'Tailscale-User-Login': 'x@y'}, {'Cookie': 'wg_session=x'}):
            status, value, _ = c.send('POST', '/mcp', {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'}, headers, browser=False)
            self.assertEqual(status, 403, headers)
        status, value, _ = c.send('POST', '/mcp', {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'}, browser=False)
        names = {t['name'] for t in value['result']['tools']}
        # Agents never see mail_send (Draft only is the highest agent level; the owner sends from Mail).
        self.assertEqual(names, {'google_status', 'google_run', 'google_help', 'mail_search', 'mail_get', 'mail_draft', 'mail_update', 'mail_update_bulk',
                                 'calendar_list_events', 'calendar_create_event', 'calendar_update_event', 'calendar_delete_event',
                                 'calendar_respond', 'calendar_suggestions',
                                 'drive_search', 'drive_read', 'contacts_search'})  # Connected accounts sign-in (#20, always on)

    def test_3b_agents_cannot_send_and_only_the_owner_sets_the_level(self):
        token = 'grant-token-for-wizard-mail-app'
        self.grants_file.write_text(json.dumps({'incoming': [{'from': 'wizard-mail', 'sha256': hashlib.sha256(token.encode()).hexdigest()},
                                                             {'from': 'host:agent-service', 'sha256': hashlib.sha256(b'gateway-grant-token-123').hexdigest()}]}))
        c = Client(self.port)
        call = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'mail_send', 'arguments': {'draft_id': 'd1'}}}
        # An agent: MCP and the box-only /v1 mirror both refuse, also when it names itself after Mail or forges a grant.
        for headers in ({}, {'X-Wizard-Agent': 'wizard-mail'}, {'X-Wizard-Grant': 'forged-grant-token-000'},
                        {'X-Wizard-Grant': 'gateway-grant-token-123'}):
            status, value, _ = c.send('POST', '/mcp', call, headers, browser=False)
            self.assertEqual((status, value['result']['isError'], value['result']['structuredContent']['error']['code']),
                             (200, True, 'agent_send_refused'), headers)
            status, value, _ = c.send('POST', '/v1/mail_send', {'draft_id': 'd1'}, headers, browser=False)
            self.assertEqual((status, value['error']['code']), (403, 'agent_send_refused'), headers)
        # Mail with its grant (sent only for the owner's taps) passes the lock and reaches the account check.
        status, value, _ = c.send('POST', '/v1/mail_send', {'draft_id': 'd1'}, {'X-Wizard-Grant': token}, browser=False)
        self.assertNotEqual(value['error']['code'], 'agent_send_refused')
        # The level: the owner reads and sets it; agents and bearer callers cannot.
        status, value, _ = self.owner.send('GET', '/api/mail-settings')
        self.assertEqual((status, value['agent_access']['mail']), (200, 'draft_only'))
        self.assertEqual([x['id'] for x in value['agent_access']['levels']], ['no_access', 'read_only', 'draft_only'])
        status, _, _ = c.send('POST', '/api/agent-access', {'mail': 'read_only'}, browser=False)
        self.assertIn(status, (401, 403))
        status, _, _ = self.owner.send('POST', '/api/agent-access', {'mail': 'read_only'}, {'Authorization': 'Bearer x'})
        self.assertEqual(status, 403)
        status, _, _ = self.owner.send('POST', '/api/agent-access', {'mail': 'read_only'}, {'X-CSRF-Token': 'wrong'})
        self.assertEqual(status, 403)
        status, _, _ = self.owner.send('POST', '/api/agent-access', {'mail': 'draft_and_send'})
        self.assertEqual(status, 400)
        status, value, _ = self.owner.send('POST', '/api/agent-access', {'mail': 'read_only'})
        self.assertEqual((status, value['agent_access']['mail']), (200, 'read_only'))
        # This box has no Gmail account of its own, so an agent's draft goes to the Connected accounts sign-in
        # (wizard-google#20, always on), which is not linked in this test.
        status, value, _ = c.send('POST', '/v1/mail_draft', {'to': ['a@example.com'], 'body': 'x'}, browser=False)
        self.assertEqual((status, value['error']['code']), (503, 'connected_accounts_unavailable'))
        # A draft with a file is far over the ordinary body cap; it still reaches the tool.
        big = {'to': ['a@example.com'], 'body': 'x', 'attachments': [{'name': 'a.pdf', 'base64': 'QUFB' * 100_000}]}
        status, value, _ = c.send('POST', '/v1/mail_draft', big, browser=False)
        self.assertEqual((status, value['error']['code']), (503, 'connected_accounts_unavailable'))
        status, value, _ = c.send('POST', '/v1/mail_search', {'query': 'x' * 70_000}, browser=False)
        self.assertEqual((status, value['error']['code']), (413, 'body_size'))
        status, value, _ = self.owner.send('POST', '/api/agent-access', {'mail': 'draft_only'})
        self.assertEqual(value['agent_access']['mail'], 'draft_only')
        self.grants_file.write_text('{}')

    def test_3d_mail_attachment_is_owner_only(self):
        token = 'grant-token-for-wizard-mail-app'
        self.grants_file.write_text(json.dumps({'incoming': [{'from': 'wizard-mail', 'sha256': hashlib.sha256(token.encode()).hexdigest()},
                                                             {'from': 'host:agent-service', 'sha256': hashlib.sha256(b'gateway-grant-token-123').hexdigest()}]}))
        c = Client(self.port)
        call = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'mail_attachment', 'arguments': {'id': 'm1', 'part': '1'}}}
        for headers in ({}, {'X-Wizard-Agent': 'wizard-mail'}, {'X-Wizard-Grant': 'forged-grant-token-000'},
                        {'X-Wizard-Grant': 'gateway-grant-token-123'}):
            status, value, _ = c.send('POST', '/v1/mail_attachment', {'id': 'm1', 'part': '1'}, headers, browser=False)
            self.assertEqual((status, value['error']['code']), (403, 'owner_only'), headers)
            self.assertIn('Agents read mail as text', value['error']['message'])
            status, value, _ = c.send('POST', '/mcp', call, headers, browser=False)
            self.assertEqual(value['result']['structuredContent']['error']['code'], 'owner_only', headers)
            status, value, _ = c.send('GET', '/v1/status', headers=headers, browser=False)
            self.assertNotIn('mail_attachment', value['mail_calendar']['tools'], headers)
        status, value, _ = c.send('POST', '/mcp', {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'}, {'X-Wizard-Grant': token}, browser=False)
        self.assertNotIn('mail_attachment', {t['name'] for t in value['result']['tools']})  # never on MCP
        # Mail with its grant passes the lock and reaches the account check; its status lists the tool.
        status, value, _ = c.send('POST', '/v1/mail_attachment', {'id': 'm1', 'part': '1'}, {'X-Wizard-Grant': token}, browser=False)
        self.assertNotIn(value['error']['code'], ('owner_only', 'not_found'))
        status, value, _ = c.send('GET', '/v1/status', headers={'X-Wizard-Grant': token}, browser=False)
        self.assertIn('mail_attachment', value['mail_calendar']['tools'])
        self.grants_file.write_text('{}')

    def test_3c_calendar_level_and_owner_only_approve(self):
        token = 'grant-token-for-wizard-calendar'
        self.grants_file.write_text(json.dumps({'incoming': [{'from': 'wizard-calendar', 'sha256': hashlib.sha256(token.encode()).hexdigest()},
                                                             {'from': 'host:agent-service', 'sha256': hashlib.sha256(b'gateway-grant-token-123').hexdigest()}]}))
        c = Client(self.port)
        status, value, _ = self.owner.send('GET', '/api/calendar-settings')
        self.assertEqual((status, value['agent_access']['calendar'], value['agent_access']['mail']), (200, 'suggest_only', 'draft_only'))
        self.assertEqual([x['id'] for x in value['agent_access']['calendar_levels']], ['no_access', 'read_only', 'suggest_only', 'can_edit'])
        # Approve / dismiss: refused to agents on MCP and /v1, also with a forged or gateway grant; Calendar's grant passes the lock.
        for headers in ({}, {'X-Wizard-Agent': 'wizard-calendar'}, {'X-Wizard-Grant': 'forged-grant-token-000'},
                        {'X-Wizard-Grant': 'gateway-grant-token-123'}):
            status, value, _ = c.send('POST', '/v1/calendar_suggestion_approve', {'id': 'sg_0000000000000000'}, headers, browser=False)
            self.assertEqual((status, value['error']['code']), (403, 'agent_approve_refused'), headers)
            call = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'calendar_suggestion_dismiss', 'arguments': {'id': 'sg_0000000000000000'}}}
            status, value, _ = c.send('POST', '/mcp', call, headers, browser=False)
            self.assertEqual(value['result']['structuredContent']['error']['code'], 'agent_approve_refused', headers)
        status, value, _ = c.send('POST', '/v1/calendar_suggestion_approve', {'id': 'sg_0000000000000000'}, {'X-Wizard-Grant': token}, browser=False)
        self.assertEqual((status, value['error']['code']), (404, 'suggestion_not_found'))
        status, value, _ = c.send('POST', '/v1/calendar_suggestions', {}, browser=False)
        self.assertEqual((status, value['suggestions']), (200, []))
        # Only the owner's screen sets the calendar level; the mail level stays.
        status, _, _ = c.send('POST', '/api/agent-access', {'calendar': 'can_edit'}, browser=False)
        self.assertIn(status, (401, 403))
        self.assertEqual(self.owner.send('POST', '/api/agent-access', {'calendar': 'edit_everything'})[0], 400)
        status, value, _ = self.owner.send('POST', '/api/agent-access', {'calendar': 'no_access'})
        self.assertEqual((status, value['agent_access']['calendar'], value['agent_access']['mail']), (200, 'no_access', 'draft_only'))
        status, value, _ = c.send('POST', '/v1/calendar_list_events', {}, browser=False)
        self.assertEqual((status, value['error']['code']), (403, 'agent_access_denied'))
        status, value, _ = self.owner.send('POST', '/api/agent-access', {'calendar': 'suggest_only'})
        self.assertEqual(value['agent_access']['calendar'], 'suggest_only')
        self.grants_file.write_text('{}')

    def test_4_owner_writes_need_csrf_and_same_origin(self):
        status, _, _ = self.owner.send('POST', '/api/setup/step', {'step': 'publish', 'done': True}, {'X-CSRF-Token': 'wrong'})
        self.assertEqual(status, 403)
        status, _, _ = self.owner.send('POST', '/api/setup/step', {'step': 'publish', 'done': True}, {'Origin': 'http://evil.example'})
        self.assertEqual(status, 403)
        status, _, _ = self.owner.send('POST', '/api/setup/step', {'step': 'publish', 'done': True}, {'Sec-Fetch-Site': 'cross-site'})
        self.assertEqual(status, 403)
        status, _, _ = self.owner.send('POST', '/api/setup/step', {'step': 'publish', 'done': True})
        self.assertEqual(status, 200)
        status, _, _ = self.owner.send('GET', '/api/home', headers={'Host': 'evil.example'})
        self.assertEqual(status, 403)

    def test_5_callback_with_bad_state_fails_closed(self):
        status, page, _ = self.owner.send('GET', '/oauth/callback?state=nope&code=x')
        self.assertEqual(status, 400)
        self.assertIn('Not connected', page)
        stranger = Client(self.port)
        status, _, _ = stranger.send('GET', '/oauth/callback?state=nope&code=x')
        self.assertEqual(status, 400)

    def test_6_connection_contract_and_assets(self):
        status, value, _ = Client(self.port).send('GET', '/api/connection', browser=False)
        self.assertEqual((status, value['contract'], value['provider']), (200, 'wizard.google-connection/1', 'google'))
        status, _, _ = Client(self.port).send('GET', '/api/connection', headers={'X-Forwarded-For': '1.1.1.1'}, browser=False)
        self.assertEqual(status, 403)
        for asset in ('/', '/app.js', '/styles.css', '/sheet.js', '/icon.png', '/standalone.css'):
            self.assertEqual(Client(self.port).send('GET', asset, browser=False)[0], 200, asset)
        self.assertEqual(Client(self.port).send('GET', '/../app/server.py', browser=False)[0], 404)


class ShellOwner(unittest.TestCase):
    """Inside the Wizard shell: Tailscale Serve names the signed-in user; only the configured owner gets in."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.srv, cls.app, cls.fake = start({'PORT': '0', 'DATA_DIR': cls.dir, 'WIZARD_SHELL_AUTH': 'tailscale-serve',
                                            'WIZARD_OWNER_LOGINS': 'owner@example.com', 'WIZARD_TRUSTED_HOSTS': 'box.tail1234.ts.net',
                                            'WIZARD_TRUSTED_ORIGINS': 'https://box.tail1234.ts.net'})
        cls.port = cls.srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_owner_login_required_and_redirect_uses_the_shell_address(self):
        stranger = Client(self.port, 'box.tail1234.ts.net', 'https://box.tail1234.ts.net')
        status, _, _ = stranger.send('POST', '/api/session', {}, {'X-Wizard-Request': 'bootstrap', 'Tailscale-User-Login': 'guest@example.com'})
        self.assertEqual(status, 401)
        owner = Client(self.port, 'box.tail1234.ts.net', 'https://box.tail1234.ts.net')
        cookie = owner.bootstrap({'Tailscale-User-Login': 'owner@example.com'})
        self.assertIn('Path=/wizard-google/', cookie)
        self.assertIn('Secure', cookie)
        status, home, _ = owner.send('GET', '/api/home', headers={'Tailscale-User-Login': 'owner@example.com'})
        self.assertEqual(status, 200)
        client_step = next(s for s in home['setup']['steps'] if s['id'] == 'client')
        self.assertEqual(client_step['copy'][0]['value'], 'https://box.tail1234.ts.net/wizard-google/oauth/callback')
        # Two identity headers are ambiguous and refused.
        status, _, _ = owner.send('GET', '/api/home', headers={'Tailscale-User-Login': 'owner@example.com'})
        conn = http.client.HTTPConnection('127.0.0.1', self.port)
        conn.putrequest('GET', '/api/home', skip_host=True)
        conn.putheader('Host', 'box.tail1234.ts.net')
        conn.putheader('Tailscale-User-Login', 'owner@example.com')
        conn.putheader('Tailscale-User-Login', 'guest@example.com')
        conn.putheader('Cookie', owner.cookie)
        conn.endheaders()
        self.assertEqual(conn.getresponse().status, 401)
        conn.close()

    def test_switches_contract(self):
        c = Client(self.port, 'box.tail1234.ts.net', 'https://box.tail1234.ts.net')
        who = {'Tailscale-User-Login': 'owner@example.com', 'X-Wizard-Switch': '1'}
        status, doc, _ = c.send('GET', '/api/switches', headers=who, browser=False)
        self.assertEqual((status, doc['contract']), (200, 'wizard.app-switches/1'))
        self.assertEqual([(x['id'], x['default'], x['on']) for x in doc['switches']], [])
        post = {**who, 'Origin': 'https://box.tail1234.ts.net'}
        self.assertEqual(c.send('POST', '/api/switches', {'id': 'nope', 'on': True}, post, browser=False)[0], 404)
        self.assertEqual(c.send('POST', '/api/switches', {'id': 'nope', 'on': 'x'}, post, browser=False)[0], 400)
        self.assertEqual(c.send('POST', '/api/switches', {'id': 'nope', 'on': True}, {**post, 'Origin': 'https://evil.example'}, browser=False)[0], 403)
        self.assertEqual(c.send('GET', '/api/switches', headers={'Tailscale-User-Login': 'owner@example.com'}, browser=False)[0], 403)
        self.assertEqual(c.send('GET', '/api/switches', headers={**who, 'Tailscale-User-Login': 'guest@example.com'}, browser=False)[0], 401)

    def test_allow_sheet_decides_one_apps_request(self):
        # wizard-social issue 11: Wizard's own Allow sheet, inside the asking app, reads and decides that app's requests.
        c = Client(self.port, 'box.tail1234.ts.net', 'https://box.tail1234.ts.net')
        box = 'https://box.tail1234.ts.net'
        who = {'Tailscale-User-Login': 'owner@example.com', 'X-Wizard-App-Access': '1', 'Sec-Fetch-Site': 'same-origin'}
        broker = self.app.broker
        with broker.lock:
            state = broker._copy()
            state['accounts']['acc-sheet'] = {'id': 'acc-sheet', 'email': 'me@example.com', 'status': 'active', 'scopes': [], 'services': []}
            broker._commit(state)
        try:
            asked = broker.request_access('app:wizard-social', ['youtube.subscriptions'], reason='Follow your YouTube channels')['request']
            broker.request_access('app:other-app', ['gmail.search'])
            status, doc, _ = c.send('GET', '/api/panel/requests?app=wizard-social', headers=who, browser=False)
            self.assertEqual(status, 200, doc)
            self.assertEqual([(r['id'], r['label'], r['reason']) for r in doc['requests']], [(asked['id'], 'Wizard social', 'Follow your YouTube channels')])
            self.assertEqual(doc['requests'][0]['operations'], [{'id': 'youtube.subscriptions', 'label': 'See the channels you subscribe to', 'writes': False}])
            self.assertEqual(doc['accounts'], [{'id': 'acc-sheet', 'email': 'me@example.com'}])
            self.assertNotIn('token', json.dumps(doc))
            # Refused: no header, the agent-access header, a stranger, a cross-site fetch, another site's Origin,
            # another app's request, a bad body.
            self.assertEqual(c.send('GET', '/api/panel/requests?app=wizard-social', headers={**who, 'X-Wizard-App-Access': ''}, browser=False)[0], 403)
            self.assertEqual(c.send('GET', '/api/panel/requests?app=wizard-social', headers={'Tailscale-User-Login': 'owner@example.com', 'X-Wizard-Agent-Access': '1'}, browser=False)[0], 403)
            self.assertEqual(c.send('GET', '/api/panel/requests?app=wizard-social', headers={**who, 'Tailscale-User-Login': 'guest@example.com'}, browser=False)[0], 401)
            self.assertEqual(c.send('GET', '/api/panel/requests?app=wizard-social', headers={**who, 'Sec-Fetch-Site': 'cross-site'}, browser=False)[0], 403)
            self.assertEqual(c.send('GET', '/api/panel/requests?app=Bad!', headers=who, browser=False)[0], 400)
            url = '/api/panel/requests/' + asked['id']
            # Deciding needs a session and its CSRF token, like the app's own approve route
            self.assertEqual(c.send('POST', url, {'app': 'wizard-social', 'approve': True}, {**who, 'Origin': box}, browser=False)[0], 401)
            c.bootstrap({'Tailscale-User-Login': 'owner@example.com'})
            session = {'Cookie': c.cookie, 'X-CSRF-Token': c.csrf}
            self.assertEqual(c.send('POST', url, {'app': 'wizard-social', 'approve': True}, {**who, 'Origin': box, 'Cookie': c.cookie, 'X-CSRF-Token': 'wrong'}, browser=False)[0], 403)
            who = {**who, **session}
            self.assertEqual(c.send('POST', url, {'app': 'wizard-social', 'approve': True, 'account': 'not-signed-in'}, {**who, 'Origin': box}, browser=False)[0], 400)
            self.assertEqual(c.send('POST', url, {'app': 'wizard-social', 'approve': True}, {**who, 'Origin': 'https://evil.example'}, browser=False)[0], 403)
            self.assertEqual(c.send('POST', url, {'app': 'other-app', 'approve': True}, {**who, 'Origin': box}, browser=False)[0], 404)
            self.assertEqual(c.send('POST', url, {'app': 'wizard-social', 'approve': 'yes'}, {**who, 'Origin': box}, browser=False)[0], 404)
            self.assertEqual(broker.state['requests'][asked['id']]['status'], 'pending')
            # Allow: the one active account is shared, the grant exists and the request is gone from the sheet.
            status, doc, _ = c.send('POST', url, {'app': 'wizard-social', 'approve': True}, {**who, 'Origin': box}, browser=False)
            self.assertEqual((status, doc['requests']), (200, []), doc)
            self.assertEqual(broker.state['requests'][asked['id']]['status'], 'approved')
            self.assertEqual([(g['account'], g['operations']) for g in broker.grants_for('app:wizard-social')], [('acc-sheet', ['youtube.subscriptions'])])
            self.assertEqual(c.send('POST', url, {'app': 'wizard-social', 'approve': True}, {**who, 'Origin': box}, browser=False)[0], 404)
        finally:
            with broker.lock:
                state = broker._copy()
                state['accounts'].pop('acc-sheet', None)
                state['grants'] = {k: g for k, g in state['grants'].items() if g['client'] != 'app:wizard-social'}
                state['requests'] = {k: r for k, r in state['requests'].items() if r['client'] not in ('app:wizard-social', 'app:other-app')}
                broker._commit(state)

    def test_agent_access_panel_for_connected_accounts(self):
        # wizard-google#30: Connected accounts' Agent access screen reads and sets this app's levels; kept only here.
        c = Client(self.port, 'box.tail1234.ts.net', 'https://box.tail1234.ts.net')
        box = 'https://box.tail1234.ts.net'
        who = {'Tailscale-User-Login': 'owner@example.com', 'X-Wizard-Agent-Access': '1', 'Sec-Fetch-Site': 'same-origin'}
        switch = {'Tailscale-User-Login': 'owner@example.com', 'X-Wizard-Switch': '1', 'Origin': box}
        # Always on (approved at show-and-tell): the old switch is gone and cannot be set.
        self.assertEqual(c.send('POST', '/api/switches', {'id': 'agent-access-panel', 'on': False}, switch, browser=False)[0], 404)
        try:
            self.app.broker.quick.section()['accounts']['q-panel1'] = {'id': 'q-panel1', 'email': 'me@example.com', 'label': '',
                                                                       'status': 'active', 'services': ['gmail'], 'links': {'gmail': 'x'}}
            status, doc, _ = c.send('GET', '/api/panel/agent-access', headers=who, browser=False)
            self.assertEqual(status, 200, doc)
            self.assertEqual(doc['accounts'], [{'name': 'me@example.com'}])
            self.assertEqual((doc['agent_access']['mail'], doc['agent_access']['calendar'], doc['applies_to']),
                             ('draft_only', 'suggest_only', 'every_agent'))
            self.assertNotIn('token', json.dumps(doc))
            # Set there -> changed here (the agents' level the MCP enforces).
            status, doc, _ = c.send('POST', '/api/panel/agent-access', {'mail': 'read_only', 'calendar': 'can_edit'},
                                    {**who, 'Origin': box}, browser=False)
            self.assertEqual((status, doc['agent_access']['mail'], doc['agent_access']['calendar']), (200, 'read_only', 'can_edit'))
            self.assertEqual((self.app.broker.access.level(), self.app.broker.access.calendar_level()), ('read_only', 'can_edit'))
            # Set here (Mail / Calendar > Settings) -> shown there.
            self.app.broker.set_agent_access({'mail': 'no_access'})
            self.assertEqual(c.send('GET', '/api/panel/agent-access', headers=who, browser=False)[1]['agent_access']['mail'], 'no_access')
            # Refused: no header, a stranger, another site, a cross-site fetch, a bad level, unknown keys.
            self.assertEqual(c.send('GET', '/api/panel/agent-access', headers={**who, 'X-Wizard-Agent-Access': ''}, browser=False)[0], 403)
            self.assertEqual(c.send('GET', '/api/panel/agent-access', headers={**who, 'Tailscale-User-Login': 'guest@example.com'}, browser=False)[0], 401)
            self.assertEqual(c.send('GET', '/api/panel/agent-access', headers={**who, 'Sec-Fetch-Site': 'cross-site'}, browser=False)[0], 403)
            for body, origin in (({'mail': 'draft_only'}, 'https://evil.example'), ({'mail': 'send'}, box), ({'grants': 1}, box)):
                self.assertIn(c.send('POST', '/api/panel/agent-access', body, {**who, 'Origin': origin}, browser=False)[0], (400, 403))
            self.assertEqual(self.app.broker.access.level(), 'no_access')
        finally:
            self.app.broker.quick.section()['accounts'].pop('q-panel1', None)

    def test_retired_switch_value_cleared(self):
        # wizard-google#30, #20: saved agent-access-panel and connected-accounts values are dropped at startup;
        # other saved values are kept.
        path = Path(self.app.config.data_dir) / 'switches.json'
        path.write_text(json.dumps({'agent-access-panel': False, 'connected-accounts': False, 'some-future': True}))
        try:
            server.clear_retired_switches(self.app)
            self.assertEqual(json.loads(path.read_text()), {'some-future': True})
            self.assertTrue(server.switch_on(self.app, 'some-future'))
        finally:
            path.write_text('{}')


if __name__ == '__main__':
    unittest.main()
