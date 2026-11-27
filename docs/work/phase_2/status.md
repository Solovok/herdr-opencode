# Фаза 2: SharedArtifacts - Статус

**Дата:** 2026-10-18

## Выполнено

**1. Папки созданы на всех машинах:**
- worker: ~/Projects/SharedArtifacts
- vortexcosta: ~/Projects/SharedArtifacts
- gateway-host: ~/Projects/SharedArtifacts

**2. Скрипты созданы и протестированы:**
- `scripts/publish-artifacts.sh` - работает
- `scripts/verify-artifacts.sh` - работает

**Тест:**
```bash
./scripts/publish-artifacts.sh test-project /tmp/test-artifact
./scripts/verify-artifacts.sh test-project
```
Результат: OK, checksums match

**Структура артефактов:**
```
SharedArtifacts/
└── test-project/
    ├── latest/
    │   ├── test.txt
    │   ├── info.txt
    │   ├── build-info.txt
    │   └── manifest.sha256
    └── history/
        └── 20261018-153126-e883483e/
            └── (same files)
```

## Требуется от пользователя

**Настроить Syncthing через Web UI:**

1. Открыть http://127.0.0.1:8384 на laptop
2. Добавить папку:
   - Folder Label: SharedArtifacts
   - Folder ID: shared-artifacts
   - Folder Path: /home/user/Projects/SharedArtifacts
   - Sharing: выбрать vortexcosta и gateway-host

3. На vortexcosta и gateway-host:
   - Принять приглашение
   - Указать путь: ~/Projects/SharedArtifacts

4. Проверить синхронизацию:
   ```bash
   ssh user@vortexcosta 'ls ~/Projects/SharedArtifacts/test-project/latest/'
   ssh gateway-host@gateway-host 'ls ~/Projects/SharedArtifacts/test-project/latest/'
   ```

Должны появиться файлы из test-project.

## После настройки

Проверить на remote машинах:
```bash
ssh user@vortexcosta './herdr-opencode/scripts/verify-artifacts.sh test-project'
ssh gateway-host@gateway-host './herdr-opencode/scripts/verify-artifacts.sh test-project'
```

Если checksums OK - Фаза 2 завершена.
