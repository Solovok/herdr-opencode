/**
 * Herdr session control for the OpenCode TUI.
 *
 * The command runs as code through the TUI keymap layer; it never submits a
 * prompt to the model.
 */

import { Plugin } from "@opencode/plugin/tui"
import { createRuntime, runHerdrCommand } from "./commands.js"

export default Plugin.define({
  id: "herdr.sessions",
  setup(context) {
    const runtime = createRuntime(context)

    context.keymap.layer(() => ({
      mode: "global",
      commands: [
        {
          id: "herdr.open",
          title: "Herdr: сессии",
          description:
            "Статус, перенос, история и отложенное восстановление сессии",
          group: "Herdr",
          palette: true,
          slash: { name: "herdr", arguments: true },
          run: (input) => runHerdrCommand(runtime, input),
        },
      ],
    }))
  },
})
