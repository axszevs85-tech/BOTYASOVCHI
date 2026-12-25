from telegram import Update
from telegram.ext import (Application, CommandHandler, CallbackQueryHandler, MessageHandler,
                          PreCheckoutQueryHandler, TypeHandler, filters)
from core import BOT_TOKEN
import flow, manage, pay, admin, webapp, backup


async def callbacks(update, ctx):
    d = update.callback_query.data
    if d == "list" or d.startswith("b:"):
        await manage.dispatch(update, ctx)
    else:
        await flow.flow_cb(update, ctx)


async def on_start(app):
    await backup.restore(app.bot)
    await webapp.start_web(app)


async def on_stop(app):
    await backup.save(app.bot)


def main():
    app = Application.builder().token(BOT_TOKEN).post_init(on_start).post_stop(on_stop).concurrent_updates(True).build()
    app.add_handler(TypeHandler(Update, admin.track), group=-1)   # foydalanuvchilar ro'yxatini yuritadi
    app.add_handler(CommandHandler(["start", "menu"], flow.start))
    app.add_handler(CommandHandler("admin", admin.panel))
    app.add_handler(CallbackQueryHandler(admin.cb, pattern="^adm:"))
    app.add_handler(CommandHandler(["allow", "deny", "hammasi", "obunachilar"], flow.admin_cmd))
    app.add_handler(CommandHandler("obuna", pay.sub_cmd))
    app.add_handler(CommandHandler("paysupport", pay.paysupport))
    app.add_handler(PreCheckoutQueryHandler(pay.pre_checkout))
    app.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, pay.paid))
    app.add_handler(CallbackQueryHandler(callbacks))
    app.add_handler(MessageHandler((filters.TEXT & ~filters.COMMAND) | filters.Document.ALL, flow.on_message))
    app.job_queue.run_repeating(pay.expire_check, interval=3600, first=120)
    app.job_queue.run_repeating(backup.job, interval=60, first=30)
    app.run_polling()


if __name__ == "__main__":
    main()
  
