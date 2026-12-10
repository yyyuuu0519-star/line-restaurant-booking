import heapq
import re
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))
HOUR = timedelta(hours=1)
MEAL = timedelta(minutes=90)
START = datetime(2026, 12, 24, 10, tzinfo=TZ)


@dataclass
class Entry:
    user: str
    at: datetime
    seats: int
    phone: str
    name: str
    guests: int = 0
    code: str = ''
    status: str = ''


class Restaurant:
    def __init__(self, now=None):
        self.now = now or datetime.now(TZ)
        self.entries = {}
        self.phones = defaultdict(list)
        self.by_day_table = defaultdict(list)
        self.queues = defaultdict(deque)
        self.pending = {}
        self.holds = defaultdict(deque)
        self.heap = []
        self.notifications = []
        self.sequence = 0
        self.ids = defaultdict(int)

    def register(self, entry, prefix, status):
        self.ids[prefix] += 1
        entry.code = f'{prefix}{self.ids[prefix]:04}'
        entry.status = status
        self.entries[entry.code] = entry
        self.phones[entry.phone].append(entry.code)
        self.by_day_table[entry.at.date(), entry.seats].append(entry.code)

    def active(self):
        return (e for e in self.entries.values() if e.status in ('已訂位', '保留中'))

    def occupied(self, at, seats):
        end = at + MEAL
        points = []
        for code in self.by_day_table.get((at.date(), seats), ()):
            entry = self.entries[code]
            other_end = entry.at + MEAL
            if entry.status in ('已訂位', '保留中') and entry.at < end and other_end > at:
                points.extend(((max(at, entry.at), 1), (min(end, other_end), -1)))
        count = peak = 0
        for _, delta in sorted(points):
            count += delta
            peak = max(peak, count)
        return peak

    def schedule(self, deadline, kind, code):
        self.sequence += 1
        heapq.heappush(self.heap, (deadline, self.sequence, kind, code))

    def confirm_booking(self, entry):
        if entry.code:
            entry.status = '已遞補'
        booked = Entry(entry.user, entry.at, entry.seats, entry.phone, entry.name, entry.guests)
        self.register(booked, 'R', '已訂位')
        self.schedule(max(self.now, booked.at - HOUR), 'reminder', booked.code)
        return f'訂位成功 {booked.code}，{booked.at:%m/%d %H:%M}，{booked.seats} 人桌。'

    def promote(self, at, seats):
        if at <= self.now or self.occupied(at, seats) >= 6:
            return
        q = self.queues[at, seats]
        if q:
            entry = self.entries[q.popleft()]
            entry.status = '保留中'
            self.holds[entry.user].append(entry.code)
            deadline = min(self.now + timedelta(minutes=10), entry.at)
            self.schedule(deadline, 'hold', entry.code)
            self.notify(entry, f'{entry.code} 保留給 {entry.name}，請在 {deadline:%H:%M} 前回覆「確認」，或回覆「放棄」。')

    def notify(self, entry, message):
        self.notifications.append((entry.user, entry.name, message))

    def release_hold(self, entry, reason):
        entry.status = reason
        self.holds[entry.user].remove(entry.code)
        self.notify(entry, f'{entry.code} {reason}，已取消保留。')
        self.promote(entry.at, entry.seats)

    def advance(self, target):
        if target < self.now:
            raise ValueError('模擬時間只能往前')
        while self.heap and self.heap[0][0] <= target:
            self.now, _, kind, code = heapq.heappop(self.heap)
            entry = self.entries[code]
            if kind == 'hold' and entry.status == '保留中':
                self.release_hold(entry, '候補逾時')
            elif kind == 'reminder' and entry.status == '已訂位' and target < entry.at:
                self.notify(entry, f'用餐提醒 {code}，訂位時間 {entry.at:%m/%d %H:%M}。')
        self.now = target

    def request(self, entry, confirmed=False):
        if entry.at <= self.now:
            return '請選擇未來的用餐時間。'
        minute = entry.at.hour * 60 + entry.at.minute
        if not any(start <= minute and minute + 90 <= end for start, end in [(690, 870), (1020, 1200)]):
            return '此時段無法安排 90 分鐘用餐。營業時間 11:30～14:30、17:00～20:00。'
        if not confirmed:
            for code in self.phones.get(entry.phone, ()):
                prior = self.entries[code]
                overlap = prior.at.date() == entry.at.date() and abs(prior.at - entry.at) < MEAL
                if (overlap and prior.status in ('已訂位', '保留中')) or (prior.status == '候補中' and prior.at == entry.at):
                    self.pending[entry.user] = ('duplicate', entry)
                    details = f'{prior.guests} 人，' if prior.guests else ''
                    return (f'同電話已有 {prior.at:%m/%d %H:%M} 的 {code}（{details}{prior.status}），'
                            f'與這次 {entry.at:%H:%M} 的時段重疊。請問要重複訂位嗎？請回覆「確認」或「取消」。')
        if self.occupied(entry.at, entry.seats) >= 6:
            self.pending[entry.user] = ('wait', entry)
            midnight = entry.at.replace(hour=0, minute=0)
            options = []
            for opening, closing in ((690, 870), (1020, 1200)):
                for minutes in range(opening, closing - 90 + 1, 30):
                    slot = midnight + timedelta(minutes=minutes)
                    if slot > self.now and self.occupied(slot, entry.seats) < 6:
                        options.append(slot)
            options.sort(key=lambda slot: (abs(slot - entry.at), slot))
            alternatives = ' 當天可改訂：' + '、'.join(f'{slot:%H:%M}' for slot in options[:3]) + '。' if options else ''
            return f'{entry.at:%H:%M} 的 {entry.seats} 人桌已客滿，要登記候補嗎？請回覆「候補」或「取消」。{alternatives}'
        return self.confirm_booking(entry)

    def describe(self, entry):
        info = f'{entry.code} {entry.name} {entry.at:%Y/%m/%d %H:%M} {entry.seats} 人桌 {entry.status}'
        if entry.status == '候補中':
            info += f'，第 {self.queues[entry.at, entry.seats].index(entry.code) + 1} 位'
        return info

    def command(self, user, message):
        result = self._command(user, message)
        self.advance(self.now)
        return result

    def _command(self, user, message):
        parts = message.split()
        if parts in (['確認'], ['放棄']) and self.holds[user]:
            code = self.holds[user][0]
            entry = self.entries[code]
            if parts == ['放棄']:
                self.release_hold(entry, '已放棄')
                return f'已放棄 {code}。'
            self.holds[user].popleft()
            return self.confirm_booking(entry)
        if parts in (['確認'], ['取消'], ['候補']):
            pending = self.pending.get(user)
            if not pending:
                return '目前沒有待確認項目。'
            kind, entry = pending
            if parts == ['取消']:
                del self.pending[user]
                return '已取消這次申請。'
            if parts == ['確認'] and kind == 'duplicate':
                del self.pending[user]
                return self.request(entry, confirmed=True)
            if parts == ['候補'] and kind == 'wait':
                del self.pending[user]
                if entry.at <= self.now:
                    return '該時段已開始。'
                if self.occupied(entry.at, entry.seats) < 6:
                    return self.confirm_booking(entry)
                self.register(entry, 'W', '候補中')
                queue = self.queues[entry.at, entry.seats]
                queue.append(entry.code)
                return f'候補編號 {entry.code}，目前第 {len(queue)} 位。'
            return '請依前一則訊息的選項回覆。'
        if len(parts) in (5, 6) and parts[0] == '訂位':
            _, day, time, count, phone, *names = parts
            try:
                at = datetime.fromisoformat(day.replace('/', '-') + 'T' + time).replace(tzinfo=TZ)
                count = int(count.removesuffix('人'))
                phone = phone.replace('-', '')
                if count > 4:
                    return '本店單筆最多 4 位，5 位以上請來電洽詢。'
                if count < 1 or not re.fullmatch(r'09\d{8}', phone, re.ASCII):
                    raise ValueError
            except ValueError:
                return '格式：訂位 2026/12/24 18:00 2 0900-000-001 測試01'
            self.pending.pop(user, None)
            return self.request(Entry(user, at, 2 if count <= 2 else 4, phone, names[0] if names else '訂位者', count))
        if len(parts) == 2 and parts[0] in ('查詢', '取消'):
            action, key = parts
            key = key.upper().replace('-', '')
            codes = (key,) if key in self.entries else self.phones.get(key, ())
            mine = [self.entries[code] for code in codes if self.entries[code].user == user]
            if action == '查詢':
                return '\n'.join(self.describe(e) for e in mine)[:4800] or '查無此訂位。'
            if not mine or mine[0].code != key or mine[0].at <= self.now:
                return '查無可取消的訂位或候補。'
            entry = mine[0]
            if entry.status == '候補中':
                self.queues[entry.at, entry.seats].remove(key)
            elif entry.status == '保留中':
                self.release_hold(entry, '已取消')
                return f'已取消 {key}。'
            elif entry.status != '已訂位':
                return '查無可取消的訂位或候補。'
            entry.status = '已取消'
            if key.startswith('R'):
                self.promote(entry.at, entry.seats)
            return f'已取消 {key}。'
        return '訂位 YYYY/MM/DD HH:MM 人數 電話 姓名｜查詢 編號或電話｜取消 編號'

    def board(self, day):
        entries = [e for e in self.entries.values() if e.at.date() == day]
        slots = sorted({(e.at, e.seats) for e in entries})
        return {
            'clock': self.now.strftime('%Y/%m/%d %H:%M'),
            'tables': [(at.strftime('%H:%M'), size, f'{self.occupied(at, size)}/6') for at, size in slots],
            'entries': [self.describe(e) for e in entries if e.status != '已遞補'],
            'notices': [(name, text) for _, name, text in self.notifications[-50:]],
        }
