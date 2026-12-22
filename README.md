# GPT designs, Claude builds

A skill for Claude Code on a Mac. When a job needs something designed (a logo, a page, an ad, a deck, an app screen), Claude writes a brief, hands it to GPT through the Codex CLI on your ChatGPT plan, checks what comes back, and builds the real thing from it. You don't have to ask for it.

While GPT works, a Terminal window pops up in the top-left corner so you can watch. It looks like this:

```
Watching GPT work on: 2026-01-15-corner-coffee
5:04:21pm  GPT: I'll check the folder for design notes, then make the hero and review it at all three screen widths.
5:04:38pm  made design.html  (2 KB)
5:04:41pm  GPT is asking to see its work rendered
5:04:50pm  3 new screenshots of its draft in shots/
5:04:53pm  GPT is looking at its render
5:05:12pm  GPT: The hero fits all three screens. Some letters touch in the headline, so I'll loosen the spacing and check again.
5:05:20pm  updated design.html  (2 KB)
5:05:58pm  GPT has finished this job.
```

It closes itself 30 seconds after the job ends. Closing it early doesn't stop GPT.

## What you need

- A Mac with Claude Code.
- A ChatGPT plan that includes Codex and GPT-6.3-Astra (Plus is enough). No API key.
- The Codex CLI, from OpenAI's own installer: `curl -fsSL https://chatgpt.com/codex/install.sh | sh`, then `codex login`. The Homebrew and npm versions go somewhere this skill doesn't look.
- [Node](https://nodejs.org), so GPT can see screenshots of its own drafts. It works without, but then GPT is designing blind.

## Install

Paste this repo's link into Claude Code and say "install this", or:

```bash
git clone https://github.com/blairsanders-zeyra/claude-gpt-design.git
```

```bash
./claude-gpt-design/install.sh
```

Then start a new Claude Code session and ask for something that needs designing. To update, pull and run `install.sh` again.

It adds one short section to `~/.claude/CLAUDE.md`. That section is what makes Claude use GPT without being asked.

## Is it safe?

GPT is locked to one job folder under `~/Design`. It can't read anything else on your Mac, has no internet, and your Codex MCP servers, plugins and connected apps are switched off for the run. The lock is tested before every job, and if any part of it is open, GPT isn't called. Your normal Codex sessions aren't changed.

What Claude puts in the job folder does go to OpenAI, the same as pasting it into ChatGPT.

When you leave mark-up notes on a design, Claude can read them out of Chrome's saved page data. It looks only for this tool's own notes.

## Make it yours

- `~/.claude/skills/gpt-design/house-rules.md` is what GPT is told before every job. The taste section is a starting point: change it to your own. Updates won't overwrite it.
- `~/.codex/gpt-design.config.toml` sets the model, if your plan doesn't have GPT-6.3-Astra yet.
- No pop-up: tell Claude you don't want the window.

Each job uses part of your ChatGPT allowance, roughly 2 to 15 points out of 100 of the 5-hour window on Plus. At 90% it stops and Claude does the design instead. Ask Claude for the "GPT design status" to see what's left.

## Remove it

Delete `~/.claude/skills/gpt-design`, `~/.codex/gpt-design.config.toml`, `~/.local/share/gpt-design`, and the `gpt-design` section in `~/.claude/CLAUDE.md`. Your designs stay in `~/Design`.
