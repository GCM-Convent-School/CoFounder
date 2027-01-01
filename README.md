# CoFounder

Runs in the background on this Mac, reviews your software projects and brings at most 3 improvements per project each week. Antigravity (`agy`) thinks. Claude Code writes only what you accept. Nothing is ever pushed, merged or deployed.

## Every day

Open **CoFounder** from Spotlight or your Applications folder. It also opens by itself, at most once a day, when you come back to the Mac and something new is waiting (you can turn that off in Settings).

1. **Today**: one decision at a time: yes, tomorrow, or no with a one-tap reason. Add a remark to any of them; it goes to the builder. There is an undo. **Talk it over first** opens a chat about that idea: the answer comes from Antigravity, which checks the code, and when you agree on something you get one button that records it. Nothing happens until you press it.
2. **Builds**: read the change and tick any reviewer findings you want fixed. Claude fixes only those. Then take the branch yourself if you like it.
3. **Tell CoFounder something**: a remark for one project or for all of them. The agents read it from their next run.

| Command | What it does |
|---|---|
| `cofounder` | open the dashboard, same as the icon |
| `cofounder status` | what it is doing, or why it is waiting |
| `cofounder pause` / `resume` | stop and start all work |
| `cofounder review NAME` | review one project now, without waiting for idle time |
| `cofounder build N` | build accepted idea N now |
| `cofounder explain` | put waiting ideas that lack it into plain words |
| `cofounder report` | write this week's report now, without posting it |
| `cofounder updesk-login` | sign in to UpDesk for the weekly report |

## When it works

Only when the Mac has been idle for 10 minutes and is plugged in. One project a day, each project once a week. If you come back, it finishes the current step, stops, and carries on later.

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
