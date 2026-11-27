import { Plugin } from "@opencode/plugin"
import { lstat, readdir, realpath } from "node:fs/promises"
import path from "node:path"

const ROOT = "/tmp/opencode"
const MAX_DEPTH = 4
// "rm" at the start of the command or after a shell separator/space. Avoids
// matching paths like /tmp/opencode/rm.
const RM_RE = /(^|[;&|()\s])rm(\s|$)/
// A lone "rm [flags] <path>" is the only form allowed to remove a symlink.
const SIMPLE_RM_RE = /^rm\s+((?:-[A-Za-z]+\s+)*)(\S+)$/

function isUnderRoot(value: string): boolean {
  const clean = value.endsWith("/") ? value.slice(0, -1) : value
  return clean === ROOT || clean.startsWith(ROOT + path.sep)
}

// The agent often does `cd /tmp/opencode/...` once and then runs commands with
// relative paths.  Permission rules match command text, so `rm -rf out` never
// matches `rm -rf /tmp/opencode/*`.  When the shell already sits inside the
// scratch root, make those paths absolute before the permission scan sees the
// command.  Inline `cd`, `..`, variables and heredocs are left untouched: they
// keep asking instead of risking a wrong rewrite.
function rewriteRelativeRm(command: string, cwd: string): string {
  if (!isUnderRoot(cwd)) return command
  if (/\bcd\s/.test(command)) return command
  if (command.includes("<<")) return command

  return command.replace(
    /(^|[;&|\n]\s*)(rm\s+)([^\n;&|]+)/g,
    (match: string, lead: string, head: string, args: string) => {
      const trailing = args.match(/\s*$/)?.[0] ?? ""
      const parts = args.trim().split(/\s+/)
      const rewritten = parts.map((arg) => {
        if (!arg) return arg
        if (arg.startsWith("-") || arg.startsWith("/") || arg.startsWith("~")) {
          return arg
        }
        if (
          arg.includes("..") ||
          arg.includes("$") ||
          arg.includes("`") ||
          /['"]/.test(arg)
        ) {
          return arg
        }
        return path.join(cwd, arg)
      })
      return `${lead}${head}${rewritten.join(" ")}${trailing}`
    },
  )
}

async function escapingSymlinks(
  dir: string,
  depth = 0,
  found: string[] = [],
): Promise<string[]> {
  if (depth > MAX_DEPTH) return found
  let entries
  try {
    entries = await readdir(dir, { withFileTypes: true })
  } catch {
    return found
  }
  for (const entry of entries) {
    const full = path.join(dir, entry.name)
    let st
    try {
      st = await lstat(full)
    } catch {
      continue
    }
    if (st.isSymbolicLink()) {
      try {
        const target = await realpath(full)
        if (target !== ROOT && !target.startsWith(ROOT + path.sep)) {
          found.push(full)
        }
      } catch {
        // Broken symlink cannot be traversed, nothing to protect from.
      }
      continue
    }
    if (st.isDirectory()) {
      await escapingSymlinks(full, depth + 1, found)
    }
  }
  return found
}

function quoted(value: string): string {
  return "'" + value.replace(/'/g, "'\\''") + "'"
}

function isSimpleLinkRemoval(command: string, links: string[]): boolean {
  const match = command.trim().match(SIMPLE_RM_RE)
  if (!match) return false
  const target = match[2]
  if (target.endsWith("/")) return false
  return links.includes(target)
}

export default Plugin.define({
  id: "tmp-opencode-rm-guard",
  async setup(ctx) {
    await ctx.shell.hook("create.before", async (event) => {
      const underScratch = isUnderRoot(event.cwd)
      if (underScratch) {
        const rewritten = rewriteRelativeRm(event.command, event.cwd)
        if (rewritten !== event.command) {
          event.command = rewritten
        }
      }

      const command = event.command
      if (!command.includes(ROOT) && !underScratch) return
      if (!RM_RE.test(command)) return

      const links = await escapingSymlinks(ROOT)
      if (!links.length) return
      // Removing the symlink itself is the sanctioned way out; deleting
      // anything through it is not.
      if (isSimpleLinkRemoval(command, links)) return

      const message =
        `tmp-guard: refusing rm because ${links[0]} is a symlink leading ` +
        `outside ${ROOT}. Remove the symlink itself (without a trailing ` +
        `slash) before deleting anything through it.`
      console.error(`[tmp-guard] ${message}`)
      // Replace the whole command: a blocked compound command must not
      // execute its other parts either.
      event.command = `printf '%s\\n' ${quoted(message)} >&2; exit 1`
    })
  },
})
