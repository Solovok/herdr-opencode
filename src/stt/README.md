# Local faster-whisper STT

Небольшой локальный сервис для распознавания голосовых Telegram без
example.com. Запускается на gateway-host и слушает `127.0.0.1:9005`.

## API

- `GET /health`
- `POST /transcribe?language=ru&transcriber=faster_whisper`
  - multipart-поле `audio`;
  - ответ: `{"success": true, "text": "...", "language": "ru", "duration": 12.3, "transcriber": "faster_whisper"}`.

## Длинные аудио и термины

- Вызовы `WhisperModel.transcribe` сериализованы: параллельные голосовые не
  могут одновременно использовать одну модель и портить текст.
- Gateway сам увеличивает HTTP-таймаут под длительность голосового; для
  локального CPU это важно, потому что `small` идёт примерно в реальном
  времени или медленнее.
- В логах на каждый запрос есть `audio`, `elapsed`, `segments`, `chars`.
- Доменные термины можно подсказать модели через `HERDR_STT_HOTWORDS` или
  файл `~/.config/herdr-stt/hotwords.txt` (по одному слову/фразе на строку).
  Пример: `VakuJet`, `печатные платы`, `кресла-кровати`, `прошивка`.
  После изменения файла перезапустите `herdr-stt`.

## Установка на gateway-host

```bash
cd /path/to/herdr-opencode/src/stt
python3.12 -m venv venv
./venv/bin/pip install -r requirements.txt
```

Модель `small` скачивается при первом старте и кэшируется в
`~/.cache/huggingface`. Можно заранее положить модель в локальный каталог
(`model.bin`, `config.json`, `tokenizer.json`, `vocabulary.txt`) и указать
`HERDR_STT_MODEL=/path/to/model`.

`av<16` обязателен: `av>=16` удалил `metadata_errors`, который использует
`faster-whisper 1.2.x`.

## systemd user unit

```ini
[Unit]
Description=Herdr local faster-whisper STT
After=network-online.target

[Service]
Type=simple
WorkingDirectory=/path/to/herdr-opencode/src/stt
Environment=HERDR_STT_MODEL=small
Environment=HERDR_STT_DEVICE=cpu
Environment=HERDR_STT_COMPUTE_TYPE=int8
Environment=HERDR_STT_HOST=127.0.0.1
Environment=HERDR_STT_PORT=9005
ExecStart=/path/to/herdr-opencode/src/stt/venv/bin/python -m server
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
```

## Переключение в gateway

```yaml
stt:
  enabled: true
  backend: "local"   # или "remote"
  gateway-host_url: "http://127.0.0.1:9005"
  remote_url: "http://192.0.2.20:9000"
```
