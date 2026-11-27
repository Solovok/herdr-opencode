# Backlog

Задачи для будущих версий, улучшения и исследования.

## Phase 7+: Model Router улучшения

### Discriminative classifier для типов задач

**Приоритет:** Medium  
**Зависимости:** Phase 7 (базовый rule-based классификатор)

**Описание:**
Изучить доступные на рынке дискриминативные модели типа Jev (TypeSafe) для классификации задач вместо rule-based алгоритма.

**Цели:**
- Исследовать все доступные discriminative/classifier модели (Jev, OpenAI classifier endpoint, другие)
- Сравнить по критериям: latency, стоимость, детерминированность, объяснимость, API доступность
- Выбрать оптимальную для классификации типов задач (`small_change`, `code_review`, `debugging`, etc.)
- Реализовать как альтернативный backend для классификатора (через конфиг)
- Сохранить rule-based классификатор как fallback

**Преимущества:**
- Естественный язык вместо hardcoded правил
- Расширяемость (новый класс = одна строка)
- Адаптивность к сложным случаям
- Confidence scores для логирования

**Риски:**
- Внешняя зависимость и latency (~100ms)
- Требует API key и интернет
- Может быть менее детерминированным чем правила

**Решение:**
Hybrid подход — rule-based по умолчанию, discriminative модель опционально.

**Статус:** Backlog

---

## v2+: Web UI для Orchestrator API

**Приоритет:** Low  
**Зависимости:** Phase 5-8 (полный Orchestrator API)

**Описание:**
Веб-интерфейс для мониторинга и управления через Orchestrator REST API.

**Функции:**
- Дашборд: активные сессии, статусы, машины online/offline
- Usage & Budgets: графики расходов, процент использования бюджетов, historical data
- Accounts: список провайдеров/аккаунтов, балансы, квоты, auth статусы
- Sessions: детали сессии, последние сообщения, transcript, transfer history
- Alerts: лог событий (budget.warning, quota_low, session.failed)
- Actions: pause/stop session, approve/deny permissions (если runtime поддерживает)

**Стек (TBD):**
- Backend: FastAPI статическая раздача + API уже готово
- Frontend: React/Vue/Svelte + Chart.js/Recharts
- Auth: JWT или session-based
- Deploy: systemd + nginx reverse proxy

**Альтернативы:**
- Grafana + PostgreSQL datasource (для графиков usage)
- Metabase/Redash (для ad-hoc queries)

**Статус:** Backlog, v2+

---

## Phase 12 (идея): Telegram Mini App / Web UI

**Приоритет:** Medium  
**Зависимости:** Phase 10 (Gateway API, auth, events)

**Идея:** Часть функций, которые в чате выглядят тесно или неудобно, вынести в
Telegram Mini App и/или Web UI на `gateway.example.com`:

- графики usage по дням/моделям/проектам (в чате оставляем только ASCII-бары);
- полноценные списки сессий с фильтрами и пагинацией;
- дерево SharedArtifacts с просмотром build-info/manifest;
- approve/deny permissions с diff и рабочей директорией;
- создание сессий и бюджетов через формы вместо FSM-шагов;
- настройки (timezone, язык, уведомления) в одном экране;
- live-обновление статусов через events API.

**Почему Mini App:** тот же Telegram, но нормальные таблицы, графики и формы;
не нужно тащить отдельный браузерный UI и авторизацию.

**Требуется:** auth через Telegram initData, HTTPS, CSP, ограничение по
whitelist, Web UI на `gateway.example.com` (VDS уже с SSL).

**Из Phase 10 сюда перенесено:** EN-локализация и rich-графики (в чате
остаются ASCII-бары), расширенная аналитика usage.

**Статус:** Backlog, Phase 12. Не начинать до закрытия Phase 11.

---

## Herdr pane integration — реализовано

Автоматическое создание pane, список существующих panes, перенос pane,
chat mode и helper описаны в `docs/HERDR_HELPER.md` и `docs/HERDR_UI.md`.
