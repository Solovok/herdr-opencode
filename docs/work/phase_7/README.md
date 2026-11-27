# Phase 7: Policy Engine & Model Router

**Статус:** ✅ Завершена 2026-10-23

## Цель

Реализовать интеллектуальную маршрутизацию запросов на модели и контроль доступа через Policy Engine.

## Выполненные задачи

### 1. Router Module

**TaskClassifier** (`src/router/task_classifier.py`)
- Rule-based классификация задач по 8 типам
- Heuristic scoring на основе:
  - Keywords в prompt (architecture, debug, typo)
  - Diff stats (files_changed, lines_added/deleted)
  - Required tools (hardware, documentation)
  - Session history (consecutive small changes)
- Explainable decisions с reasoning traces
- **10 unit tests, все проходят** ✓

Task classes:
```python
SMALL_CHANGE       # Typo, cosmetic, small fix
CODE_REVIEW        # Review existing code
DEBUGGING          # Bug investigation
LARGE_IMPLEMENTATION  # Feature, refactor
ARCHITECTURE       # High-level design
HARDWARE_IN_LOOP   # Hardware testing
DOCUMENTATION      # Writing docs
UNKNOWN            # Fallback
```

**ModelRanker** (`src/router/model_ranker.py`)
- Quality-tier mapping:
  - Flagship: opus-5-5, gpt-4
  - Balanced: sonnet-5-5, gpt-4o-mini
  - Fast: haiku-5-5, gpt-4o-mini
- Ранжирование по: task_class → cost → latency
- User preferences: max_cost_per_request, max_latency
- Filtering unavailable models
- Explainable recommendations
- **8 unit tests, все проходят** ✓

### 2. Policy Engine

**PolicyRules** (`src/policy/rules.py`)
- Whitelist конфигурация:
  - `allowed_providers` (set или None = все)
  - `allowed_accounts` (set или None = все)
  - `allowed_models` (set или None = все)
- Budget конфигурация:
  - `max_cost_per_request` (float или None)
  - `max_cost_per_session` (float или None)
  - `current_session_cost` (float, default: 0.0)
- Backend control:
  - `allow_backend_switch` (bool, **default: False**)
- Tool permissions:
  - `read_only_by_default` (bool, default: True)
  - `require_confirmation` (set of tools)
  - `forbidden_tools` (set of tools)

**PolicyValidator** (`src/policy/validator.py`)
- Enforcement правил с violations
- Violation severity: `error` (блокирует), `warning` (логирует)
- Validation checks:
  - Provider whitelist
  - Account whitelist
  - Model whitelist
  - Cost limits (per-request, per-session)
  - Backend switch detection
  - Tool permissions
- **16 unit tests, все проходят** ✓

### 3. Integration Layer

**RoutingService** (`src/orchestrator/app/services/routing_service.py`)
- Orchestration: classify → rank → enforce
- Flow:
  1. TaskClassifier определяет task_class
  2. ModelRanker рекомендует модель
  3. PolicyValidator проверяет compliance
- Policy сильнее Router (enforcement после recommendation)
- Graceful fallbacks:
  - Нет доступных моделей → DENY с объяснением
  - Policy denial → DENY с violations
  - Fallback на cheaper model при budget constraint
- **9 integration tests, все проходят** ✓

## Структура

```
src/
├── router/
│   ├── __init__.py
│   ├── task_classifier.py   # Rule-based task classification
│   └── model_ranker.py      # Quality-aware model ranking
├── policy/
│   ├── __init__.py
│   ├── rules.py             # Policy configuration
│   └── validator.py         # Policy enforcement
└── orchestrator/app/services/
    └── routing_service.py   # Integration layer

tests/
├── unit/
│   ├── router/
│   │   ├── __init__.py
│   │   ���── test_task_classifier.py  # 10 tests
│   │   └── test_model_ranker.py     # 8 tests
│   └── policy/
│       ├── __init__.py
│       └── test_validator.py        # 16 tests
└── integration/
    └── test_routing_flow.py         # 9 tests
```

## Результаты тестирования

**Unit tests:** 34 tests, all passing
```bash
tests/unit/router/test_task_classifier.py::TestTaskClassifier  # 10 tests ✓
tests/unit/router/test_model_ranker.py::TestModelRanker        # 8 tests ✓
tests/unit/policy/test_validator.py::TestPolicyValidator       # 16 tests ✓
```

**Integration tests:** 9 tests, all passing
```bash
tests/integration/test_routing_flow.py::TestRoutingFlow  # 9 tests ✓
```

## Критерии приёмки

✅ **Маршрутизация объяснима**
- Каждое решение содержит `reasoning` trace
- TaskClassifier объясняет выбор task_class
- ModelRanker объясняет рекомендацию модели
- PolicyValidator объясняет violations

✅ **Policy сильнее рекомендации**
- Router рекомендует, Policy enforces
- Violations блокируют запрос (severity: error)
- Budget constraints > quality recommendation

✅ **Нет скрытой смены provider/account/backend**
- Backend switch **запрещен по умолчанию** (`allow_backend_switch=False`)
- Policy validator обнаруживает попытки переключения
- Violation: "Backend switch not allowed"

✅ **Все тесты проходят**
- 34 unit tests ✓
- 9 integration tests ✓
- Coverage: classifier, ranker, validator, routing flow

## Примеры использования

### 1. Architecture task → flagship model
```python
decision = routing_service.make_routing_decision(
    user_prompt="Design the microservices architecture",
    available_models=[opus, sonnet, haiku]
)
# → decision.model_id == "claude-opus-5-5"
# → decision.reasoning contains "architecture" classification
```

### 2. Small change → fast model
```python
decision = routing_service.make_routing_decision(
    user_prompt="Fix typo in comment",
    diff_stats={"files_changed": 1, "lines_added": 1},
    available_models=[opus, sonnet, haiku]
)
# → decision.model_id == "claude-haiku-5-5"
# → decision.reasoning contains "small_change" classification
```

### 3. Policy denies expensive model
```python
policy = PolicyRules(max_cost_per_request=0.02)
decision = routing_service.make_routing_decision(
    user_prompt="Design architecture",
    available_models=[opus, sonnet, haiku],
    policy_rules=policy
)
# → decision.allowed == False or model_id != opus
# → decision.policy_violations contains cost violation
```

### 4. Backend switch denied
```python
policy = PolicyRules(allow_backend_switch=False)
decision = routing_service.make_routing_decision(
    user_prompt="Design architecture",
    available_models=[subscription_opus],  # different backend
    policy_rules=policy,
    current_backend_id="api"
)
# → decision.allowed == False
# → violation: "Backend switch not allowed"
```

## Ключевые решения

**1. Rule-based classifier вместо ML**
- Прозрачность: объяснимые правила
- Воспроизводимость: детерминированные решения
- Простота: нет необходимости в обучении модели

**2. Policy сильнее Router**
- Router рекомендует лучшую модель для задачи
- Policy enforces ограничения поверх рекомендации
- Separation of concerns: quality vs compliance

**3. Backend switch denied по умолча��ию**
- Критическое требование спецификации
- Явный контроль над backend selection
- Нет скрытых fallback между api/subscription/bedrock

**4. Explainable decisions**
- Каждое решение содержит reasoning trace
- Violations перечисляют конкретные нарушения
- Помогает пользователю понять, почему запрос отклонен

## Следующие шаги

Phase 8: **Session State Machine**
- State machine для жизненного цикла сессии
- Интеграция Router + Policy с session states
- Automatic model switching в пределах whitelist

## Ссылки

- **Спецификация:** `docs/src/07_Model_Router_и_Policy_Engine.md`
- **Коммит:** e6ebca2
- **Backlog:** `docs/BACKLOG.md`
