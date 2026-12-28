"""Строки интерфейса: русский (по умолчанию) и английский."""

from __future__ import annotations

from typing import Any

DEFAULT_LANG = "ru"
SUPPORTED_LANGS = ("ru", "en")

DEFAULT_WELCOME_RU = (
    "Добро пожаловать в Video Downloader PRO!\n\n"
    "Здесь ты можешь удобно скачивать видео и аудио с поддерживаемых платформ.\n\n"
    "Просто отправь ссылку, выбери подходящее качество и получи готовый файл прямо в Telegram.\n\n"
    "Возможности:\n"
    "🎬 Видео в разных качествах.\n"
    "🎵 Отдельное скачивание аудио.\n"
    "⚡ Быстрая обработка.\n"
    "📁 Удобный выбор формата.\n"
    "🛡️ Безопасная обработка файлов.\n"
    "📥 История загрузок и повтор в один клик.\n"
    "📚 Скачивание плейлистов.\n"
    "🖼 Фото-посты и карусели из Instagram и TikTok.\n"
    "💾 Примерный размер файла до скачивания.\n"
    "🌐 Русский и английский интерфейс.\n\n"
    "Готов начать? Отправь ссылку на видео!"
)

DEFAULT_WELCOME_EN = (
    "Welcome to Video Downloader PRO!\n\n"
    "Here you can easily download video and audio from supported platforms.\n\n"
    "Just send a link, choose a quality, and get the file right in Telegram.\n\n"
    "Features:\n"
    "🎬 Video in different qualities.\n"
    "🎵 Separate audio download.\n"
    "⚡ Fast processing.\n"
    "📁 Easy format choice.\n"
    "🛡️ Safe file handling.\n"
    "📥 Download history and one-click repeat.\n"
    "📚 Playlist downloads.\n"
    "🖼 Photo posts and carousels from Instagram and TikTok.\n"
    "💾 Approximate file size before download.\n"
    "🌐 Russian and English interface.\n\n"
    "Ready? Send a video link!"
)

STRINGS: dict[str, dict[str, str]] = {
    "ru": {
        "btn_video": "🎬 Скачать видео",
        "btn_audio": "🎵 Скачать аудио",
        "btn_downloads": "📥 Мои загрузки",
        "btn_help": "❓ Помощь",
        "btn_about": "ℹ️ О боте",
        "btn_settings": "⚙️ Настройки",
        "btn_support": "🆘 Поддержка",
        "btn_support_contact": "✉️ Написать владельцу",
        "btn_back": "⬅️ Назад",
        "btn_menu": "🏠 Главное меню",
        "btn_cancel": "✖️ Отмена",
        "btn_close": "✖️ Закрыть",
        "btn_retry": "🔄 Попробовать снова",
        "btn_check_sub": "✅ Проверить подписку",
        "btn_confirm": "✅ Да, отправить",
        "btn_edit": "✏️ Изменить",
        "btn_refresh": "🔄 Обновить",
        "btn_repeat_n": "🔁 Повторить {num}",
        "btn_remove_n": "🗑 Убрать {num}",
        "menu_title": "🎬 <b>Video Downloader PRO</b>\n━━━━━━━━━━━━━━━\n\n<i>Выбери, что хочешь сделать:</i>",
        "menu_prompt": "Выбери действие в меню ниже.",
        "video_prompt": "🎬 <b>Скачать видео</b>\n\nОтправь ссылку на видео — покажу карточку с доступными качествами.",
        "audio_prompt": "🎵 <b>Скачать аудио</b>\n\nОтправь ссылку — покажу доступные форматы звука.",
        "link_prompt": "Просто отправь ссылку на видео или аудио.",
        "looking": "⏳ Смотрю ссылку…",
        "help_text": (
            "❓ <b>Помощь</b>\n━━━━━━━━━━━━━━━\n\n"
            "• Отправь ссылку на видео или аудио — я покажу карточку с обложкой, названием и качествами.\n"
            "• Выбери качество кнопкой: «Лучшее», 1080p, 720p, 480p, 360p, «Только аудио» или «Авто».\n"
            "• «Авто» берёт твои настройки: предпочтительное качество и формат.\n"
            "• Во время загрузки доступна кнопка «Отмена».\n\n"
            "<blockquote>📏 <b>Лимиты:</b> файл до {max_size_mb} МБ, {daily_text}.</blockquote>\n"
            "<i>В «Настройках» можно выбрать качество, формат, язык и уведомления.\n"
            "История — в «Мои загрузки».</i>"
        ),
        "support_default_text": (
            "Если возникли проблемы с ботом или нашли баг, напишите мне. Я постараюсь помочь."
        ),
        "help_no_limit": "без дневного лимита",
        "help_daily": "до {daily_limit} загрузок в день",
        "about_text": (
            "ℹ️ <b>Video Downloader PRO</b>\n━━━━━━━━━━━━━━━\n\n"
            "Скачивает видео и аудио с YouTube, TikTok, Instagram, Facebook, X, Vimeo и других платформ, "
            "которые поддерживает yt-dlp.\n\n"
            "<blockquote>🛠 Работает на Python, aiogram 3 и yt-dlp.\n🔒 Файлы удаляются с сервера сразу после отправки.</blockquote>"
        ),
        "unsupported": "😕 Эта ссылка не поддерживается. Проверь её или пришли другую.",
        "private": "🔒 Это видео приватное или доступно только участникам.",
        "geo": "🌍 Видео недоступно в регионе сервера.",
        "age": "🔞 Видео с возрастным ограничением — войти под аккаунтом нельзя.",
        "login": "🔐 Платформа требует вход в аккаунт.",
        "youtube_login": "YouTube просит вход с сервера. Владелец может добавить cookies в админке.",
        "live": "📡 Прямые эфиры скачать нельзя.",
        "unavailable": "😕 Видео недоступно: удалено или не существует.",
        "download_failed": "Не получилось скачать этот файл 😔 Попробуй ещё раз или пришли другую ссылку.",
        "send_failed": "😔 Не получилось отправить файл в Telegram. Попробуй ещё раз.",
        "convert_failed": "😔 Ошибка конвертации файла. Попробуй другое качество.",
        "timeout": "⏱ Загрузка заняла слишком много времени и была остановлена.",
        "disk_full": "💽 На сервере недостаточно места для загрузки. Попробуй качество поменьше или позже.",
        "ssrf_blocked": "⛔ Эта ссылка ведёт на внутренний адрес и не может быть обработана.",
        "link_invalid": "😕 Ссылка выглядит неверно. Пришли ссылку вида https://…",
        "file_unsafe": "⛔ Файл не прошёл проверку безопасности и не был отправлен.",
        "too_large": (
            "😔 Файл слишком большой для Telegram: больше {limit}.\n"
            "{hint}"
        ),
        "too_large_hint": "Я попробовал качество пониже и звук, но всё равно не влезло. Попробуй короткое видео.",
        "too_large_hint_auto": "Попробуй выбрать качество пониже.",
        "cancelled": "✖️ Загрузка отменена. Файлы удалены.",
        "banned": "🚫 Ты заблокирован и не можешь пользоваться ботом. Напиши владельцу.",
        "too_fast": "🐢 Слишком быстро. Подожди пару секунд и попробуй снова.",
        "maintenance": "🛠 Сейчас техническое обслуживание. Загрузки временно выключены, попробуй позже.",
        "no_access": "⛔ Нет доступа.",
        "admin_only": "⛔ Эта команда только для администрации.",
        "sub_required": (
            "📢 <b>Нужна подписка</b>\n\n"
            "Чтобы скачивать видео, подпишись на каналы ниже, потом нажми «Проверить подписку».\n\n{channels}\n{message}"
        ),
        "sub_ok": "✅ Подписка подтверждена. Теперь можно скачивать!",
        "sub_not_ok": "❌ Подписка пока не найдена. Подпишись на все каналы и нажми кнопку ещё раз.",
        "daily_limit": "📊 Дневной лимит закончился: {limit} загрузок в день. Возвращайся завтра.",
        "card_caption": "🎬 <b>{title}</b>\n━━━━━━━━━━━━━━━\n\n🌐 Платформа: <b>{platform}</b>\n👤 Автор: <b>{author}</b>\n⏱ Длительность: <b>{duration}</b>\n📦 Доступно: <b>{qualities}</b>",
        "card_size": "💾 Размер: <b>{size}</b>",
        "card_size_unknown": "💾 Размер: <i>определю после выбора качества</i>",
        "card_gallery": "🖼 <b>{title}</b>\n━━━━━━━━━━━━━━━\n\n🌐 Платформа: <b>{platform}</b>\n👤 Автор: <b>{author}</b>\n📦 В посте: <b>{photos} фото</b>, <b>{videos} видео</b>",
        "gallery_button": "📥 Скачать всё ({count})",
        "card_playlist": "📚 Плейлист: <b>{count}</b> видео · скачаю первые <b>{limit}</b>",
        "card_playlist_truncated": "📚 Плейлист: <b>{count}+</b> видео · скачаю первые <b>{limit}</b>",
        "choose_quality": "Выбери качество:",
        "choose_audio": "Выбери формат звука:",
        "card_expired": "⏳ Карточка устарела. Отправь ссылку ещё раз.",
        "quality_missing": "😕 Такого качества нет у этого видео. Выбери другое из доступных.",
        "quality_already": "Эта загрузка уже идёт.",
        "audio_only_video": "У этого видео нет отдельной аудиодорожки — скачаю звук из видео.",
        "q_best": "✨ Лучшее",
        "q_1080": "1080p",
        "q_720": "720p",
        "q_480": "480p",
        "q_360": "360p",
        "q_audio": "🎵 Только аудио",
        "q_auto": "🤖 Авто",
        "a_m4a": "🎵 M4A · без конвертации",
        "a_mp3": "🎧 MP3 · с конвертацией",
        "queued": "⏳ В очереди: <b>{title}</b> ({label})",
        "downloading": "⬇️ Скачиваю: <b>{title}</b> ({label})\n{bar} {percent}\n{downloaded}{total} {speed}",
        "processing": "⚙️ Обрабатываю файл: <b>{title}</b> ({label})",
        "done_caption": "✅ <b>{title}</b> ({label}, {size})",
        "file_caption": "<b>{title}</b>",
        "download_progress": "⬇️ Скачиваю: <b>{title}</b> ({label})\n{bar} {percent}\n{downloaded}{total} {speed}",
        "playlist_started": "📚 Скачиваю плейлист: <b>{title}</b> — {count} видео, по одному.",
        "playlist_done": "📚 Плейлист готов: отправлено {sent}, не удалось {failed}.",
        "playlist_single_fail": "😔 Видео {index} не скачалось: {reason}",
        "streams_limit": "⚠️ Сейчас сервер занят другими загрузками. Твоя задача в очереди, подожди немного.",
        "queue_wait": "⏳ Жду очередь…",
        "downloads_title": "📥 <b>Мои загрузки</b>\n<i>последние {count}</i>",
        "downloads_empty": "📥 <b>Мои загрузки</b>\n━━━━━━━━━━━━━━━\n\n<i>Пока пусто. Отправь ссылку, чтобы начать!</i>",
        "downloads_row": "{num}. {status} <b>{title}</b>\n    {quality} · {size} · {date}",
        "st_done": "✅",
        "st_failed": "❌",
        "st_too_large": "📦",
        "st_cancelled": "✖️",
        "st_queued": "⏳",
        "st_running": "⬇️",
        "downloads_not_found": "⏳ Запись не найдена. Обнови список.",
        "downloads_removed": "🗑 Убрано из истории.",
        "settings_title": "⚙️ <b>Настройки</b>\n━━━━━━━━━━━━━━━",
        "settings_quality": "Качество для «Авто»: <b>{value}</b>",
        "settings_format": "Формат звука: <b>{value}</b>",
        "settings_language": "Язык: <b>{value}</b>",
        "settings_notifications": "Уведомления о готовности: <b>{value}</b>",
        "settings_quality_btn": "🎬 Качество: {value}",
        "settings_format_btn": "🎵 Формат: {value}",
        "settings_language_btn": "🌐 Язык: {value}",
        "settings_notif_btn": "🔔 Уведомления: {value}",
        "on": "вкл",
        "off": "выкл",
        "lang_ru": "Русский",
        "lang_en": "English",
        "fmt_mp4": "MP4 (видео)",
        "fmt_mp3": "MP3 (аудио)",
        "fmt_m4a": "M4A (аудио)",
        "pref_video": "Видео",
        "pref_audio": "Аудио",
        "settings_saved": "✅ Сохранено.",
        "notif_done": "🔔 <b>{title}</b> ({size}) готово и отправлено.",
        "notif_off": "Уведомления выключены — файл приходит только ответом на загрузку.",
        "stats_header": "📊 <b>Статистика</b>",
        "stats_denied": "⛔ Команда /stats только для администрации.",
        "welcome_back": "С возвращением, {name}!",
        "sub_check_ok_cb": "Подписка есть. Можно скачивать!",
        "sub_check_missing_cb": "Подписка не найдена.",
        "generic_error": "😔 Что-то пошло не так. Попробуй ещё раз чуть позже.",
        "sub_disabled": "Обязательная подписка сейчас выключена.",
        "no_active_downloads": "Нет активных загрузок.",
        "downloads_disabled": "⏸ Загрузки временно выключены администрацией. Попробуй позже.",
    },
    "en": {
        "btn_video": "🎬 Download video",
        "btn_audio": "🎵 Download audio",
        "btn_downloads": "📥 My downloads",
        "btn_help": "❓ Help",
        "btn_about": "ℹ️ About",
        "btn_settings": "⚙️ Settings",
        "btn_support": "🆘 Support",
        "btn_support_contact": "✉️ Message the owner",
        "btn_back": "⬅️ Back",
        "btn_menu": "🏠 Main menu",
        "btn_cancel": "✖️ Cancel",
        "btn_close": "✖️ Close",
        "btn_retry": "🔄 Try again",
        "btn_check_sub": "✅ Check subscription",
        "btn_confirm": "✅ Yes, send",
        "btn_edit": "✏️ Edit",
        "btn_refresh": "🔄 Refresh",
        "btn_repeat_n": "🔁 Repeat {num}",
        "btn_remove_n": "🗑 Remove {num}",
        "menu_title": "🎬 <b>Video Downloader PRO</b>\n━━━━━━━━━━━━━━━\n\n<i>What would you like to do?</i>",
        "menu_prompt": "Choose an action below.",
        "video_prompt": "🎬 <b>Download video</b>\n\nSend a video link — I will show a card with available qualities.",
        "audio_prompt": "🎵 <b>Download audio</b>\n\nSend a link — I will show available audio formats.",
        "link_prompt": "Just send a video or audio link.",
        "looking": "⏳ Looking at the link…",
        "help_text": (
            "❓ <b>Help</b>\n━━━━━━━━━━━━━━━\n\n"
            "• Send a video or audio link — I will show a card with the cover, title and qualities.\n"
            "• Pick a quality: Best, 1080p, 720p, 480p, 360p, Audio only or Auto.\n"
            "• Auto uses your settings: preferred quality and format.\n"
            "• You can cancel any time during download.\n\n"
            "<blockquote>📏 <b>Limits:</b> file up to {max_size_mb} MB, {daily_text}.</blockquote>\n"
            "<i>In Settings you can choose quality, format, language and notifications.\n"
            "History is in My downloads.</i>"
        ),
        "support_default_text": (
            "If you have problems with the bot or found a bug, write to me. I will try to help."
        ),
        "help_no_limit": "no daily limit",
        "help_daily": "up to {daily_limit} downloads a day",
        "about_text": (
            "ℹ️ <b>Video Downloader PRO</b>\n━━━━━━━━━━━━━━━\n\n"
            "Downloads video and audio from YouTube, TikTok, Instagram, Facebook, X, Vimeo and other "
            "platforms supported by yt-dlp.\n\n"
            "<blockquote>🛠 Built with Python, aiogram 3 and yt-dlp.\n🔒 Files are removed from the server right after sending.</blockquote>"
        ),
        "unsupported": "😕 This link is not supported. Check it or send another one.",
        "private": "🔒 This video is private or for members only.",
        "geo": "🌍 The video is not available in the server region.",
        "age": "🔞 Age-restricted video — sign-in is not possible.",
        "login": "🔐 The platform requires an account.",
        "youtube_login": "YouTube asks for a sign-in from the server. The owner can add cookies in the admin panel.",
        "live": "📡 Live streams cannot be downloaded.",
        "unavailable": "😕 Video unavailable: removed or does not exist.",
        "download_failed": "Could not download this file 😔 Try again or send another link.",
        "send_failed": "😔 Could not send the file to Telegram. Try again.",
        "convert_failed": "😔 File conversion failed. Try another quality.",
        "timeout": "⏱ The download took too long and was stopped.",
        "disk_full": "💽 Not enough disk space on the server. Try a lower quality or come back later.",
        "ssrf_blocked": "⛔ This link points to an internal address and cannot be processed.",
        "link_invalid": "😕 The link looks wrong. Send a link like https://…",
        "file_unsafe": "⛔ The file failed the safety check and was not sent.",
        "too_large": "😔 The file is too large for Telegram: over {limit}.\n{hint}",
        "too_large_hint": "I tried lower quality and audio, but nothing fit. Try a shorter video.",
        "too_large_hint_auto": "Try a lower quality.",
        "cancelled": "✖️ Download cancelled. Files removed.",
        "banned": "🚫 You are blocked and cannot use the bot. Contact the owner.",
        "too_fast": "🐢 Too fast. Wait a few seconds and try again.",
        "maintenance": "🛠 Maintenance in progress. Downloads are off, try later.",
        "no_access": "⛔ Access denied.",
        "admin_only": "⛔ This command is for administrators only.",
        "sub_required": (
            "📢 <b>Subscription required</b>\n\n"
            "Subscribe to the channels below, then press Check subscription.\n\n{channels}\n{message}"
        ),
        "sub_ok": "✅ Subscription confirmed. You can download now!",
        "sub_not_ok": "❌ Subscription not found yet. Subscribe to all channels and press the button again.",
        "daily_limit": "📊 Daily limit reached: {limit} downloads a day. Come back tomorrow.",
        "card_caption": "🎬 <b>{title}</b>\n━━━━━━━━━━━━━━━\n\n🌐 Platform: <b>{platform}</b>\n👤 Author: <b>{author}</b>\n⏱ Duration: <b>{duration}</b>\n📦 Available: <b>{qualities}</b>",
        "card_size": "💾 Size: <b>{size}</b>",
        "card_size_unknown": "💾 Size: <i>will show after you pick a quality</i>",
        "card_gallery": "🖼 <b>{title}</b>\n━━━━━━━━━━━━━━━\n\n🌐 Platform: <b>{platform}</b>\n👤 Author: <b>{author}</b>\n📦 In post: <b>{photos} photos</b>, <b>{videos} videos</b>",
        "gallery_button": "📥 Download all ({count})",
        "card_playlist": "📚 Playlist: <b>{count}</b> videos · I will download the first <b>{limit}</b>",
        "card_playlist_truncated": "📚 Playlist: <b>{count}+</b> videos · I will download the first <b>{limit}</b>",
        "choose_quality": "Pick a quality:",
        "choose_audio": "Pick an audio format:",
        "card_expired": "⏳ The card is outdated. Send the link again.",
        "quality_missing": "😕 This video has no such quality. Pick another one.",
        "quality_already": "This download is already running.",
        "audio_only_video": "This video has no separate audio track — I will extract sound from the video.",
        "q_best": "✨ Best",
        "q_1080": "1080p",
        "q_720": "720p",
        "q_480": "480p",
        "q_360": "360p",
        "q_audio": "🎵 Audio only",
        "q_auto": "🤖 Auto",
        "a_m4a": "🎵 M4A · no conversion",
        "a_mp3": "🎧 MP3 · with conversion",
        "queued": "⏳ Queued: <b>{title}</b> ({label})",
        "downloading": "⬇️ Downloading: <b>{title}</b> ({label})\n{bar} {percent}\n{downloaded}{total} {speed}",
        "processing": "⚙️ Processing: <b>{title}</b> ({label})",
        "done_caption": "✅ <b>{title}</b> ({label}, {size})",
        "file_caption": "<b>{title}</b>",
        "download_progress": "⬇️ Downloading: <b>{title}</b> ({label})\n{bar} {percent}\n{downloaded}{total} {speed}",
        "playlist_started": "📚 Downloading playlist: <b>{title}</b> — {count} videos, one by one.",
        "playlist_done": "📚 Playlist done: sent {sent}, failed {failed}.",
        "playlist_single_fail": "😔 Video {index} failed: {reason}",
        "streams_limit": "⚠️ The server is busy. Your job is queued, please wait.",
        "queue_wait": "⏳ Waiting in queue…",
        "downloads_title": "📥 <b>My downloads</b>\n<i>last {count}</i>",
        "downloads_empty": "📥 <b>My downloads</b>\n━━━━━━━━━━━━━━━\n\n<i>Empty for now. Send a link to start!</i>",
        "downloads_row": "{num}. {status} <b>{title}</b>\n    {quality} · {size} · {date}",
        "st_done": "✅",
        "st_failed": "❌",
        "st_too_large": "📦",
        "st_cancelled": "✖️",
        "st_queued": "⏳",
        "st_running": "⬇️",
        "downloads_not_found": "⏳ Record not found. Refresh the list.",
        "downloads_removed": "🗑 Removed from history.",
        "settings_title": "⚙️ <b>Settings</b>\n━━━━━━━━━━━━━━━",
        "settings_quality": "Quality for Auto: <b>{value}</b>",
        "settings_format": "Audio format: <b>{value}</b>",
        "settings_language": "Language: <b>{value}</b>",
        "settings_notifications": "Ready notifications: <b>{value}</b>",
        "settings_quality_btn": "🎬 Quality: {value}",
        "settings_format_btn": "🎵 Format: {value}",
        "settings_language_btn": "🌐 Language: {value}",
        "settings_notif_btn": "🔔 Notifications: {value}",
        "on": "on",
        "off": "off",
        "lang_ru": "Русский",
        "lang_en": "English",
        "fmt_mp4": "MP4 (video)",
        "fmt_mp3": "MP3 (audio)",
        "fmt_m4a": "M4A (audio)",
        "pref_video": "Video",
        "pref_audio": "Audio",
        "settings_saved": "✅ Saved.",
        "notif_done": "🔔 <b>{title}</b> ({size}) is ready and sent.",
        "notif_off": "Notifications are off — the file comes only as the reply to your download.",
        "stats_header": "📊 <b>Statistics</b>",
        "stats_denied": "⛔ The /stats command is for administrators only.",
        "welcome_back": "Welcome back, {name}!",
        "sub_check_ok_cb": "Subscription confirmed. You can download!",
        "sub_check_missing_cb": "Subscription not found.",
        "generic_error": "😔 Something went wrong. Try again a bit later.",
        "sub_disabled": "Subscription check is off now.",
        "no_active_downloads": "No active downloads.",
        "downloads_disabled": "⏸ Downloads are temporarily turned off by the administration. Try later.",
    },
}

QUALITY_LABELS = {
    "ru": {
        "best": "Лучшее",
        "1080": "1080p",
        "720": "720p",
        "480": "480p",
        "360": "360p",
        "audio": "Только аудио",
        "auto": "Авто",
        "mp3": "MP3",
        "m4a": "M4A",
    },
    "en": {
        "best": "Best",
        "1080": "1080p",
        "720": "720p",
        "480": "480p",
        "360": "360p",
        "audio": "Audio only",
        "auto": "Auto",
        "mp3": "MP3",
        "m4a": "M4A",
    },
}


def normalize_lang(lang: str | None) -> str:
    return "en" if lang == "en" else DEFAULT_LANG


def t(lang: str | None, key: str, **kwargs: Any) -> str:
    table = STRINGS[normalize_lang(lang)]
    template = table.get(key) or STRINGS[DEFAULT_LANG].get(key) or key
    try:
        return template.format(**kwargs)
    except (KeyError, IndexError, ValueError):
        return template


def quality_name(lang: str | None, quality: str) -> str:
    return QUALITY_LABELS[normalize_lang(lang)].get(quality, quality)


def quality_title(lang: str | None, kind: str, quality: str) -> str:
    if kind == "audio":
        return quality_name(lang, quality)
    if quality == "auto":
        return quality_name(lang, "auto")
    return quality_name(lang, quality)
