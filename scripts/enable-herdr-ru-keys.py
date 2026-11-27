#!/usr/bin/env python3
"""Add Russian-layout aliases to Herdr keybindings.

Herdr's prefix (ctrl+b by default) is layout-independent, but the key after
the prefix is not: on the Russian layout the physical H key produces "р".
Herdr accepts arrays of bindings and Unicode keys, so each default Latin
binding can get a Cyrillic alias.

The script is idempotent and keeps its block between marker comments.
"""

from __future__ import annotations

import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

CONFIG = Path.home() / ".config" / "herdr" / "config.toml"
BEGIN = "# >>> herdr-ru-keys (managed by scripts/enable-herdr-ru-keys.py)"
END = "# <<< herdr-ru-keys"

KEYS_BLOCK = """\
# >>> herdr-ru-keys (managed by scripts/enable-herdr-ru-keys.py)
[keys]
help = ["prefix+?"]
settings = ["prefix+s", "prefix+ы"]
detach = ["prefix+q", "prefix+й"]
reload_config = ["prefix+shift+r", "prefix+shift+к"]
open_notification_target = ["prefix+o", "prefix+щ"]
workspace_picker = ["prefix+w", "prefix+ц"]
goto = ["prefix+g", "prefix+п"]
new_workspace = ["prefix+shift+n", "prefix+shift+т"]
new_worktree = ["prefix+shift+g", "prefix+shift+п"]
rename_workspace = ["prefix+shift+w", "prefix+shift+ц"]
close_workspace = ["prefix+shift+d", "prefix+shift+в"]
new_tab = ["prefix+c", "prefix+с"]
rename_tab = ["prefix+shift+t", "prefix+shift+е"]
previous_tab = ["prefix+p", "prefix+з"]
next_tab = ["prefix+n", "prefix+т"]
close_tab = ["prefix+shift+x", "prefix+shift+ч"]
rename_pane = ["prefix+shift+p", "prefix+shift+з"]
edit_scrollback = ["prefix+e", "prefix+у"]
copy_mode = ["prefix+[", "prefix+х"]
# prefix+h/р belongs to the herdr.session.menu plugin action.
focus_pane_left = ["prefix+left"]
focus_pane_down = ["prefix+j", "prefix+о"]
focus_pane_up = ["prefix+k", "prefix+л"]
focus_pane_right = ["prefix+l", "prefix+д"]
swap_pane_left = ["prefix+shift+h", "prefix+shift+р"]
swap_pane_down = ["prefix+shift+j", "prefix+shift+о"]
swap_pane_up = ["prefix+shift+k", "prefix+shift+л"]
swap_pane_right = ["prefix+shift+l", "prefix+shift+д"]
split_vertical = ["prefix+v", "prefix+м"]
close_pane = ["prefix+x", "prefix+ч"]
zoom = ["prefix+z", "prefix+я"]
resize_mode = ["prefix+r", "prefix+к"]
toggle_sidebar = ["prefix+b", "prefix+и"]
navigate_pane_left = ["h", "р"]
navigate_pane_down = ["j", "о"]
navigate_pane_up = ["k", "л"]
navigate_pane_right = ["l", "д"]
# <<< herdr-ru-keys
"""

CUSTOM_COMMAND = """\
[[keys.command]]
key = ["prefix+h", "prefix+р"]
type = "plugin_action"
command = "herdr.session.menu"
description = "Herdr session menu"
"""


def alias_menu_command(text: str) -> tuple[str, str]:
    """Add the Cyrillic alias only to the herdr.session.menu command block."""
    marker = 'command = "herdr.session.menu"'
    index = text.find(marker)
    if index == -1:
        return text, "missing"
    start = text.rfind("[[keys.command]]", 0, index)
    if start == -1:
        return text, "block_missing"
    end = text.find("[[keys.command]]", index)
    block = text[start : end if end != -1 else len(text)]
    if 'key = ["prefix+h", "prefix+р"]' in block:
        return text, "already"
    if 'key = "prefix+h"' not in block:
        return text, "unexpected"
    block = block.replace('key = "prefix+h"', 'key = ["prefix+h", "prefix+р"]', 1)
    return text[:start] + block + (text[end:] if end != -1 else ""), "aliased"


def main() -> int:
    if not CONFIG.is_file():
        print(f"config not found: {CONFIG}", file=sys.stderr)
        return 1

    text = CONFIG.read_text(encoding="utf-8")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = CONFIG.with_name(f"{CONFIG.name}.bak-ru-keys-{stamp}")
    shutil.copy2(CONFIG, backup)

    if BEGIN in text and END in text:
        print("Russian key aliases already present")
    else:
        if re.search(r"^\[keys\]\s*$", text, re.MULTILINE):
            print(
                "config already has a [keys] table; merge aliases manually",
                file=sys.stderr,
            )
            return 1
        marker = "[[keys.command]]"
        index = text.find(marker)
        if index == -1:
            text = text.rstrip() + "\n\n" + KEYS_BLOCK
        else:
            text = text[:index] + KEYS_BLOCK + "\n" + text[index:]
        print("added Russian key aliases")

    text, result = alias_menu_command(text)
    if result == "aliased":
        print("added Russian alias to herdr.session.menu")
    elif result == "missing":
        if not text.endswith("\n"):
            text += "\n"
        text += "\n" + CUSTOM_COMMAND
        print("added herdr.session.menu binding")
    elif result == "already":
        print("herdr.session.menu already has the Russian alias")
    elif result == "unexpected":
        print(
            "herdr.session.menu exists with an unexpected key; edit it manually",
            file=sys.stderr,
        )

    CONFIG.write_text(text, encoding="utf-8")
    print(f"backup: {backup}")
    print("run: herdr server reload-config && herdr config check")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
