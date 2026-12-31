# Build "CoFounder"

An app that runs in the background on my Mac, reviews all my software projects, and brings me at most 3 improvements per project each week. Antigravity (`agy`) does all the thinking. Claude Code writes only the changes I accept.

## Start from working code

A single-project version already works for UpNotes. Read all of it first and reuse it:

- Source, tests, README: `~/.upnotes-engine/source/` (copy it, never delete it)
- Its data: `~/.upnotes-engine` (state.db, brain.md, founder.md, briefs)

Keep its loop: measure with plain code > understand > scan > a second model challenges > I decide > build > measure after 14 days > learn from my decisions.

## What it does

1. **Find projects.** Use my GitHub accounts (modidiviyansh and GCM-Convent-School) through `gh`. Automatically add repos where I have commits in the last 60 days. Skip other people's repos and duplicate forks. Each project has an on/off switch. Expect about 9: UpNotes, UpVITE, upmark, gcm-notified, PsychE, TheUpVidOS, notion-task-tracker, office-pro-gcm, erp-nxt-functions.
2. **When it runs.** Only when the Mac has been idle for 10 minutes and is plugged in. Each project is reviewed once a week, at most 1 project a day, most active first; carry the rest over. If I come back mid-run, finish the current step, then stop and resume later.
3. **Think.** Antigravity scans the code, whatever can be measured, and web search. A different Antigravity model tries to kill each idea. Keep the best 3 at most; fewer is fine.
4. **Weekly report.** One UpDesk task a week, assigned to me, listing every reviewed project's improvements with links to the dashboard. Never one task per idea.
5. **Dashboard.** A local web app, on 127.0.0.1 only and protected against requests from other websites. Mobile-friendly, clean, no decoration. It shows:
   - ideas to decide, with evidence, and Accept / Reject buttons with a notes box (a reason is required to reject)
   - each project's health, history and on/off switch
   - builds ready to review, and results of shipped ideas
   - an Agents page: each agent's instructions, plus a remarks box whose text is added to that agent's prompt from its next run
   - Settings: idle minutes, projects per day, report day, ideas per project, quota limits, models
   - a log of jobs, failures and tokens used, for Antigravity and Claude separately
6. **Build.** When I accept a code idea, Claude Code (`claude -p`) builds it on a branch in the app's own clone. Run that project's own checks, then an Antigravity review. My notes on the idea go into the build prompt. Ideas that need people, not code, become a checklist.
7. **Learn.** My accept/reject notes and measured results rewrite the lessons per project. Lessons that hold across projects are shared.

## Rules

- Never push, merge or deploy any project. Never touch my own checkouts; use separate clones.
- Agents get no MCP servers. Antigravity gets no shell, and its thinking jobs cannot write files. Give Claude Code the narrowest tools that work. Never use `--dangerously-skip-permissions`.
- Run generated code in the macOS sandbox: no internet, no access to my home folder.
- Refuse changes to secrets, .env files, deploy config or dependencies, removed tests, or more than 600 changed lines.
- Never send secrets, databases, or student, staff or finance data to any model. Code only.
- Stop Antigravity below 40% of its weekly quota. Cap Claude builds at 1 a day.
- Ideas and findings stay on this Mac. Some of my repos are public.

## Already learned, do not rediscover

- macOS blocks background jobs from Desktop, Documents and Downloads. Keep app, data and clones outside them.
- `agy` needs stdin closed, or it hangs. Use `--sandbox --mode accept-edits`, `--output-format json`, `--json-schema`, and `--settings` with permissions.deny for `command(*)`, `mcp(*)` and, for thinkers, `write_file(*)`. Plan mode returns a plan file instead of an answer.
- With the shell denied, `agy` can search the web but not open pages.
- Models sometimes wrap markdown in code fences or JSON; unwrap it.
- Bad measurements create bad ideas. Separate network time from server time, say "unknown" when there is no history yet, and test the endpoints the site really uses.
- go.mod may need a newer Go than the one installed. Download toolchains and dependencies before entering the sandbox, without running install scripts.
- Idle time: `ioreg -c IOHIDSystem -r -d 1`, HIDIdleTime, in nanoseconds. Power: `pmset -g batt`.
- UpDesk's MCP server is https://updesk.theupliftco.com/mcp. It can create tasks but not edit or delete them, and no way to read notes back was found, so decisions live in the dashboard.

## Order of work

1. Check whether a background job can sign in to UpDesk by itself. If not, tell me the smallest fix (UpDesk may be my notion-task-tracker repo; confirm) and carry on with the rest.
2. Show me a short plan and the dashboard design, then build without stopping unless you are blocked.
3. Import the UpNotes data, including idea #1, which I approved but which was never built. The old daily job is already removed. Keep `~/.upnotes-engine` as a backup.
4. Test for real: one full review of UpNotes and one of upmark, one build in a throwaway copy, the idle trigger, and the dashboard at phone and desktop size.
5. Install the background job.

## Ask me first

- before creating a GitHub repo for this app
- before posting the first UpDesk task: it cannot be deleted, so show me the text and ask which UpDesk project it belongs in
- before sending any private repo's code to Antigravity for the first time: show me the list once

Finish by telling me what works, what you tested, what you could not test, and how to use it daily.
