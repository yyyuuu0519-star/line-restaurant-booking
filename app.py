import argparse
import base64
import hmac
import json
import os
from datetime import date, datetime
from html import escape
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

from booking import Restaurant, START, TZ


def load_env():
    path = Path(__file__).with_name('.env')
    if path.is_file():
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            key, sep, value = line.partition('=')
            if sep and key in ('LINE_CHANNEL_SECRET', 'LINE_CHANNEL_ACCESS_TOKEN', 'BOOKING_ADMIN_TOKEN'):
                os.environ.setdefault(key, value.strip())


def board_html(state, day, actor='P01', output=''):
    esc = lambda value: escape(str(value), quote=True)
    table = ''.join(f'<tr><td>{at}</td><td>{size} 人桌</td><td>{used}</td></tr>' for at, size, used in state['tables'])
    items = ''.join(f'<li>{esc(entry)}</li>' for entry in state['entries']) or '<li>這天沒有訂位</li>'
    notices = ''.join(f'<li>{esc(name)}｜{esc(body)}</li>' for name, body in state['notices']) or '<li>尚無通知</li>'
    users = ''.join(f'<option{" selected" if name == actor else ""}>{name}</option>' for name in (f'P{i:02}' for i in range(1, 10)))
    return f"""<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>餐廳訂位看板</title><style>
body{{font:16px system-ui,sans-serif;background:#f4f4ee;color:#1d342f;max-width:900px;margin:3rem auto;padding:0 1rem}}
section{{background:white;padding:1.2rem;margin:1rem 0;border-radius:.75rem}}form{{margin:.65rem 0;display:flex;gap:.5rem;flex-wrap:wrap;align-items:center}}
input,button,select{{font:inherit;padding:.45rem}}button{{background:#215746;color:white;border:0;border-radius:.35rem}}
input[name=message]{{width:min(95%,30rem)}}td,th{{padding:.4rem 1rem;text-align:left}}pre{{white-space:pre-wrap;font:inherit}}li{{margin:.35rem 0}}
</style><main><h1>餐廳訂位看板</h1><p>目前模擬時間 <strong>{esc(state['clock'])}</strong></p>
<section><h2>測試指令</h2><form method=post action=/demo><input type=hidden name=day value="{day}">
<label>測試帳號 <select name=user>{users}</select></label><label>指令 <input required name=message placeholder="訂位 2026/12/24 18:00 2 0900-000-001 測試01"></label><button>送出</button></form>
<form method=post action=/clock><input type=hidden name=day value="{day}"><label>設定模擬時間 <input required type=datetime-local name=clock value="{esc(state['clock'].replace('/', '-').replace(' ', 'T'))}"></label><button>設定時間</button></form><pre>{esc(output)}</pre></section>
<section><h2>指定日期的桌位與候補</h2><form action=/><label>查看日期 <input type=date name=day value="{day}"></label><button>查看</button></form>
<table><thead><tr><th>時間</th><th>桌型</th><th>桌位使用</th></tr></thead><tbody>{table}</tbody></table><ul>{items}</ul></section>
<section><h2>通知紀錄</h2><ul>{notices}</ul></section></main></html>"""


def serve(port, live=False, simulate=False):
    load_env()
    secret = os.environ['LINE_CHANNEL_SECRET'].encode() if live else b''
    token = os.environ['LINE_CHANNEL_ACCESS_TOKEN'] if live else ''
    admin_token = os.environ.get('BOOKING_ADMIN_TOKEN', '')
    bot = Restaurant(START if not live or simulate else None)
    seen = set()
    sent = 0

    def send(action, key, recipient, message):
        body = json.dumps({key: recipient, 'messages': [{'type': 'text', 'text': message}]}).encode()
        req = Request('https://api.line.me/v2/bot/message/' + action, data=body,
                      headers={'Authorization': f'Bearer {token}', 'Content-Type': 'application/json'})
        with urlopen(req, timeout=5):
            pass

    class Handler(BaseHTTPRequestHandler):
        def respond(self, status, body='', content_type='text/plain'):
            self.send_response(status)
            self.send_header('Content-Type', content_type + '; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            if body:
                self.wfile.write(body.encode())

        def show(self, fields, result=''):
            try:
                day = date.fromisoformat(fields.get('day', [str(START.date())])[0])
            except ValueError:
                return self.respond(400, '日期錯誤')
            self.respond(200, board_html(bot.board(day), day, fields.get('user', ['P01'])[0], result), 'text/html')

        def dashboard_access(self):
            if not live:
                return True
            if not admin_token:
                self.respond(404)
                return False
            expected = 'Basic ' + base64.b64encode(('admin:' + admin_token).encode()).decode()
            actual = self.headers.get('Authorization', '')
            if hmac.compare_digest(actual.encode(), expected.encode()):
                return True
            self.send_response(401)
            self.send_header('WWW-Authenticate', 'Basic realm="Booking dashboard"')
            self.end_headers()
            return False

        def do_GET(self):
            url = urlsplit(self.path)
            if url.path == '/health':
                return self.respond(200, 'OK')
            if url.path == '/':
                if self.dashboard_access():
                    self.show(parse_qs(url.query))
                return
            self.respond(404)

        def do_POST(self):
            try:
                size = int(self.headers.get('Content-Length', 0))
            except ValueError:
                return self.respond(400)
            if not 0 < size <= 1_048_576:
                return self.respond(400)
            self.connection.settimeout(5)
            raw = self.rfile.read(size)
            if live and self.path == '/webhook':
                return self.webhook(raw)
            if (not live or simulate) and self.path in ('/demo', '/clock'):
                if not self.dashboard_access():
                    return
                if self.headers.get('Origin') not in (None, f'http://127.0.0.1:{port}', f'http://localhost:{port}'):
                    return self.respond(403)
                fields = parse_qs(raw.decode())
                try:
                    if self.path == '/clock':
                        bot.advance(datetime.fromisoformat(fields['clock'][0]).replace(tzinfo=TZ))
                        result = f'模擬時間 {bot.now:%Y/%m/%d %H:%M}'
                    else:
                        actor = fields['user'][0]
                        if actor not in {f'P{i:02}' for i in range(1, 10)}:
                            return self.respond(400, '測試帳號無效')
                        message = fields['message'][0]
                        reply = bot.command(actor, message)
                        result = f'{actor} 送出：{message}\n系統回覆：{reply}'
                except (KeyError, ValueError):
                    result = '模擬時間或指令格式錯誤。時間只能往前。'
                return self.show(fields, result)
            self.respond(404)

        def webhook(self, raw):
            expect = base64.b64encode(hmac.digest(secret, raw, 'sha256'))
            if not hmac.compare_digest(expect, self.headers.get('X-Line-Signature', '').encode()):
                return self.respond(401)
            try:
                events = json.loads(raw)['events']
                if not isinstance(events, list):
                    return self.respond(400)
            except (ValueError, TypeError, KeyError):
                return self.respond(400)
            self.respond(200)
            for event in events:
                src = event.get('source', {})
                msg = event.get('message', {})
                event_id = event.get('webhookEventId')
                if (event.get('mode') == 'standby' or src.get('type') != 'user' or not src.get('userId')
                        or msg.get('type') != 'text' or not event_id or event_id in seen or not event.get('replyToken')):
                    continue
                seen.add(event_id)
                if not simulate:
                    bot.advance(datetime.now(TZ))
                reply = bot.command(src['userId'], msg['text'])
                try:
                    send('reply', 'replyToken', event['replyToken'], reply)
                except OSError as err:
                    print('LINE 回覆失敗', type(err).__name__, flush=True)

    with HTTPServer(('127.0.0.1', port), Handler) as server:
        server.timeout = 1
        print(f'http://127.0.0.1:{port}' + ('/webhook' if live else '/'), flush=True)
        while True:
            server.handle_request()
            if live and not simulate:
                bot.advance(datetime.now(TZ))
            if live:
                while sent < len(bot.notifications):
                    user, _, notice = bot.notifications[sent]
                    if user.startswith('U'):
                        try:
                            send('push', 'to', user, notice)
                        except OSError as err:
                            print('LINE 推播失敗', type(err).__name__, flush=True)
                    sent += 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--line', action='store_true')
    parser.add_argument('--simulate', action='store_true')
    parser.add_argument('--port', type=int, default=8000)
    args = parser.parse_args()
    try:
        serve(args.port, args.line, args.simulate)
    except KeyboardInterrupt:
        pass
    except KeyError as exc:
        parser.exit(2, f'缺少設定 {exc}\n')
