# Настройка Syncthing для SharedArtifacts

## Ручная настройка через Web UI

1. **Открыть Syncthing на laptop:**
   ```
   http://127.0.0.1:8384
   ```

2. **Добавить новую папку:**
   - Actions ��� Add Folder
   - Folder Label: `SharedArtifacts`
   - Folder ID: `shared-artifacts`
   - Folder Path: `/home/user/Projects/SharedArtifacts`
   
3. **Настроить синхронизацию:**
   - Вкладка Sharing
   - Выбрать устройства: vortexcosta, gateway-host
   - Save

4. **Повторить на vortexcosta и gateway-host:**
   - Принять приглашение к синхронизации
   - Указать путь: `~/Projects/SharedArtifacts`

## Проверка

На каждой машине:
```bash
ls ~/Projects/SharedArtifacts
```

Должна появиться папка `.stfolder` (служебная Syncthing).

## Альтернатива: CLI конфигурация

Если нужно автоматизировать, можно через REST API:
```bash
# Получить текущий config
curl -H "X-API-Key: YOUR_API_KEY" http://127.0.0.1:8384/rest/system/config

# Добавить папку в config
# Перезапустить Syncthing
```

Но для первого раза проще через Web UI.
