# Security

## Reporting

Please do not open a public issue for a vulnerability. Contact the maintainers
privately (for example, through the GitHub security advisory feature of this
repository) and allow reasonable time for a fix.

## Scope

The system controls real machines: the gateway can send shell input to agents,
the machine helper can create directories and write files, and the orchestrator
stores session metadata. Treat every component as privileged.

Defaults expected from deployments:

- the orchestrator and the machine helper listen on the Tailscale interface,
  never on the public internet;
- tokens for the machine helper are generated per install and never committed;
- the Telegram bot token lives in a file readable only by the service user;
- gateway and orchestrator logs redact tokens, API keys and credentials;
- file exchange is limited to allowlisted extensions and to the session working
  directory (symlink-safe);
- dangerous shell commands (`rm`, `mv`, `sudo`, disk tools) ask for a decision.

## No warranty

This is best-effort open-source software provided under the MIT license, without
any warranty. You are responsible for the machines and accounts you connect.
