// redpen's plugin for OpenCode 2: records a session's edits as redpen's hooks do in Claude Code and Codex,
// and sends the review page's comments to the session, as redpen's mod does in Claude Code. The record and
// the review are redpen's own scripts': the plugin hands recorder.py each tool call in the words of a Claude
// Code hook, and runs review.py for the rest. README.md, "code/ in OpenCode", says how to install it.
//
// No type of OpenCode's is imported, so that the plugin needs no package installed beside it.
import { spawn } from "node:child_process"
import { existsSync, readFileSync, writeFileSync } from "node:fs"
import { homedir } from "node:os"
import { resolve } from "node:path"

const code = `${homedir()}/.claude/skills/redpen/code`
const store = `${homedir()}/.redpen/code`
// The mod's beat: review.py takes a watcher older than 5 s for one that stopped.
const beatMs = 1500

// OpenCode's tools that change files, by the names recorder.py knows them under.
const recordedNames: Record<string, string> = { edit: "Edit", write: "Write", patch: "apply_patch", shell: "Bash" }

// Other agents' session ids, which an OpenCode started from one of their shells has in its environment, and
// its service keeps for every session after: review.py would take them for this session's.
const foreignIds = ["CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID"]

type Ran = { exitCode: number; stdout: string; stderr: string }
type Session = { isBusy: boolean; isSending: boolean; seen: Map<string, string> }

export default {
  id: "redpen",
  async setup(ctx: any) {
    // The sessions something ran in since the plugin started, a subagent's left out: its edits and its
    // comments are those of the session that started it.
    const sessions = new Map<string, Session>()
    const parents = new Map<string, string | undefined>()

    const sessionOf = (id: string) => {
      if (!sessions.has(id)) sessions.set(id, { isBusy: false, isSending: false, seen: new Map() })
      return sessions.get(id)!
    }

    const rootOf = async (id: string): Promise<string> => {
      if (!parents.has(id)) parents.set(id, (await ctx.session.get({ sessionID: id })).parentID)
      const parent = parents.get(id)
      return parent ? rootOf(parent) : id
    }

    // A failure of redpen's never stops a tool or a turn: it is a line in OpenCode's log.
    const guarded = <Event>(what: string, act: (event: Event) => Promise<void>) => (event: Event) =>
      act(event).catch(error => console.error(`redpen: ${what} failed: ${error}`))

    const record = async (phase: "pre" | "post", event: any) => {
      const tool = recordedNames[event.tool]
      if (!tool) return
      const root = await rootOf(event.sessionID)
      const input = event.input ?? {}
      const told = {
        host: "OpenCode",
        session_id: root,
        // Generated after the first prompt, so asked for again at each edit.
        session_title: phase === "post" ? (await ctx.session.get({ sessionID: root })).title : undefined,
        ...(root === event.sessionID ? {} : { agent_id: event.sessionID, agent_type: event.agent }),
        tool_name: tool,
        // Two sessions' calls may have one id: some models number them from the turn's first.
        tool_use_id: `${event.messageID}-${event.id}`,
        cwd: resolve(ctx.location.directory, input.workdir ?? "."),
        tool_input: { file_path: input.path, command: tool === "apply_patch" ? input.patchText : input.command },
      }
      const ran = await run("recorder.py", [phase], JSON.stringify(told))
      if (ran.stderr.trim()) console.error(ran.stderr.trim())
    }

    await ctx.tool.hook("execute.before", guarded("recording an edit", (event: any) => record("pre", event)))
    // A shell command that failed may have changed files before it did; an edit that failed changed none.
    await ctx.tool.hook("execute.after", guarded("recording an edit", async (event: any) => {
      if (event.status === "completed" || event.tool === "shell") await record("post", event)
    }))

    await ctx.shell.hook("create.before", (event: any) => {
      for (const name of foreignIds) event.env[name] = undefined
    })

    // The comments nobody took go to the model with what starts a turn: the user's message, or the plugin's
    // own that there are some (sendComments()).
    await ctx.session.hook("experimental.step", guarded("handing over the comments", async (event: any) => {
      if (!event.first || await rootOf(event.sessionID) !== event.sessionID) return
      sessionOf(event.sessionID)
      const ran = await run("review.py", ["--prompt-hook"], JSON.stringify({ host: "OpenCode", session_id: event.sessionID }))
      if (ran.stderr.trim()) console.error(ran.stderr.trim())
      const text = ran.stdout.trim() && JSON.parse(ran.stdout).hookSpecificOutput?.additionalContext
      if (text) event.messages.push({ text, description: "From redpen's review page" })
    }))

    const followed = new AbortController()
    const follow = async () => {
      const ends = ["session.execution.succeeded", "session.execution.failed", "session.execution.interrupted"]
      for await (const event of ctx.event.subscribe({ types: ["session.execution.started", ...ends], signal: followed.signal })) {
        const id = event.data?.sessionID
        if (!id || await rootOf(id).catch(() => undefined) !== id) continue
        sessionOf(id).isBusy = !ends.includes(event.type)
      }
    }
    void follow().catch(error => followed.signal.aborted || console.error(`redpen: following the sessions failed: ${error}`))

    // Says that comments wait, while the session is idle: the step this starts hands them over.
    const sendComments = async (id: string, session: Session) => {
      const count = Number((await run("review.py", ["--count-comments", "--session", id])).stdout.trim()) || 0
      // None, when a message typed meanwhile took them.
      if (!count || session.isBusy) return
      const text = `${count} new comment${count === 1 ? "" : "s"} on the review page.`
      await ctx.session.synthetic({ sessionID: id, text, description: text })
    }

    // Asks the model over the session's own conversation, with nothing added to it, and gives review.py the
    // JSON it answers with, whatever words or fence came around it. Returns why there is none, if so.
    const ask = async (id: string, prompt: string, args: string[]): Promise<string | undefined> => {
      try {
        const { text } = await ctx.session.generate({ sessionID: id, prompt })
        const ran = await run("review.py", args, text.slice(text.indexOf("{"), text.lastIndexOf("}") + 1))
        return ran.exitCode === 0 ? undefined : ran.stderr.trim() || `review.py ${args[0]} failed`
      } catch (error) {
        return String(error)
      }
    }

    const writeOverview = async (id: string) => {
      const question = (await run("review.py", ["--ask-overview", "--session", id])).stdout.trim()
      if (!question) return
      const why = await ask(id, question, ["--outline", id])
      if (!why) return
      const again = await ask(id, `${question}\n\nYour answer was refused: ${why}\nAnswer again, with the JSON alone.`, ["--outline", id])
      // The ask waits no more, so Describe can ask again.
      if (again) await run("review.py", ["--drop-ask", "--session", id])
    }

    const draftCommit = async (id: string, review: string) => {
      const question = (await run("review.py", ["--ask-commit", "--session", review])).stdout.trim()
      if (!question) return
      const why = await ask(id, question, ["--commit-message", "--session", review])
      if (why) await run("review.py", ["--commit-message-failed", why, "--session", review])
    }

    // What the page left in the session's record since the last beat: comments made, Describe, Commit's ask
    // for a message, and that of a git review the session made.
    const beat = async (id: string, session: Session) => {
      const folder = `${store}/${id}/review`
      if (!existsSync(folder)) return
      writeFileSync(`${folder}/mod-watcher`, session.isBusy || session.isSending ? "busy" : "idle")
      const changed = (name: string) => {
        const text = readText(`${folder}/${name}`)
        if (session.seen.get(name) === text) return undefined
        session.seen.set(name, text)
        return text || undefined
      }
      const comments = changed("comments.json")
      if (comments && JSON.parse(comments).some((comment: any) => comment.describe)) void guarded("the overview", writeOverview)(id)
      if (changed("commit-ask.json")) void guarded("the commit message", () => draftCommit(id, id))(undefined)
      const asks = changed("git-commit-asks.json")
      for (const [review, time] of Object.entries<string>(asks ? JSON.parse(asks) : {})) {
        if (session.seen.get(`ask ${review}`) === time) continue
        session.seen.set(`ask ${review}`, time)
        void guarded("the commit message", () => draftCommit(id, review))(undefined)
      }
      if (session.isBusy || session.isSending || !changed("unwatched-comment")) return
      session.isSending = true
      try {
        await sendComments(id, session)
      } finally {
        session.isSending = false
      }
    }

    const beating = setInterval(() => {
      for (const [id, session] of sessions) void guarded("reading the review page's asks", () => beat(id, session))(undefined)
    }, beatMs)

    return () => {
      clearInterval(beating)
      followed.abort()
    }
  },
}

function readText(place: string) {
  try {
    return readFileSync(place, "utf8")
  } catch {
    return ""
  }
}

// Runs one of redpen's scripts, with the text on its input.
function run(script: string, args: string[], input = ""): Promise<Ran> {
  return new Promise((done, fail) => {
    const child = spawn("python3", [`${code}/${script}`, ...args])
    const ran: Ran = { exitCode: -1, stdout: "", stderr: "" }
    child.stdout.setEncoding("utf8").on("data", text => (ran.stdout += text))
    child.stderr.setEncoding("utf8").on("data", text => (ran.stderr += text))
    child.on("error", fail)
    child.on("close", exitCode => done({ ...ran, exitCode: exitCode ?? -1 }))
    // A script that ended without reading its input is no failure of the plugin's.
    child.stdin.on("error", () => undefined)
    child.stdin.end(input)
  })
}
