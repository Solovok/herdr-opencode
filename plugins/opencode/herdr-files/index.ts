import { Plugin } from "@opencode/plugin"
import { readFile, realpath, stat } from "node:fs/promises"
import path from "node:path"

const ORCHESTRATOR =
  process.env.HERDR_ORCHESTRATOR_URL ?? "http://127.0.0.1:8000"
const MAX_BYTES = 50 * 1024 * 1024

type SendDocumentInput = { path: string; caption?: string }

type Outcome = { ok: boolean; text: string }

async function readJson(response: Response): Promise<Record<string, unknown>> {
  return (await response.json().catch(() => ({}))) as Record<string, unknown>
}

function errorText(body: Record<string, unknown>, status: number): string {
  return typeof body.detail === "string" ? body.detail : `HTTP ${status}`
}

async function sendDocument(
  sessionID: string,
  input: SendDocumentInput,
): Promise<Outcome> {
  const base = `${ORCHESTRATOR}/api/v1/runtime/${encodeURIComponent(sessionID)}`

  let info: Record<string, unknown>
  try {
    const response = await fetch(`${base}/info`, {
      signal: AbortSignal.timeout(15_000),
    })
    info = await readJson(response)
    if (!response.ok) {
      return {
        ok: false,
        text: `Оркестратор отклонил запрос: ${errorText(info, response.status)}`,
      }
    }
  } catch (error) {
    return { ok: false, text: `Оркестратор недоступен: ${String(error)}` }
  }

  const workingDir = typeof info.working_dir === "string" ? info.working_dir : ""
  if (!workingDir) {
    return { ok: false, text: "У сессии нет рабочей папки." }
  }

  let target = input.path
  if (!path.isAbsolute(target)) {
    target = path.join(workingDir, target)
  }

  let resolved: string
  let resolvedWork: string
  try {
    resolved = await realpath(target)
    resolvedWork = await realpath(workingDir)
  } catch {
    return { ok: false, text: `Файл не найден: ${input.path}` }
  }

  if (
    resolved !== resolvedWork &&
    !resolved.startsWith(resolvedWork + path.sep)
  ) {
    return {
      ok: false,
      text: "Файл вне рабочей папки сессии — отправка запрещена.",
    }
  }

  let size = 0
  try {
    const infoStat = await stat(resolved)
    if (!infoStat.isFile()) {
      return { ok: false, text: "Нужен обычный файл, не каталог." }
    }
    size = infoStat.size
  } catch {
    return { ok: false, text: `Файл недоступен: ${input.path}` }
  }
  if (size > MAX_BYTES) {
    return { ok: false, text: "Файл больше 50 МБ." }
  }

  const name = path.basename(resolved)
  const caption = input.caption ?? ""
  const url =
    `${base}/files/upload?name=${encodeURIComponent(name)}` +
    `&caption=${encodeURIComponent(caption)}`

  let response: Response
  try {
    const data = await readFile(resolved)
    response = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/octet-stream" },
      body: new Uint8Array(data),
      signal: AbortSignal.timeout(180_000),
    })
  } catch (error) {
    return { ok: false, text: `Не удалось отправить файл: ${String(error)}` }
  }

  const body = await readJson(response)
  if (!response.ok) {
    return {
      ok: false,
      text: `Не удалось отправить файл: ${errorText(body, response.status)}`,
    }
  }
  const sizeKb = Math.max(1, Math.round(Number(body.size ?? size) / 1024))
  return {
    ok: true,
    text: `Файл отправлен в Telegram: ${String(body.name ?? name)} (${sizeKb} КБ)`,
  }
}

export default Plugin.define({
  id: "herdr-files",
  async setup(ctx) {
    await ctx.tool.transform((editor) => {
      editor.add({
        name: "send_document",
        description:
          "Отправить файл владельцу в Telegram-тему этой сессии. " +
          "Путь указывай относительно рабочей папки сессии (или абсолютный " +
          "внутри неё); наружу и по симлинкам за пределы папки нельзя. " +
          "Разрешены документы, изображения и архивы (pdf, odt, ods, docx, " +
          "xlsx, pptx, txt, md, csv, json, log, zip, png, jpg, step и т.п.), " +
          "до 50 МБ. Используй, когда владелец просит прислать результат, " +
          "отчёт, схему или картинку. В caption — короткое описание.",
        input: {
          type: "object",
          properties: {
            path: {
              type: "string",
              description:
                "Путь к файлу внутри рабочей папки сессии, например output/report.pdf",
            },
            caption: {
              type: "string",
              description: "Короткая подпись к файлу в Telegram",
            },
          },
          required: ["path"],
          additionalProperties: false,
        },
        execute: async (raw, context) => {
          const result = await sendDocument(
            context.sessionID,
            raw as SendDocumentInput,
          )
          return { content: result.text }
        },
      })
    })
  },
})
