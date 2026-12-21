7)\n💔 Молчание — каждые 2 часа −1 сердце\n🌙 С 22:00 до 10:00 сердца не меняются\n📊 Дневная статистика сбрасывается в полночь, сердца — нет")


ACTIVITY_TYPES = {"text", "photo", "video", "sticker", "animation", "voice", "video_note", "audio", "document", "location", "contact", "poll", "dice", "game"}

@router.message()
async def on_activity(message: Message):
    if message.chat.type == "private" or not message.from_user or message.from_user.is_bot or message.content_type not in ACTIVITY_TYPES:
        return
    now = now_local()
    today = now.date().isoformat()
    user = storage.ensure_user(message.chat.id, message.from_user.id, message.from_user.username, message.from_user.full_name)
    if user["daily_date"] != today:
        user["daily_messages"] = 0
        user["daily_date"] = today
    user["daily_messages"] += 1
    user["total_messages"] += 1
    user["last_message_at"] = now.isoformat()
    user["pending_losses"] = 0
    if not is_quiet_hours(now):
        last_gain = datetime.fromisoformat(user["last_heart_gain"])
        if (now - last_gain).total_seconds() >= HEART_GAIN_INTERVAL_MIN * 60 and user["hearts"] < MAX_HEARTS:
            user["hearts"] += 1
            user["total_hearts"] += 1
            user["last_heart_gain"] = now.isoformat()
    storage.save()


async def heart_decay_loop():
    log.info("Decay task started")
    while True:
        try:
            await asyncio.sleep(DECAY_CHECK_SEC)
            now = now_local()
            changed = False
            for chat_data in storage.data["chats"].values():
                for user in chat_data.get("users", {}).values():
                    try:
                        last_msg = datetime.fromisoformat(user["last_message_at"])
                        expected = compute_active_seconds(last_msg, now) // (HEART_LOSS_INTERVAL_MIN * 60)
                        current = user.get("pending_losses", 0)
                        if expected > current:
                            user["hearts"] = max(0, user["hearts"] - (expected - current))
                            user["pending_losses"] = expected
                            changed = True
                    except Exception: pass
            if changed: storage.save()
        except asyncio.CancelledError: raise
        except Exception: log.exception("Decay loop error")


# ============ WEB SERVER ДЛЯ RENDER ============
async def health_check(request: web.Request) -> web.Response:
    """Этот эндпоинт нужен, чтобы Render видел, что сервис жив"""
    return web.Response(text="Bot is running!")


async def on_startup(app: web.Application):
    """При старте сообщаем Telegram, куда присылать обновления"""
    if not WEBHOOK_URL:
        log.error("WEBHOOK_URL не задан! Укажи его в переменных окружения Render.")
        return
    webhook_path = "/webhook"
    full_url = f"{WEBHOOK_URL.rstrip('/')}{webhook_path}"
    log.info(f"Устанавливаю webhook: {full_url}")
    await bot.set_webhook(url=full_url, drop_pending_updates=True)
    # Запускаем фоновую задачу для снятия сердец
    app["decay_task"] = asyncio.create_task(heart_decay_loop())


async def on_shutdown(app: web.Application):
    """Корректно останавливаем задачи при выключении"""
    task = app.get("decay_task")
    if task:
        task.cancel()
        try: await task
        except asyncio.CancelledError: pass
    await bot.session.close()


def main():
    app = web.Application()
    app.router.add_get("/", health_check)
    app.on_startup.append(on_startup)
    app.on_shutdown.append(on_shutdown)

    # aiogram сам обработает POST-запросы от Telegram на /webhook
    SimpleRequestHandler(dispatcher=dp, bot=bot).register(app, path="/webhook")
    setup_application(app, dp, bot=bot)

    log.info(f"Starting web server on 0.0.0.0:{PORT}")
    web.run_app(app, host="0.0.0.0", port=PORT)


if name == "main":
    main()
