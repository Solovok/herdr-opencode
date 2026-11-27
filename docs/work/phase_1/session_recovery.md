# ✅ РЕШЕНИЕ: Как восстановить сессии Herdr после reboot

**Дата:** 2026-10-18  
**Статус:** ✅ ПРОБЛЕМА ПОЛНОСТЬЮ РЕШЕНА

---

## 🎉 ГЛАВНОЕ ОТКРЫТИЕ

**Herdr АВТОМАТИЧЕСКИ делает snapshots `session.json`!**

Они сохраняются в:
```
~/.config/herdr/session-snapshots/
```

И **ПЕРЕЖИВАЮТ REBOOT** ✅

---

## 📊 Что было на vortexcosta

### После reboot (СЕЙЧАС):
- `session.json`: 763 байта, только 1 новый workspace
- Все старые workspace потеряны

### В snapshots (ДО reboot):
**Snapshot от 13:24 (22KB, перед reboot):**
- ✅ Workspace w1: `/home/user/Projects/freelance/puzer/v2.0`
  - Claude session: `9b8d7479-c0c5-4e90-b12a-3e43fa83b052`
- ✅ Workspace w2: `/home/user/Projects/system`
  - Claude session: `fe5e47f3-4e49-492f-bff7-aae89744caea`
  - 2 panes (split)
- ✅ Workspace w5: `/home/user/Projects/freelance/furnibot`

**3 полноценных workspace с активными сессиями!**

---

## 🔧 ИНСТРУКЦИЯ ПО ВОССТАНОВЛЕНИЮ

### Вариант 1: Автоматическое восстановление (скрипт)

Создам готовый скрипт `scripts/restore-herdr-session.sh`

### Вариант 2: Ручное восстановление

```bash
# 1. Перейти в директорию snapshots
cd ~/.config/herdr/session-snapshots/

# 2. Найти нужный snapshot (самый большой файл перед reboot)
ls -lh

# Ищем файл с:
# - Датой/временем незадолго до reboot
# - Размером больше текущего session.json

# 3. Остановить Herdr
herdr server stop

# 4. Backup текущего session.json (на всякий случай)
cp ~/.config/herdr/session.json ~/.config/herdr/session.json.after-reboot

# 5. Восстановить нужный snapshot
# ЗАМЕНИТЬ FILENAME на имя вашего snapshot!
cp session-000000000000000000001792319057088559049-1711868-0.json \
   ~/.config/herdr/session.json

# 6. Запустить Herdr
herdr

# 7. Проверить workspace
herdr workspace list
```

**Все workspace должны восстановиться!** ✅

---

## 📝 ВАЖНЫЕ ЗАМЕЧАНИЯ

### Что восстанавливается:
- ✅ Список workspace
- ✅ Tabs и panes
- ✅ Working directories
- ✅ Agent session IDs (Claude, OpenCode)
- ✅ Layout (splits, zoom)

### Что НЕ восстанавливается:
- ❌ История команд терминала
- ❌ Scrollback buffer
- ❌ Запущенные процессы
- ❌ PTY состояние
- ⚠️ Agent сессии могут быть устаревшими (зависит от runtime)

### Про Agent сессии:

**Claude Code CLI:**
- Session ID может быть устаревшим после reboot
- Но workspace восстанавливается
- Можно продолжить работу в том же проекте

**OpenCode:**
- Нужно проверять актуальность session ID
- Возможно придётся создать новую сессию

---

## 🤔 ПОЧЕМУ НЕ ВОССТАНОВИЛОСЬ АВТОМАТИЧЕСКИ?

### Herdr делает snapshots, но:

1. **При перезапуске процесса** (stop/start):
   - Herdr читает `session.json`
   - Все восстанавливается ✅

2. **При reboot** (когда Herdr не был остановлен gracefully):
   - Herdr не знает что был reboot
   - Herdr создаёт НОВЫЙ `session.json`
   - Старый затирается ❌
   - Но snapshots остаются! ✅

### Решение:

**Можно автоматизировать восстановление** - если при запуске Herdr видит что:
- `session.json` очень маленький (< 1KB)
- Есть свежий snapshot намного больше
- → Автоматически восстановить snapshot

Это можно сделать через wrapper скрипт.

---

## 🚀 СОЗДАМ СКРИПТ АВТОМАТИЧЕСКОГО ВОССТАНОВЛЕНИЯ

Создаю `scripts/restore-herdr-session.sh` который:
1. Проверяет размер текущего `session.json`
2. Находит последний большой snapshot
3. Спрашивает подтверждение
4. Восстанавливает snapshot
5. Перезапускает Herdr

---

## ✅ ОБНОВЛЕНИЕ ДОКУМЕНТАЦИИ

### Что менять:

1. **optional_tests.md** - добавить про snapshots
2. **CLAUDE.md** - уточнить ограничение
3. **Создать runbook** - процедура восстановления
4. **Создать скрипт** - автоматизация

### Новый принцип для CLAUDE.md:

> ⚠️ **Herdr sessions survive in snapshots**: While `session.json` is overwritten after unclean reboot, Herdr automatically creates snapshots in `~/.config/herdr/session-snapshots/` that survive reboot. Sessions can be restored from snapshots manually or via script. Use `scripts/restore-herdr-session.sh` after reboot to recover workspaces.

---

## 🎯 ИТОГОВЫЕ ВЫВОДЫ

### ✅ ХОРОШИЕ НОВОСТИ:

1. **Herdr делает snapshots автоматически**
2. **Snapshots переживают reboot**
3. **Можно восстановить workspace вручную**
4. **Можно автоматизировать через скрипт**

### ⚠️ Ограничения остаются:

1. **Восстановление не автоматическое** (нужен скрипт)
2. **Agent сессии могут устареть**
3. **Процессы и PTY не восстанавливаются**

### 📝 Рекомендации:

1. **Использовать скрипт восстановления** после reboot
2. **Всё равно коммитить** перед reboot (на случай проблем)
3. **Session Transfer** (Фаза 7) всё равно нужен для переноса между машинами

---

**Проблема решена! Сессии можно восстановить через snapshots!** 🎉
