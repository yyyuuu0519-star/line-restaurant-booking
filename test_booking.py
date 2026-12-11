from datetime import datetime
from pathlib import Path

from app import board_html
from booking import Restaurant, START, TZ

bot = Restaurant(START)
results = []
DAY = START.date()

def describe_result(value):
    if isinstance(value, list):
        return '\n'.join(describe_result(item) for item in value) or '沒有紀錄。'
    if isinstance(value, tuple) and len(value) == 3:
        first, second, third = value
        if isinstance(second, int):
            return f'{first} 的 {second} 人桌使用量為 {third}。'
        return f'通知 {second}（{first}）{third}'
    return str(value)


def book(i, time='18:00', count=2):
    return bot.command(f'P{i:02}', f'訂位 2026/12/24 {time} {count} 0900-000-{i:03} 測試{i:02}')


def check(code, goal, operation, expected, actual, passed):
    actual = describe_result(actual)
    goal = f'驗證系統能否完成「{goal}」。'
    results.append((code, goal, operation, expected, actual, passed))
    state = bot.board(DAY)
    if code == 'T19':
        following_day = DAY.replace(day=25)
        (evidence / 'T19-2.html').write_text(
            board_html(bot.board(following_day), following_day, output='T19 切換到 12/25'), encoding='utf-8')
    output = f'{code} {goal}\n預期：{expected}\n實際：{actual}'
    (evidence / f'{code}.html').write_text(board_html(state, DAY, output=output), encoding='utf-8')


evidence = Path(__file__).with_name('本機畫面')
evidence.mkdir(exist_ok=True)

r = book(1)
check('T01','正常訂位','P01 18:00 訂 2 人','配到 2 人桌並回覆編號',r,'R0001' in r and '2 人桌' in r)
r = book(2,count=3)
check('T02','依人數配桌','P02 18:00 訂 3 人','配到 4 人桌',r,'4 人桌' in r)
r = book(2,'15:00')
check('T03','拒絕非營業時間','P02 15:00 訂 2 人','拒絕且說明營業時間',r,'營業時間' in r)
r = [book(i) for i in range(3,8)]
table = bot.board(DAY)['tables']
check('T04','訂滿 2 人桌','P03～P07 訂 18:00','看板顯示 6/6',[*r,*table],('18:00',2,'6/6') in table)
r,s = book(8),bot.command('P08','候補')
check('T05','詢問並登記候補','P08 訂位後回覆候補','先詢問，再列第 1 位',r+'\n'+s,'要登記候補' in r and '第 1 位' in s)
r,s = book(9),bot.command('P09','候補')
check('T06','新候補排隊尾','P09 訂位後回覆候補','列第 2 位',r+'\n'+s,'第 2 位' in s)
r = bot.command('P09','查詢 W0002')
check('T07','查候補順位','P09 查詢 W0002','顯示第 2 位',r,'第 2 位' in r)
r = bot.command('P03','查詢 R0003')
check('T08','用編號查訂位','P03 查詢 R0003','顯示 P03 訂位',r,'測試03' in r and '已訂位' in r)
r = bot.command('P01','查詢 0900-000-001')
check('T09','用電話查訂位','P01 查詢電話','顯示 R0001',r,'R0001' in r)
r = bot.command('P01','查詢 R9999')
check('T10','查無資料','P01 查詢 R9999','提示查無',r,'查無' in r)
r = book(1,'18:30',4)
no_hold = bot.occupied(START.replace(hour=18,minute=30),4)==1
s = bot.command('P01','取消')
check('T11','重複訂位後取消','P01 訂 18:30 並取消','提示 R0001，取消後 4 人桌仍 1/6',r+'\n'+s+'\n4 人桌使用 '+str(bot.occupied(START.replace(hour=18,minute=30),4))+'/6','R0001' in r and no_hold and bot.occupied(START.replace(hour=18,minute=30),4)==1)
r,s = book(1,'18:30',4),bot.command('P01','確認')
check('T12','確認重複訂位','再次申請後回覆確認','18:30 訂位成立',r+'\n'+s,'R0001' in r and '18:30' in s)
r = book(1,'12:00')
check('T13','不重疊直接訂位','P01 訂 12:00','直接成立',r,r.startswith('訂位成功'))
r = bot.command('P03','取消 R0003')
notices = bot.notifications[:]
s = bot.command('P08','確認')
check('T14','取消後遞補','取消 R0003，P08 確認','先保留給 P08，確認後成立',[r, *notices, s],'已取消' in r and any(n[0]=='P08' and '保留' in n[2] for n in notices) and 'R0010' in s)
r = bot.command('P09','查詢 W0002')
table = bot.board(DAY)['tables']
check('T15','候補往前','查 P09 候補與看板','第 1 位、2 人桌 6/6',[r,*table],'第 1 位' in r and ('18:00',2,'6/6') in table)


def clock(hour, minute=0):
    before = len(bot.notifications)
    bot.advance(START.replace(hour=hour,minute=minute))
    return bot.notifications[before:]


r = clock(11)
check('T16','堆頂先到期','模擬 11:00','只有 R0009 的中午提醒',r,len(r)==1 and 'R0009' in r[0][2])
r = clock(17)
check('T17','取消作廢且遞補有提醒','模擬 17:00','七筆 18:00 含 P08，不含 P03 或 P09',r,len(r)==7 and any(n[0]=='P08' for n in r) and all(n[0] not in ('P03','P09') for n in r))
r = clock(17,30)
check('T18','較晚提醒準時發送','模擬 17:30','只有 R0008 的提醒',r,len(r)==1 and 'R0008' in r[0][2])
first, second = bot.board(DAY), bot.board(DAY.replace(day=25))
check('T19','切換日期','依序查看 12/24 和 12/25','24 日有訂位與候補，25 日空白',f"12/24 有 {len(first['entries'])} 筆紀錄。\n{describe_result(first['tables'])}\n12/25：{describe_result(second['entries'])}",any('候補中' in e for e in first['entries']) and not second['entries'])
r = bot.command('P04','取消 R0004')
held = [e for e in bot.board(DAY)['entries'] if '測試09' in e]
attempt = book(3)
check('B1','保留桌位','取消 P04，再用 P03 嘗試訂 18:00 的 2 人桌','看板顯示保留給 P09、使用仍為 6/6，P03 被告知客滿',[r,*held,bot.notifications[-1],attempt,*bot.board(DAY)['tables']],bool(held) and '保留中' in held[0] and '已客滿' in attempt and ('18:00',2,'6/6') in bot.board(DAY)['tables'])
r = clock(17,41)
table = bot.board(DAY)['tables']
check('B2','保留逾時釋出','模擬 17:41','P09 逾時，2 人桌變成 5/6',[*r,*table],any(n[0]=='P09' and '逾時' in n[2] for n in r) and ('18:00',2,'5/6') in table)

report = ['# LINE 餐廳訂位測試報告','',
          '依老師腳本順序執行，使用 2026/12/24 和 P01～P09 假資料。'
          '下列判定來自本機程式和看板。HTML 是當下狀態存檔，PNG 是本機看板截圖。',
          '', '[瀏覽器表單操作截圖](截圖/看板實測/README.md)', '', '| 編號 | 判定 | 目標 |','| --- | --- | --- |']
report.extend(f'| {c} | {"通過" if p else "未通過"} | {g} |' for c,g,o,e,a,p in results)
for c,g,o,e,a,p in results:
    report.extend(['',f'## {c} {g}','',f'- 測試目標：{g}',f'- 操作：{o}',f'- 預期結果：{e}',
                   '- 實際結果：','','```text',a,'```','',
                   f'判定：{"通過" if p else "未通過"}。[本機畫面](本機畫面/{c}.html)'])
    if c == 'T19':
        report.append('[隔日畫面](本機畫面/T19-2.html)')
    gallery = evidence.parent / '截圖'
    if (gallery / f'{c}.png').is_file():
        report.extend(['', f'![{c} 本機測試截圖](截圖/{c}.png)'])
    if c == 'T19' and (gallery / 'T19-2.png').is_file():
        report.extend(['', '![T19-2 切換到 12 月 25 日](截圖/T19-2.png)'])
Path(__file__).with_name('測試報告.md').write_text('\n'.join(report)+'\n',encoding='utf-8')
passed = sum(item[-1] for item in results)
print(f'{passed}/{len(results)} PASS')
raise SystemExit(passed != len(results))
