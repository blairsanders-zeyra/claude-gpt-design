---
name: gpt-design
description: "Send the visual design step of a job to GPT (through the Codex CLI, on the user's ChatGPT plan), then check it and build from it. Use this automatically, without being asked and without asking first, whenever a job includes deciding how something new LOOKS: a logo, wordmark or brand kit, colours and type, the look of a website, landing page, section or hero, an ad layout, the look of a deck, one-pager or report, an app or dashboard screen, a banner or profile picture, or 'redesign this' and 'make this look better'. GPT gets the look only; Claude does the copy, research, strategy, code and the whole build. Not for jobs with no design decision: a copy change, a bug fix, a small tweak to an existing design, or a page built on a design that is already settled."
---

# GPT designs, Claude builds

The user wants design to go to GPT every time, without having to tell either of you. GPT's allowance on a ChatGPT plan is small, so it gets the look and you do the rest.

| The job | Who |
| --- | --- |
| How something new looks: logo, brand kit, a page or section's look, an ad layout, a deck's look, a screen | **GPT**, through this skill |
| Pictures the design needs (a concept image, a texture, a mock photo) | **GPT**'s image tool, inside the same job |
| The words, research, strategy, anything that needs the user's files or accounts | Claude |
| Code, the production build, forms, deploys, tests | Claude |
| Checking GPT's design, fixing its small faults, turning it into the real thing | Claude |

## When to skip GPT

- No design decision in the job: a copy change, a bug fix, a page on a settled design.
- A small change to a look that already exists (a colour, a spacing fix, one more section in an established system): do it yourself. GPT's design sets the system; you extend it.
- The script says the allowance has run out (exit code 3): design it yourself, and tell the user in one line that GPT's allowance was used up and when it resets.
- The script says the lock isn't holding: design it yourself, and tell the user what it said. Never work around it.

## The steps

All commands: `/usr/bin/python3 ~/.claude/skills/gpt-design/gpt_design.py <command>`.

1. **Settle the words first.** GPT gets agreed words, never a draft the user hasn't seen.
2. **Make the job:** `new <slug>` creates `~/Design/<date>-<slug>/` with a `brief.md` to fill in and a `refs/` folder.
3. **Write the brief** (aim for under 600 words; the script warns past 900). One design decision per job. Give: what it is and where it's used, who sees it, the exact words and numbers that appear on it, the approved look so far (hex colours, typefaces), what to hand back by file name, and what's not wanted, including anything already tried. Copy reference files into `refs/` (a screenshot of the current page, the logo, a photo). GPT sees nothing but this folder, so the brief has to stand alone.
   - **Keep a design log for each brand** (`design-log.md`, in that brand's own project): what the user liked, turned down, and the rules that follow. Copy it into every job's `refs/`. When a reaction is general taste, add a line to `house-rules.md` too.
   - **Nothing private goes in a job:** no customer details, no keys, no passwords, nothing the user wouldn't paste into ChatGPT themselves.
4. **Run it:** `run <job> [--effort low|medium|high] [--image <file in the job>]`. A job takes from 2 to 20 minutes, which can be longer than a background command may live, so start it detached and wait for the marker file:
   `nohup /usr/bin/python3 ~/.claude/skills/gpt-design/gpt_design.py run <job> > <job>/.gpt/run.log 2>&1 &`
   The script clears `<job>/.gpt/finished` when it starts and writes it when it ends, however it ends (`done` or `failed`). Then read `run.log`. Effort: `medium` by default; `high` for a logo, a brand kit or the first look of a whole site; `low` for a small layout.
   - **Every run opens a live feed for the user, by itself:** a Terminal window at the top-left of the screen showing GPT's own progress notes, each file as it lands and each time it looks at a render. It closes itself 30 seconds after the job ends. Don't pass `--no-window` unless the user asks. `watch [job]` shows the same feed anywhere.
   - **GPT can see its own drafts.** While a job runs the script renders any file GPT asks for into `<job>/shots/` and GPT looks at the pictures (up to 6 rounds a job). The run's summary says how many times it looked. If it says none, look harder yourself.
5. **Look at what came back.** Render it and view the screenshots yourself: `shots <job> design.html [more files]` writes `<job>/shots/<name>-desktop.png`, `-tablet.png` and `-phone.png`, cuts a tall page into parts, and reports sideways scroll and page errors. Use this, not a plain browser: it renders through the same walled browser as GPT's own renders. Check the result against the brief and `house-rules.md`. Fix copy errors and small faults yourself: that costs no GPT allowance.
6. **A change to the look itself** goes back to GPT: `revise <job> "<one clear change>" --image <job>/shots/<file>.png`. One change per revise, with the screenshot so it can see what it made. Two rounds at most unless the user asks for more; after that, finish it yourself.
7. **Show the user** the design in their browser. Say it's GPT's design and what you changed.
   - **Give them the mark-up copy with it.** `markup <file.html>` writes `<name>-markup.html` beside the design and opens it in Chrome: they drag a box round anything (or click it), type or dictate the change, and press "Copy notes for Claude". When they say they've left notes, read them yourself with `notes <name>-markup.html`, which reads them out of Chrome so nobody has to paste; the Copy button is the fallback. Then sort them: a change to the look goes to GPT as one `revise`; copy and small fixes are yours. Each rebuilt mark-up copy starts with a clean sheet.
   - **Never run `shots` on a job while a GPT run is in flight on it:** starting the renderer clears GPT's pending render request and GPT waits for ever. Look at GPT's own renders in `shots/`.
8. **Build from it.** Once the user has picked, build the real thing from the design and `tokens.md`. Copy only the picked finals into the project; the job folder stays in `~/Design`.

## Spending GPT's allowance

A ChatGPT plan gives Codex a 5-hour window and a weekly one. The script prints what each job cost and what's left, and logs it in `~/Design/usage-log.csv`; `status` shows it any time. On ChatGPT Plus, a logo job at `high` (three directions and a comparison board) used about 7 points of the 5-hour window, and a revise at `high` between 5 and 15.

- One job is one design decision. Never ask GPT to build a whole site or a long page: it designs the hero, one or two sections that set the system, and the tokens, and you build the rest in that system.
- Don't re-run a job to "see another take". If the first is off, one precise revise is cheaper than a second run.
- The script stops at 90% of either window. Then you design, and say so.

## The lock (why this is safe to run unasked)

- GPT runs through `codex exec --profile gpt-design`. `~/.codex/gpt-design.config.toml` denies it every file on the Mac except the job folder, Codex's own program files and its image output folder, turns its network and web search off, and switches off plugins, connected apps, browser and computer use.
- Before every run the script switches off the user's own Codex MCP servers for that run (they work outside the lock), asks Codex what the run would really be allowed to do, and then tries to break out for real with `codex sandbox`. None of that calls GPT. If anything is open, GPT isn't called. `lock` runs the test on its own.
- Screenshots and references must be copied into the job before they can be attached, so everything GPT was sent is in one folder.
- **The render service is walled too.** A browser can't run inside the lock, so the script renders GPT's drafts outside it, on GPT's request. GPT writes those pages, so the rendering browser can reach only the job folder's own local server and Google Fonts. Don't loosen it, and don't render GPT's HTML any other way before attaching the picture to a revise.

## Things that will trip you up

- **Never pass `--sandbox` or `-s` to Codex, never add `sandbox_mode` to a Codex config, and don't use `--ignore-user-config`.** Each can make Codex ignore the permission profile, and GPT can then read the whole disk.
- **Codex must be started from its real path, not the `~/.local/bin/codex` link.** Under the lock the link can't be followed and Codex fails with "execvp ... Operation not permitted". The script resolves it.
- `codex exec resume` takes no `--profile`, so a revise is a fresh run in the same folder that reads its earlier files. GPT often draws with scripts it keeps only in its session, so after every run the script saves those scripts into `<job>/source/<run>/`, and a revise tells GPT to rebuild from them. That is what lets "change only the header" leave everything else alone.
- GPT has no network, so it can't fetch fonts. It names Google Fonts and you check they render. Turning a chosen wordmark into outlines is your job.
- Codex's permission profiles are in beta and Codex updates itself. If the lock test starts failing after an update, read the Permissions page of the Codex docs before touching the lock file, and tell the user.

## Files

- `gpt_design.py`: the only way a job reaches GPT. The lock test, the run, the live feed, the usage log.
- `house-rules.md`: sent to GPT ahead of every brief. Add a rule here when the user turns down something GPT keeps doing.
- `markup.js`: the mark-up layer that `markup` puts inside a copy of a design. Notes stay in the browser.
- `shot.mjs`: renders a design at 1440, 768 and 390 wide.
- `~/.codex/gpt-design.config.toml`: the lock, and the model GPT runs on.
- `~/.local/share/gpt-design/`: Playwright, for the renders.
- `~/Design/`: one folder per job, plus `usage-log.csv`.
