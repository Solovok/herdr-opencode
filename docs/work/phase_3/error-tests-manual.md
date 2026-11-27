# Проверка обработки ошибок OpenCode

## Тест 1: Неверный API ключ

```bash
export PATH=/home/user/.opencode/bin:$PATH
cd ~/Projects/opencode-test

# Запустить с неверным токеном
ANTHROPIC_AUTH_TOKEN="invalid_token_12345" \
ANTHROPIC_BASE_URL="https://api.tkbk.online/claude" \
ANTHROPIC_MODEL="claude-sonnet-5-5" \
opencode --standalone --prompt "test error"
```

**Ожидается:** Ошибка authentication, НЕ автоматический fallback

---

## Тест 2: Недоступный сервер

```bash
export PATH=/home/user/.opencode/bin:$PATH
cd ~/Projects/opencode-test

# Запустить с несуществующим URL
ANTHROPIC_AUTH_TOKEN="test_token" \
ANTHROPIC_BASE_URL="https://non-existent-api.example.com" \
ANTHROPIC_MODEL="claude-sonnet-5-5" \
opencode --standalone --prompt "test network"
```

**Ожидается:** Network error, таймаут, НЕ автоматическое переключение

---

## Тест 3: Неверная модель

```bash
export PATH=/home/user/.opencode/bin:$PATH
cd ~/Projects/opencode-test

source ~/.claude-test-api
ANTHROPIC_MODEL="nonexistent-model-xyz" \
opencode --standalone --prompt "test model"
```

**Ожидается:** Model not found error, НЕ автоматический fallback на другую модель

---

## Что проверить:

1. **Текст ошибки:** понятный, информативный?
2. **Поведение:** зависает или сразу ошибка?
3. **Автоматический fallback:** есть или НЕТ? (должно быть НЕТ)
4. **Выход:** clean exit или crash?

Запустите каждый тест и запишите:
- Какая ошибка показалась
- Через сколько секунд
- Было ли автоматическое переключение backend/модели
