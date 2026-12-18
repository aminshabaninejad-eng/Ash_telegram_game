import os, json, time, hmac, hashlib, sqlite3, urllib.parse
from pathlib import Path
from typing import Optional
from fastapi import FastAPI, HTTPException, Header, Request
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

BASE = Path(__file__).resolve().parent
DB_PATH = os.getenv('ASH_DB', str(BASE / 'ash.db'))
BOT_TOKEN = os.getenv('BOT_TOKEN', '')
ADMIN_KEY = os.getenv('ADMIN_KEY', 'CHANGE_THIS_ADMIN_KEY')
DEV_MODE = os.getenv('DEV_MODE', '0') == '1'
ENERGY_MAX = 1000
ENERGY_REGEN_SECONDS = 3
TAP_COOLDOWN = 0.12

app = FastAPI(title='ASH Telegram Game API', version='1.0.0')
app.mount('/static', StaticFiles(directory=str(BASE / 'static')), name='static')

UPGRADES = [
    {'id': 'miner_1', 'name': 'ASH Miner I', 'description': 'افزایش درآمد خودکار', 'cost': 500, 'income': 2, 'level': 1},
    {'id': 'miner_2', 'name': 'ASH Miner II', 'description': 'درآمد خودکار بیشتر', 'cost': 2500, 'income': 8, 'level': 2},
    {'id': 'energy_1', 'name': 'Energy Core', 'description': 'افزایش ظرفیت انرژی', 'cost': 1200, 'energy_bonus': 250, 'level': 1},
]
TASKS = [
    {'id': 'daily_login', 'title': 'ورود روزانه', 'reward': 100, 'kind': 'daily'},
    {'id': 'tap_100', 'title': 'انجام ۱۰۰ ضربه', 'reward': 250, 'kind': 'tap'},
    {'id': 'invite_1', 'title': 'دعوت یک دوست', 'reward': 500, 'kind': 'referral'},
]


def db():
    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys=ON')
    return conn


def init_db():
    with db() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY, username TEXT DEFAULT '', first_name TEXT DEFAULT '',
            balance INTEGER NOT NULL DEFAULT 0, energy REAL NOT NULL DEFAULT 1000,
            energy_max INTEGER NOT NULL DEFAULT 1000, last_energy_at REAL NOT NULL DEFAULT 0,
            last_tap_at REAL NOT NULL DEFAULT 0, total_taps INTEGER NOT NULL DEFAULT 0,
            hourly_income INTEGER NOT NULL DEFAULT 0, last_income_at REAL NOT NULL DEFAULT 0, referred_by INTEGER,
            referrals INTEGER NOT NULL DEFAULT 0, is_banned INTEGER NOT NULL DEFAULT 0,
            created_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS user_upgrades (
            user_id INTEGER NOT NULL, upgrade_id TEXT NOT NULL, quantity INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(user_id, upgrade_id), FOREIGN KEY(user_id) REFERENCES users(user_id)
        );
        CREATE TABLE IF NOT EXISTS user_tasks (
            user_id INTEGER NOT NULL, task_id TEXT NOT NULL, claimed_at REAL NOT NULL,
            PRIMARY KEY(user_id, task_id), FOREIGN KEY(user_id) REFERENCES users(user_id)
        );
        CREATE TABLE IF NOT EXISTS payment_orders (
            order_id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, item_type TEXT NOT NULL,
            amount REAL NOT NULL, currency TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
            txid TEXT UNIQUE, created_at REAL NOT NULL
        );
        ''')

init_db()



def verify_init_data(init_data: str):
    # Development mode: always use the demo account for testing.
    if DEV_MODE:
        return {
            'id': 100001,
            'username': 'ash_demo',
            'first_name': 'Demo'
        }

    if not BOT_TOKEN or not init_data:
        raise HTTPException(401, 'لطفاً بازی را از داخل تلگرام باز کنید.')

    try:
        parsed = dict(urllib.parse.parse_qsl(init_data, keep_blank_values=True))
        received_hash = parsed.pop('hash')
        data_check = '\n'.join(f'{k}={v}' for k, v in sorted(parsed.items()))
        secret = hmac.new(b'WebAppData', BOT_TOKEN.encode(), hashlib.sha256).digest()
        calculated = hmac.new(secret, data_check.encode(), hashlib.sha256).hexdigest()

        if not hmac.compare_digest(calculated, received_hash):
            raise ValueError('bad hash')

        auth_date = int(parsed.get('auth_date', '0'))
        if time.time() - auth_date > 86400:
            raise ValueError('expired')

        user = json.loads(parsed['user'])
        user['_start_param'] = parsed.get('start_param', '')
        return user

    except Exception:
        raise HTTPException(401, 'اطلاعات ورود تلگرام معتبر یا به‌روز نیست.')


def get_user(request: Request):
    init_data = request.headers.get('X-Telegram-Init-Data', '')
    user = verify_init_data(init_data)
    uid = int(user['id'])
    now = time.time()
    with db() as c:
        c.execute('''INSERT OR IGNORE INTO users(user_id, username, first_name, last_energy_at, last_income_at, created_at)
                     VALUES(?,?,?,?,?,?)''', (uid, user.get('username',''), user.get('first_name',''), now, now, now))
        c.execute('UPDATE users SET username=?, first_name=? WHERE user_id=?',
                  (user.get('username',''), user.get('first_name',''), uid))
        start_param = user.get('_start_param', '')
        if start_param.startswith('ref_'):
            try:
                referrer = int(start_param[4:])
                if referrer != uid:
                    cur = c.execute('UPDATE users SET referred_by=? WHERE user_id=? AND referred_by IS NULL', (referrer, uid))
                    if cur.rowcount and c.execute('SELECT 1 FROM users WHERE user_id=?', (referrer,)).fetchone():
                        c.execute('UPDATE users SET referrals=referrals+1, balance=balance+500 WHERE user_id=?', (referrer,))
            except ValueError:
                pass
        row = c.execute('SELECT * FROM users WHERE user_id=?', (uid,)).fetchone()
        if row['is_banned']:
            raise HTTPException(403, 'حساب شما مسدود شده است.')
        elapsed = max(0, now - row['last_energy_at'])
        regen = int(elapsed // ENERGY_REGEN_SECONDS)
        energy = min(row['energy_max'], row['energy'] + regen)
        if regen:
            c.execute('UPDATE users SET energy=?, last_energy_at=? WHERE user_id=?',
                      (energy, row['last_energy_at'] + regen * ENERGY_REGEN_SECONDS, uid))
        # Passive income is credited based on elapsed time, capped to 24 hours per visit.
        passive_seconds = min(max(0, now - row['last_income_at']), 86400)
        passive = int(passive_seconds / 3600 * row['hourly_income'])
        if passive:
            c.execute('UPDATE users SET balance=balance+?, last_income_at=? WHERE user_id=?', (passive, now, uid))
        row = c.execute('SELECT * FROM users WHERE user_id=?', (uid,)).fetchone()
    return dict(row)


class TapBody(BaseModel):
    taps: int = Field(default=1, ge=1, le=10)

class UpgradeBody(BaseModel):
    upgrade_id: str

class TaskBody(BaseModel):
    task_id: str

class AdminAdjust(BaseModel):
    user_id: int
    amount: int


@app.get('/', response_class=HTMLResponse)
def home():
    return (BASE / 'templates' / 'index.html').read_text(encoding='utf-8')

@app.get('/admin', response_class=HTMLResponse)
def admin_page():
    return (BASE / 'templates' / 'admin.html').read_text(encoding='utf-8')

@app.get('/health')
def health():
    return {'ok': True, 'app': 'ASH', 'mode': 'development' if DEV_MODE else 'telegram'}

@app.post('/api/dev/add-balance')
def dev_add_balance(request: Request):
    if not DEV_MODE:
        raise HTTPException(404, 'Not found')

    u = get_user(request)
    with db() as c:
        c.execute(
            'UPDATE users SET balance=balance+1000 WHERE user_id=?',
            (u['user_id'],)
        )
        balance = c.execute(
            'SELECT balance FROM users WHERE user_id=?',
            (u['user_id'],)
        ).fetchone()['balance']

    return {'ok': True, 'balance': balance}

@app.get('/api/me')
def me(request: Request):
    u = get_user(request)
    return {'user_id': u['user_id'], 'first_name': u['first_name'], 'username': u['username'],
            'balance': u['balance'], 'energy': int(u['energy']), 'energy_max': u['energy_max'],
            'hourly_income': u['hourly_income'], 'total_taps': u['total_taps'],
            'referrals': u['referrals'], 'upgrades': get_upgrades(u['user_id']),
            'tasks': get_tasks(u['user_id'])}


def get_upgrades(uid):
    with db() as c:
        owned = {r['upgrade_id']: r['quantity'] for r in c.execute('SELECT * FROM user_upgrades WHERE user_id=?', (uid,))}
    result=[]
    for item in UPGRADES:
        x=dict(item); x['owned']=owned.get(item['id'],0); result.append(x)
    return result


def get_tasks(uid):
    with db() as c:
        claimed = {r['task_id'] for r in c.execute('SELECT task_id FROM user_tasks WHERE user_id=?', (uid,))}
        u = c.execute('SELECT total_taps, referrals FROM users WHERE user_id=?', (uid,)).fetchone()
    out=[]
    for t in TASKS:
        done = (t['kind']=='daily' or (t['kind']=='tap' and u['total_taps']>=100) or (t['kind']=='referral' and u['referrals']>=1))
        out.append({**t, 'claimed': t['id'] in claimed, 'completed': done})
    return out

@app.post('/api/tap')
def tap(body: TapBody, request: Request):
    u = get_user(request); now=time.time(); uid=u['user_id']
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        row=c.execute('SELECT * FROM users WHERE user_id=?',(uid,)).fetchone()
        # At most 8 individual taps per second; a batch must also fit elapsed-time allowance.
        elapsed=max(0, now-row['last_tap_at'])
        if row['last_tap_at'] and elapsed < TAP_COOLDOWN:
            raise HTTPException(429, 'کلیک‌ها بیش از حد سریع هستند. کمی صبر کنید.')
        allowed=min(10, max(1, int(elapsed / TAP_COOLDOWN)) if row['last_tap_at'] else body.taps)
        taps=min(body.taps, allowed, int(row['energy']))
        if taps < 1:
            raise HTTPException(429, 'سرعت کلیک زیاد است یا انرژی کافی ندارید.')
        c.execute('UPDATE users SET balance=balance+?, energy=energy-?, total_taps=total_taps+?, last_tap_at=? WHERE user_id=?',
                  (taps, taps, taps, now, uid))
        fresh=c.execute('SELECT balance, energy, energy_max FROM users WHERE user_id=?',(uid,)).fetchone()
    return {'ok':True,'earned':taps,'balance':fresh['balance'],'energy':int(fresh['energy']),'energy_max':fresh['energy_max']}

@app.get('/api/upgrades')
def upgrades(request: Request):
    u=get_user(request)
    return get_upgrades(u['user_id'])

@app.post('/api/upgrades/buy')
def buy_upgrade(body: UpgradeBody, request: Request):
    u=get_user(request); uid=u['user_id']; item=next((x for x in UPGRADES if x['id']==body.upgrade_id),None)
    if not item: raise HTTPException(404,'کارت پیدا نشد.')
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        row=c.execute('SELECT balance FROM users WHERE user_id=?',(uid,)).fetchone()
        if row['balance'] < item['cost']: raise HTTPException(400,'موجودی ASH کافی نیست.')
        c.execute('UPDATE users SET balance=balance-?, hourly_income=hourly_income+?, energy_max=energy_max+? WHERE user_id=?',
                  (item['cost'], item.get('income',0), item.get('energy_bonus',0), uid))
        c.execute('''INSERT INTO user_upgrades(user_id,upgrade_id,quantity) VALUES(?,?,1)
                     ON CONFLICT(user_id,upgrade_id) DO UPDATE SET quantity=quantity+1''',(uid,item['id']))
    return {'ok':True,'message':'ارتقا با موفقیت خریداری شد.','upgrades':get_upgrades(uid)}

@app.post('/api/tasks/claim')
def claim_task(body: TaskBody, request: Request):
    u=get_user(request); uid=u['user_id']; task=next((x for x in TASKS if x['id']==body.task_id),None)
    if not task: raise HTTPException(404,'مأموریت پیدا نشد.')
    tasks={x['id']:x for x in get_tasks(uid)}; t=tasks[task['id']]
    if t['claimed']: raise HTTPException(400,'پاداش این مأموریت قبلاً دریافت شده است.')
    if not t['completed']: raise HTTPException(400,'شرایط مأموریت هنوز تکمیل نشده است.')
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        c.execute('INSERT INTO user_tasks(user_id,task_id,claimed_at) VALUES(?,?,?)',(uid,task['id'],time.time()))
        c.execute('UPDATE users SET balance=balance+? WHERE user_id=?',(task['reward'],uid))
        balance=c.execute('SELECT balance FROM users WHERE user_id=?',(uid,)).fetchone()['balance']
    return {'ok':True,'balance':balance,'tasks':get_tasks(uid)}

@app.get('/api/referral')
def referral(request: Request):
    u=get_user(request)
    return {'user_id':u['user_id'],'referrals':u['referrals'],'link':f"https://t.me/{os.getenv('BOT_USERNAME','YOUR_BOT')}?start=ref_{u['user_id']}"}

@app.post('/api/admin/login')
def admin_login(x_admin_key: Optional[str]=Header(default=None)):
    if not x_admin_key or not hmac.compare_digest(x_admin_key,ADMIN_KEY): raise HTTPException(401,'کلید مدیریت نامعتبر است.')
    return {'ok':True}

def check_admin(key):
    if not key or not hmac.compare_digest(key,ADMIN_KEY): raise HTTPException(401,'دسترسی غیرمجاز')

@app.get('/api/admin/stats')
def admin_stats(x_admin_key: Optional[str]=Header(default=None)):
    check_admin(x_admin_key)
    with db() as c:
        users=c.execute('SELECT COUNT(*) n FROM users').fetchone()['n']
        balance=c.execute('SELECT COALESCE(SUM(balance),0) n FROM users').fetchone()['n']
        taps=c.execute('SELECT COALESCE(SUM(total_taps),0) n FROM users').fetchone()['n']
    return {'users':users,'total_balance':balance,'total_taps':taps}

@app.get('/api/admin/users')
def admin_users(x_admin_key: Optional[str]=Header(default=None)):
    check_admin(x_admin_key)
    with db() as c:
        rows=c.execute('SELECT user_id,username,first_name,balance,energy,total_taps,referrals,is_banned FROM users ORDER BY created_at DESC LIMIT 200').fetchall()
    return [dict(r) for r in rows]

@app.post('/api/admin/adjust')
def admin_adjust(body: AdminAdjust, x_admin_key: Optional[str]=Header(default=None)):
    check_admin(x_admin_key)
    with db() as c:
        cur=c.execute('UPDATE users SET balance=MAX(0,balance+?) WHERE user_id=?',(body.amount,body.user_id))
        if cur.rowcount==0: raise HTTPException(404,'کاربر پیدا نشد.')
    return {'ok':True}

@app.post('/api/admin/ban/{user_id}')
def admin_ban(user_id:int, x_admin_key: Optional[str]=Header(default=None)):
    check_admin(x_admin_key)
    with db() as c: c.execute('UPDATE users SET is_banned=1 WHERE user_id=?',(user_id,))
    return {'ok':True}
