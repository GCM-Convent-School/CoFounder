# CoFounder

Runs in the background on this Mac, reviews your software projects and brings at most 3 improvements per project each week. Antigravity (`agy`) thinks; the Partner and the Chief of staff, who talk with you, can run on Claude instead (Team page). When a limit runs out, a task waits; switch it to another model with one press, or let it continue when the limit is full again. Antigravity or Claude Code, whichever you choose, writes only what you accept. Nothing is ever pushed, merged or deployed.

## Every day

Open **CoFounder** from Spotlight or your Applications folder. It also opens by itself, at most once a day, when you come back to the Mac and something new is waiting (you can turn that off in Settings).

1. **Home** is the harbour. Every project is a boat and CoFounder is the lighthouse. Full sail: reviewed. A number on the mast: decisions waiting. The lamp shines while an agent works, and the sky follows the time of day. Below it: who is working on what, step by step as it happens, then every piece of work from decision to measured result.
   **My list**: everything that waits for you, in the order to do it, plus your own to-dos. The chat can add to it, and can add or change tasks; nothing happens until you press its button.
2. **Decide**: one decision at a time: yes, tomorrow, or no with a one-tap reason. Add a remark to any of them; it goes to the builder. There is an undo.
3. **The conversation** is always beside the page (below it on a narrow screen). On an idea it talks about that idea and checks the code; elsewhere your chief of staff answers about everything. Answers and the files being read appear as they happen, and you can stop it. When you agree on something you get one button that records or starts it. Nothing happens until you press it. Enter sends, Shift+Enter starts a new line, `/` jumps to the box.
4. **Team**: every agent, its instructions, and your remarks for one of them or for all.

| Command | What it does |
|---|---|
| `cofounder` | open the dashboard, same as the icon |
| `cofounder status` | what it is doing, or why it is waiting |
| `cofounder pause` / `resume` | stop and start all work |
| `cofounder review NAME` | review one project now, without waiting for idle time |
| `cofounder build N` | build accepted idea N now |
| `cofounder explain` | put open ideas and finished builds that lack it into plain words; `cofounder explain again` redoes all of them |
| `cofounder report` | write this week's report now, without posting it |
| `cofounder updesk-login` | sign in to UpDesk for the weekly report |

## When it works

Only when the Mac has been idle for 10 minutes and is plugged in. Pending work comes first: it builds what you accepted, and looks for new ideas only when nothing is left to build, check or decide (Settings can turn this off). It builds up to 3 a day; Settings has that limit, who builds, and how much quota each engine has left. Each idea can also have its own builder. Complete now, on every task, starts it at once or right after the work under way, whatever the day's limit. Then one project a day, each project once a week at most. If you come back, it finishes the current step, stops, and carries on later.

## Install

```sh
./install.sh            # install or update
./install.sh --remove   # stop it; keeps its memory in ~/.cofounder
```

It needs `gh`, `agy` and `claude` to be signed in.

## Where things are

- `~/.cofounder/projects/<name>/`: one folder per project, with its own clone, knowledge, rules, lessons and history
- `~/.cofounder/state.db`: ideas, decisions, measurements and jobs
- `~/.cofounder/logs/`: what the background jobs printed

## Safety

- It works in its own clones, whose push address is disabled.
- Models see a copy of the code without secrets, databases and data files. Phone numbers and email addresses are replaced by stand-ins. This filter works by patterns, so an unusual secret written into code could still get through.
- A private project is not sent to any model until you allow it on its page.
- Project code runs in the macOS sandbox: no internet and no access to your home folder. It can still reach programs listening on this Mac, because macOS cannot block single ports. That is why the dashboard needs a signed-in browser.
- Changes to secrets, dependencies, deploy files or existing tests, and changes over 600 lines, are refused.

## Tests

```sh
tests/run.sh
```

No network and no AI. They include real attempts to break out of the sandbox.
