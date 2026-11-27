# Herdr UI и panes

Herdr — терминальный UI; оркестратор создаёт headless OpenCode-сессию и
**автоматически открывает её в pane Herdr** через machine helper.

## Автоматическое поведение

1. Создали logical session в Telegram → на машине-владельце появился
   workspace/pane с `opencode --session <runtime_id>`.
2. Отправили сообщение в Telegram → оно уходит в OpenCode; TUI в pane видит ту
   же сессию.
3. Перенесли сессию на другую машину → старый pane закрыт, новый создан на
   target с новым runtime ID.
4. Архивировали сессию → pane закрыт.

## Существующие panes

Уже открытые panes видны в Telegram. Важно: pane — это окно, а не сессия.
Тема создаётся только после того, как в pane появилась OpenCode-сессия
(первое отправленное сообщение). Пока промпт набран, но не отправлен,
импортировать нечего:

**Herdr panes → машина → pane**

Можно посмотреть вывод и отправить текст. Это не logical session, поэтому
история/архив к ней не применяются.

## Chat mode

В карточке активной logical session:

**💬 Войти в чат**

После входа весь текст уходит в сессию, ответы модели приходят в Telegram.
Выход — кнопка **🚪 Выйти из чата** или `/exit`.

## Диагностика

Если pane не появился, проверьте:

```bash
systemctl --user status herdr-helper.service
curl -H "Authorization: Bearer $(cat ~/.config/herdr-helper/token)" \
  http://$(tailscale ip -4):49375/health
```

Подробнее: `docs/HERDR_HELPER.md`.
