# Contributing

Thanks for looking at `herdr-opencode`.

## Ground rules

- One change per pull request; describe the problem and the behaviour.
- Keep the gateway and orchestrator test suites green.
- Never commit secrets, tokens, chat IDs or personal paths.
- New configuration goes to the example config, not to hardcoded defaults.

## Development

See the [README](README.md#development). Python 3.11+ is required.

```bash
cd src/gateway && ./venv/bin/python -m pytest -q
cd src/orchestrator && ./venv/bin/python -m pytest -q
```

The orchestrator suite expects PostgreSQL. Set `DATABASE_URL` as in
`src/orchestrator/.env.example`.

## Support policy

This project is maintained on a best-effort basis. There is no SLA. If a change
matters to you, fork the repository and develop it; pull requests are welcome
but may wait.

## Reporting security issues

Do not open a public issue for a vulnerability. See [SECURITY.md](SECURITY.md).
