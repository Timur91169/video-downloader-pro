# Восстановление проекта из архива

Репозиторий содержит архив проекта, разбитый на 8 частей (project.tar.gz.part1 .. part8).

## Восстановление на сервере (Linux)

```bash
cat project.tar.gz.part* | base64 -d > project.tar.gz
tar xzf project.tar.gz
```

После распаковки:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# вставь BOT_TOKEN и OWNER_ID в .env
python bot.py
```

Файлы .env и cookies.txt не включены в архив (секреты).
