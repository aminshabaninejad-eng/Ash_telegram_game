import os, asyncio, sqlite3, time
from telegram import Update, WebAppInfo, MenuButtonWebApp, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, ContextTypes

TOKEN=os.getenv('BOT_TOKEN','')
APP_URL=os.getenv('APP_URL','')
BOT_USERNAME=os.getenv('BOT_USERNAME','')
DB_PATH=os.getenv('ASH_DB', os.path.join(os.path.dirname(__file__), 'ash.db'))

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user=update.effective_user
    ref=None
    if context.args and context.args[0].startswith('ref_'):
        try: ref=int(context.args[0][4:])
        except ValueError: pass
    # ثبت ارجاع از لینک عمیق ربات؛ پاداش فقط یک‌بار و برای معرف معتبر
    if ref and ref != user.id:
        try:
            now=time.time()
            with sqlite3.connect(DB_PATH, timeout=15) as conn:
                valid_referrer = conn.execute('SELECT 1 FROM users WHERE user_id=?', (ref,)).fetchone()
                conn.execute('''INSERT OR IGNORE INTO users(user_id, username, first_name, last_energy_at, last_income_at, created_at)
                                VALUES(?,?,?,?,?,?)''', (user.id, user.username or '', user.first_name or '', now, now, now))
                if valid_referrer:
                    cur=conn.execute('UPDATE users SET referred_by=? WHERE user_id=? AND referred_by IS NULL AND user_id<>?', (ref, user.id, ref))
                    if cur.rowcount:
                        conn.execute('UPDATE users SET referrals=referrals+1, balance=balance+500 WHERE user_id=?', (ref,))
        except sqlite3.Error:
            pass
    url=APP_URL
    await update.message.reply_text('به بازی ASH خوش آمدید! برای ورود به بازی از دکمه زیر استفاده کنید.',
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton('ورود به بازی ASH', web_app=WebAppInfo(url=url))]]))

async def post_init(app):
    if APP_URL:
        await app.bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text='بازی ASH', web_app=WebAppInfo(url=APP_URL)))

if __name__=='__main__':
    if not TOKEN: raise SystemExit('BOT_TOKEN را در فایل .env تنظیم کنید.')
    if not APP_URL: raise SystemExit('APP_URL باید آدرس HTTPS عمومی بازی باشد.')
    application=Application.builder().token(TOKEN).post_init(post_init).build()
    application.add_handler(CommandHandler('start',start))
    application.run_polling()
