import sqlite3
import csv
import random
import logging
import os
from io import StringIO
from dotenv import load_dotenv
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    ApplicationBuilder, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes
)

# -------------------- LOAD ENV --------------------
load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_IDS = [int(id.strip()) for id in os.getenv("ADMIN_IDS", "").split(",") if id.strip()]
DB_PATH = "airdrop.db"

if not BOT_TOKEN:
    raise ValueError("❌ BOT_TOKEN not found in .env")

# -------------------- LOGGING --------------------
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# -------------------- DATABASE --------------------
def init_db():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS users(
        id INTEGER PRIMARY KEY,
        telegram_id INTEGER UNIQUE,
        username TEXT,
        referred_by INTEGER,
        verified INTEGER DEFAULT 0,
        referrals INTEGER DEFAULT 0
    )""")
    cur.execute("""CREATE TABLE IF NOT EXISTS tasks(
        id INTEGER PRIMARY KEY,
        title TEXT NOT NULL,
        type TEXT NOT NULL,
        link TEXT NOT NULL
    )""")
    cur.execute("""CREATE TABLE IF NOT EXISTS promo_links(
        id INTEGER PRIMARY KEY,
        title TEXT NOT NULL,
        url TEXT NOT NULL
    )""")
    cur.execute("""CREATE TABLE IF NOT EXISTS user_tasks(
        id INTEGER PRIMARY KEY,
        user_id INTEGER,
        task_id INTEGER,
        state TEXT DEFAULT 'pending',
        UNIQUE(user_id, task_id)
    )""")
    conn.commit()
    conn.close()

init_db()

# -------------------- UTILS --------------------
def is_valid_bsc_address(addr: str) -> bool:
    return addr.startswith("0x") and len(addr) == 42 and addr[2:].isalnum()

async def check_and_prompt_bsc(update, context, user_id):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM tasks")
    total = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM user_tasks WHERE user_id = ? AND state = 'completed'", (user_id,))
    done = cur.fetchone()[0]
    conn.close()
    if total > 0 and done >= total:
        if not context.user_data.get(f"bsc_submitted_{user_id}"):
            await update.message.reply_text(
                "✅ Amazing! You've completed all tasks!\n\n"
                "Please send your **BSC wallet address** (BEP-20):"
            )
            context.user_data["awaiting_bsc"] = True
            context.user_data["bsc_user_id"] = user_id

# -------------------- KEYBOARDS --------------------
def quiz_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("72", callback_data="quiz_72"),
         InlineKeyboardButton("71", callback_data="quiz_71"),
         InlineKeyboardButton("73", callback_data="quiz_73")]
    ])

def main_menu(user_id):
    buttons = [
        [InlineKeyboardButton("🎯 See Available Tasks", callback_data="menu_tasks")],
        [InlineKeyboardButton("🎟 My Status", callback_data="menu_status")],
        [InlineKeyboardButton("🏆 Referral Link", callback_data="menu_referral")],
        [InlineKeyboardButton("🏅 Top Referrers", callback_data="menu_top_referrers")],
        [InlineKeyboardButton("📢 Promote Your Channel/Group", callback_data="menu_promote")]
    ]
    if user_id in ADMIN_IDS:
        buttons.append([InlineKeyboardButton("⚙️ Admin Panel", callback_data="admin_panel")])
    return InlineKeyboardMarkup(buttons)

def admin_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ Add Task", callback_data="admin_add_task")],
        [InlineKeyboardButton("➕ Add External Link (Promo)", callback_data="admin_add_promo")],
        [InlineKeyboardButton("🧾 List Users", callback_data="admin_list_users")],
        [InlineKeyboardButton("📊 Task Analytics", callback_data="admin_task_analytics")],
        [InlineKeyboardButton("🔎 User Info", callback_data="admin_user_info")],
        [InlineKeyboardButton("📤 Broadcast", callback_data="admin_broadcast")],
        [InlineKeyboardButton("🗑 Delete Task", callback_data="admin_delete_task")],
        [InlineKeyboardButton("🏆 Draw Winners", callback_data="admin_draw_winners")],
        [InlineKeyboardButton("🏅 Top Referrers", callback_data="admin_top_referrers")],
        [InlineKeyboardButton("♻️ Reset Campaign", callback_data="admin_reset")],
        [InlineKeyboardButton("💾 Export Users CSV", callback_data="admin_export_csv")]
    ])

def add_task_platform_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("YouTube", callback_data="task_platform_youtube")],
        [InlineKeyboardButton("X / Twitter", callback_data="task_platform_x")],
        [InlineKeyboardButton("Telegram Channel", callback_data="task_platform_telegram")],
        [InlineKeyboardButton("Groups", callback_data="task_platform_group")]
    ])

# -------------------- START --------------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    username = update.effective_user.username or ""
    ref = context.args[0] if context.args and context.args[0].isdigit() else None

    try:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        cur.execute("INSERT OR IGNORE INTO users(telegram_id, username) VALUES(?, ?)", (user_id, username))
        conn.commit()

        if ref and int(ref) != user_id:
            cur.execute("SELECT referred_by FROM users WHERE telegram_id = ?", (user_id,))
            existing_ref = cur.fetchone()
            if not existing_ref or existing_ref[0] is None:
                cur.execute("SELECT 1 FROM users WHERE telegram_id = ?", (int(ref),))
                if cur.fetchone():
                    cur.execute("UPDATE users SET referred_by = ? WHERE telegram_id = ?", (int(ref), user_id))
                    cur.execute("UPDATE users SET referrals = referrals + 1 WHERE telegram_id = ?", (int(ref),))
                    conn.commit()

        cur.execute("SELECT verified FROM users WHERE telegram_id = ?", (user_id,))
        verified = cur.fetchone()[0]
        conn.close()

        welcome_text = (
            "🔥 Welcome to AirdropMaster Bot! 🔥\n\n"
            "🎁 Prize Info:\n"
            " - 300 random participants: $26 each\n"
            " - Top 5 referrers: $30 each\n\n"
            "✅ Complete tasks to qualify for the draw!\n"
            "✅ Invite friends to climb the leaderboard.\n"
            "⚠️ Winners selected after campaign ends."
        )

        if not verified:
            await update.message.reply_text(welcome_text)
            await update.message.reply_text("🤖 Verification: What is 2 + 70?", reply_markup=quiz_keyboard())
        else:
            await update.message.reply_text(welcome_text, reply_markup=main_menu(user_id))

    except Exception as e:
        logger.error(f"Error in /start: {e}")
        await update.message.reply_text("⚠️ An error occurred. Please try /start again.")

# -------------------- CALLBACK HANDLER --------------------
async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    user_id = q.from_user.id
    data = q.data

    try:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()

        if data.startswith("quiz_"):
            if data == "quiz_72":
                cur.execute("UPDATE users SET verified = 1 WHERE telegram_id = ?", (user_id,))
                conn.commit()
                await q.message.reply_text("✅ Correct! You are verified.")
                await q.message.reply_text("Welcome to the bot menu 👇", reply_markup=main_menu(user_id))
            else:
                await q.message.reply_text("❌ Wrong answer. Try /start again.")
            conn.close()
            return

        if data.startswith("user_task_"):
            task_id = int(data.split("_")[-1])
            cur.execute("SELECT link FROM tasks WHERE id = ?", (task_id,))
            task = cur.fetchone()
            if not task:
                await q.message.reply_text("❌ Task not found.")
            else:
                link = task[0]
                await q.message.reply_text(
                    f"🔗 Go to: {link}\n\nAfter completing, click below:",
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton("✅ Mark as Completed", callback_data=f"complete_task_{task_id}")]
                    ])
                )
            conn.close()
            return

        if data.startswith("complete_task_"):
            task_id = int(data.split("_")[-1])
            cur.execute("SELECT type FROM tasks WHERE id = ?", (task_id,))
            task_row = cur.fetchone()
            if not task_row:
                await q.message.reply_text("❌ Task not found.")
                conn.close()
                return

            task_type = task_row[0].lower()
            # Auto-complete Telegram/Group tasks
            if "telegram" in task_type or "group" in task_type:
                cur.execute("""
                    INSERT INTO user_tasks(user_id, task_id, state)
                    VALUES(?, ?, 'completed')
                    ON CONFLICT(user_id, task_id) DO UPDATE SET state='completed'
                """, (user_id, task_id))
                conn.commit()
                await q.answer("🎉 Telegram task completed!")
                # Return to tasks
                cur.execute("SELECT id, title, type FROM tasks")
                tasks = cur.fetchall()
                if not tasks:
                    await q.message.reply_text("No tasks available yet.")
                else:
                    buttons = [[InlineKeyboardButton(f"{t[1]} ({t[2]})", callback_data=f"user_task_{t[0]}")] for t in tasks]
                    await q.message.reply_text("📋 Available Tasks:", reply_markup=InlineKeyboardMarkup(buttons))
                conn.close()
                # Check for BSC
                await check_and_prompt_bsc(q, context, user_id)
                return

            # For X: ask for username, then auto-complete
            elif "x" in task_type or "twitter" in task_type:
                context.user_data["pending_task_id"] = task_id
                context.user_data["pending_task_type"] = "x"
                await q.message.reply_text("📤 Please send your X (Twitter) username (e.g., @elonmusk):")
                conn.close()
                return

            # For others: ask for proof
            else:
                context.user_data["pending_task_id"] = task_id
                context.user_data["pending_task_type"] = task_type
                if "youtube" in task_type:
                    await q.message.reply_text("📤 Please send your YouTube channel URL:")
                elif "gmail" in task_type:
                    await q.message.reply_text("📤 Please send your Gmail address (@gmail.com):")
                else:
                    await q.message.reply_text("📤 Please provide proof of completion:")
                conn.close()
                return

        if data == "menu_tasks":
            cur.execute("SELECT id, title, type FROM tasks")
            tasks = cur.fetchall()
            if not tasks:
                await q.message.reply_text("No tasks available yet.")
            else:
                buttons = [[InlineKeyboardButton(f"{t[1]} ({t[2]})", callback_data=f"user_task_{t[0]}")] for t in tasks]
                await q.message.reply_text("📋 Available Tasks:", reply_markup=InlineKeyboardMarkup(buttons))

        elif data == "menu_status":
            cur.execute("SELECT COUNT(*) FROM user_tasks WHERE user_id = ? AND state = 'completed'", (user_id,))
            completed = cur.fetchone()[0]
            cur.execute("SELECT referrals FROM users WHERE telegram_id = ?", (user_id,))
            referrals = cur.fetchone()[0]
            status = "✅ Qualified" if completed > 0 else "⏳ Not qualified"
            await q.message.reply_text(
                f"🎯 Completed Tasks: {completed}\n"
                f"👥 Referrals: {referrals}\n"
                f"🎟 {status}\n\n"
                "💡 Complete at least 1 task to enter the draw!"
            )

        elif data == "menu_referral":
            bot_username = context.bot.username or "AirdropMasterBot"
            ref_link = f"https://t.me/{bot_username}?start={user_id}"
            await q.message.reply_text(f"🏆 Share your link:\n{ref_link}")

        elif data == "menu_top_referrers":
            cur.execute("""
                SELECT username, referrals
                FROM users
                WHERE referrals > 0
                ORDER BY referrals DESC
                LIMIT 5
            """)
            top_users = cur.fetchall()
            if not top_users:
                await q.message.reply_text("No referrals yet.")
            else:
                msg = "🏆 **Top 5 Referrers**:\n\n"
                for i, (username, refs) in enumerate(top_users, 1):
                    name = f"@{username}" if username else f"User {i}"
                    msg += f"{i}. {name} → {refs}\n"
                await q.message.reply_text(msg, parse_mode="Markdown")

        elif data == "menu_promote":
            bot_username = context.bot.username or "AirdropMasterBot"
            await q.message.reply_text(
                f"📢 To promote your channel/group:\n\n"
                f"1. Add @{bot_username} as **admin** in your channel/group.\n"
                f"2. Contact 👉 @EfajTahamidRifat for listing."
            )

        elif user_id in ADMIN_IDS:
            if data == "admin_panel":
                await q.message.reply_text("⚙️ Admin Panel", reply_markup=admin_menu())
            elif data == "admin_add_task":
                await q.message.reply_text("Choose platform:", reply_markup=add_task_platform_keyboard())
            elif data == "admin_add_promo":
                context.user_data["awaiting_promo_title"] = True
                await q.message.reply_text("Send promo link title:")
            elif data.startswith("task_platform_"):
                platform = data.split("_")[-1]
                context.user_data["new_task_platform"] = platform
                await q.message.reply_text("Send task title/description:")
            # ... rest of admin handlers (unchanged) ...
            elif data == "admin_list_users":
                cur.execute("SELECT telegram_id, username, verified, referrals FROM users")
                users = cur.fetchall()
                if not users:
                    await q.message.reply_text("No users.")
                else:
                    text = "🧾 Users:\n"
                    for u in users:
                        text += f"@{u[1] or 'N/A'} (ID: {u[0]}), V: {u[2]}, Ref: {u[3]}\n"
                    await q.message.reply_text(text[:4000])
            elif data == "admin_task_analytics":
                cur.execute("SELECT id, title FROM tasks")
                tasks = cur.fetchall()
                if not tasks:
                    await q.message.reply_text("No tasks.")
                else:
                    text = "📊 Analytics:\n"
                    for t in tasks:
                        cur.execute("SELECT COUNT(*) FROM user_tasks WHERE task_id = ?", (t[0],))
                        total = cur.fetchone()[0]
                        cur.execute("SELECT COUNT(*) FROM user_tasks WHERE task_id = ? AND state = 'completed'", (t[0],))
                        done = cur.fetchone()[0]
                        text += f"{t[1]}: {done}/{total}\n"
                    await q.message.reply_text(text)
            elif data == "admin_user_info":
                context.user_data["await_user_search"] = True
                await q.message.reply_text("Send Telegram ID or username:")
            elif data == "admin_broadcast":
                context.user_data["broadcast_pending"] = True
                await q.message.reply_text("Send broadcast message:")
            elif data == "admin_delete_task":
                cur.execute("SELECT id, title FROM tasks")
                tasks = cur.fetchall()
                if not tasks:
                    await q.message.reply_text("No tasks to delete.")
                else:
                    buttons = [[InlineKeyboardButton(t[1], callback_data=f"delete_task_{t[0]}")] for t in tasks]
                    await q.message.reply_text("Select task to delete:", reply_markup=InlineKeyboardMarkup(buttons))
            elif data.startswith("delete_task_"):
                task_id = int(data.split("_")[-1])
                cur.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
                cur.execute("DELETE FROM user_tasks WHERE task_id = ?", (task_id,))
                conn.commit()
                await q.message.reply_text("✅ Task deleted.")
            elif data == "admin_draw_winners":
                await q.message.reply_text("Use /draw_winners command to finalize winners.")
            elif data == "admin_top_referrers":
                cur.execute("""
                    SELECT username, referrals
                    FROM users
                    WHERE referrals > 0
                    ORDER BY referrals DESC
                    LIMIT 5
                """)
                top = cur.fetchall()
                if not top:
                    await q.message.reply_text("No referrals.")
                else:
                    msg = "🏆 Top 5 Referrers:\n\n"
                    for i, (un, r) in enumerate(top, 1):
                        msg += f"{i}. @{un or 'N/A'} → {r}\n"
                    await q.message.reply_text(msg)
            elif data == "admin_reset":
                cur.execute("DELETE FROM user_tasks")
                cur.execute("UPDATE users SET referrals = 0, referred_by = NULL")
                conn.commit()
                await q.message.reply_text("♻️ Campaign reset!")
            elif data == "admin_export_csv":
                cur.execute("SELECT telegram_id, username, verified, referrals FROM users")
                users = cur.fetchall()
                output = StringIO()
                writer = csv.writer(output)
                writer.writerow(["telegram_id", "username", "verified", "referrals"])
                writer.writerows(users)
                output.seek(0)
                await q.message.reply_document(document=output, filename="users.csv")

        conn.commit()
        conn.close()

    except Exception as e:
        logger.error(f"Callback error: {e}")
        await q.message.reply_text("⚠️ An error occurred.")

# -------------------- MESSAGE HANDLER --------------------
async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    text = update.message.text.strip()

    # Handle BSC submission
    if context.user_data.get("awaiting_bsc"):
        addr = text.strip()
        uid = context.user_data.get("bsc_user_id", user_id)
        if is_valid_bsc_address(addr):
            for admin in ADMIN_IDS:
                try:
                    await context.bot.send_message(admin, f"💼 BSC: `{addr}`\nUser: {uid}", parse_mode="Markdown")
                except:
                    pass
            await update.message.reply_text("✅ BSC address saved! You're all set.")
            context.user_data[f"bsc_submitted_{uid}"] = True
            context.user_data.pop("awaiting_bsc", None)
            context.user_data.pop("bsc_user_id", None)
        else:
            await update.message.reply_text(
                "❌ Invalid BSC address.\nMust be 42 chars, start with 0x."
            )
        return

    # Handle Promo Link Creation (Admin)
    if user_id in ADMIN_IDS:
        if context.user_data.get("awaiting_promo_title"):
            context.user_data["promo_title"] = text
            context.user_data.pop("awaiting_promo_title", None)
            await update.message.reply_text("Send promo URL:")
            return
        elif context.user_data.get("promo_title") and not context.user_data.get("promo_url"):
            context.user_data["promo_url"] = text
            # Save to DB
            conn = sqlite3.connect(DB_PATH)
            cur = conn.cursor()
            cur.execute("INSERT INTO promo_links(title, url) VALUES(?, ?)",
                        (context.user_data["promo_title"], text))
            conn.commit()
            conn.close()
            await update.message.reply_text("✅ Promo link added!")
            context.user_data.pop("promo_title", None)
            context.user_data.pop("promo_url", None)
            return

    # Admin task creation (fixed typo)
    if user_id in ADMIN_IDS:
        try:
            if "new_task_platform" in context.user_data and "new_task_title" not in context.user_data:
                context.user_data["new_task_title"] = text
                await update.message.reply_text("Send the link (URL or @username):")
                return
            elif "new_task_title" in context.user_data and "new_task_link" not in context.user_data:
                context.user_data["new_task_link"] = text
                platform = context.user_data["new_task_platform"]
                title = context.user_data["new_task_title"]
                link = context.user_data["new_task_link"]
                conn = sqlite3.connect(DB_PATH)
                cur = conn.cursor()
                cur.execute("INSERT INTO tasks(title, type, link) VALUES(?, ?, ?)",
                            (title, platform, link))
                conn.commit()
                conn.close()
                await update.message.reply_text(f"✅ Task added for {platform}!")
                for k in ["new_task_platform", "new_task_title", "new_task_link"]:
                    context.user_data.pop(k, None)
                return
            # ... rest of admin message handlers ...
            elif context.user_data.get("broadcast_pending"):
                conn = sqlite3.connect(DB_PATH)
                cur = conn.cursor()
                cur.execute("SELECT telegram_id FROM users")
                users = [u[0] for u in cur.fetchall()]
                conn.close()
                sent = 0
                for uid in users:
                    try:
                        await context.bot.send_message(uid, text)
                        sent += 1
                    except:
                        pass
                await update.message.reply_text(f"✅ Broadcast sent to {sent}/{len(users)} users.")
                context.user_data.pop("broadcast_pending", None)
                return
            elif context.user_data.get("await_user_search"):
                conn = sqlite3.connect(DB_PATH)
                cur = conn.cursor()
                if text.isdigit():
                    cur.execute("SELECT telegram_id, username, verified, referrals FROM users WHERE telegram_id = ?", (int(text),))
                else:
                    cur.execute("SELECT telegram_id, username, verified, referrals FROM users WHERE username = ?", (text,))
                user = cur.fetchone()
                conn.close()
                if user:
                    await update.message.reply_text(
                        f"👤 User Info:\nID: {user[0]}\nUsername: @{user[1] or 'N/A'}\nVerified: {user[2]}\nReferrals: {user[3]}"
                    )
                else:
                    await update.message.reply_text("❌ User not found.")
                context.user_data.pop("await_user_search", None)
                return
        except Exception as e:
            logger.error(f"Admin message error: {e}")
            await update.message.reply_text("⚠️ Admin error.")
            return

    # Handle task submissions (X auto-completes, others manual)
    if context.user_data.get("pending_task_id"):
        task_id = context.user_data["pending_task_id"]
        task_type = context.user_data["pending_task_type"]
        submission = text.strip()

        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        completed = False

        if task_type == "x":
            if submission.startswith("@") and len(submission) > 2:
                # ✅ Auto-complete X task
                cur.execute("""
                    INSERT INTO user_tasks(user_id, task_id, state)
                    VALUES(?, ?, 'completed')
                    ON CONFLICT(user_id, task_id) DO UPDATE SET state='completed'
                """, (user_id, task_id))
                conn.commit()
                await update.message.reply_text("✅ X task completed!")
                completed = True
            else:
                await update.message.reply_text("❌ Invalid X username. Must start with @.")
        else:
            # For YouTube/Gmail: store as 'pending' for manual review (optional)
            cur.execute("""
                INSERT INTO user_tasks(user_id, task_id, state)
                VALUES(?, ?, 'completed')  -- or 'pending' if you want manual review
                ON CONFLICT(user_id, task_id) DO UPDATE SET state='completed'
            """, (user_id, task_id))
            conn.commit()
            await update.message.reply_text("✅ Task completed!")
            completed = True

        conn.close()

        if completed:
            # Return to tasks
            conn2 = sqlite3.connect(DB_PATH)
            cur2 = conn2.cursor()
            cur2.execute("SELECT id, title, type FROM tasks")
            tasks = cur2.fetchall()
            conn2.close()
            if not tasks:
                await update.message.reply_text("No tasks available yet.")
            else:
                buttons = [[InlineKeyboardButton(f"{t[1]} ({t[2]})", callback_data=f"user_task_{t[0]}")] for t in tasks]
                await update.message.reply_text("📋 Available Tasks:", reply_markup=InlineKeyboardMarkup(buttons))
            # Check for BSC
            await check_and_prompt_bsc(update, context, user_id)

        context.user_data.pop("pending_task_id", None)
        context.user_data.pop("pending_task_type", None)
        return

# -------------------- COMMANDS --------------------
async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id in ADMIN_IDS:
        await update.message.reply_text("⚙️ Admin Panel", reply_markup=admin_menu())
    else:
        await update.message.reply_text("❌ Admins only.")

async def draw_winners(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id not in ADMIN_IDS:
        await update.message.reply_text("❌ Admins only.")
        return
    # ... (same as before) ...

async def top_referrers(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # ... (same as before) ...

# -------------------- MAIN --------------------
if __name__ == "__main__":
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN not set in .env")
    app = ApplicationBuilder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("admin", admin_command))
    app.add_handler(CommandHandler("draw_winners", draw_winners))
    app.add_handler(CommandHandler("top", top_referrers))

    app.add_handler(CallbackQueryHandler(handle_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    logger.info("🚀 Airdrop Bot is running...")
    app.run_polling()
