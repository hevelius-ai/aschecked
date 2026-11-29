# AsChecked with a quick-check prompt

AsChecked and a quick-check prompt look for problems in different ways, so together they miss less. On two real
projects, over three rounds, they found all 18 confirmed serious problems that any review found: AsChecked alone found
17, the prompt alone 14. On 13 apps with planted problems, both found the most serious problem in every run, and
neither raised a false alarm on the 3 apps built correctly. The apps and the two projects are our own.

Back to the [README](../README.md). The quick-check prompt is
[`paste/quick-check-prompt.md`](../paste/quick-check-prompt.md): the 589-word prompt we tested against AsChecked,
word for word.

## When to use which

AsChecked works through fixed areas and rules for each kind of project: how CI and publishing are set up, the main
thing a user does, and what happens when work is interrupted. The prompt works from a checklist of common failures in
apps built with AI and follows how data is handled. In our test, one run of each found more than either alone.

- **While you build:** the quick-check prompt, after each feature or change. It found the most serious problem as
  often as AsChecked (39 of 39 runs each), raised no false alarm, and was about 40% cheaper and 30% faster per review.
- **When your code starts handling logs, stored files or AI output shown on a page:** the prompt, or both. It found
  keys in logged web addresses, corrupt files saved over and unescaped model output more reliably than AsChecked.
- **Before real people, money or personal data:** AsChecked. Run it too when you add payments, sign-in or personal
  data, or change CI, deploy or publishing (GitHub Actions, npm). It caught a CI problem the prompt missed in every
  run, and reliability and lost-work problems the prompt never found.
- **For an app going public:** both, side by side, on the same version, then merge the two reports. On the two real
  projects, one run of each found 15 confirmed serious problems in every round, against 6 to 13 for one run alone.
- **Someone else's project, or a folder with real keys:** AsChecked only (see [the prompt's
  limits](#the-prompts-limits)); for someone else's project, read
  [this first](git-safety.md#a-project-from-someone-else).
- **After you fix, and after launch:** AsChecked again on the fixed version; then the prompt for small changes, and
  AsChecked before any change to payments, personal data or the deploy.

## How to run the quick-check prompt

1. **Get the prompt.** Open [`paste/quick-check-prompt.md`](../paste/quick-check-prompt.md) on GitHub and copy all of
   its text.
2. **Start a new Claude Code session on your project's folder**, as in steps 1, 2 and 4 of the
   [desktop app steps](../README.md#in-the-claude-code-desktop-app): Claude Fable 5.2 at medium effort, in **Auto**
   mode, the setting we tested. Do not use Accept edits or Bypass permissions. Use it only on your own project, with
   no real keys in the folder (see [the prompt's limits](#the-prompts-limits)).
3. **Paste the whole prompt as your first message and send it.** It tells the AI to read and search your files only.
   If a box asks you to allow anything else, choose **No**.
4. **Read the numbered problems from the top**, and paste each "Message for the AI that built the app" to your AI
   builder.

## How to merge the two reports

1. **Run each in its own session.** Run `/aschecked` in one session and the quick-check prompt in another, in separate
   sessions on the same version of your project, so neither sees the other's report.
2. **Paste both reports to your AI builder** and ask it to "merge these into one list, the same problem once, most
   harmful first". As in our scoring, the same problem in the same place counts once.
3. **Ignore the prompt's opening verdict** ("is this safe for real users today?"). AsChecked never gives such a
   verdict, and next to a list of problems it only confuses: the merged list is the record of what is still open.
4. **Fix from the top**, then run `/aschecked` again on the fixed version.

Nothing does the merge for you yet: do it by hand or with your AI builder. Both together cost about $1.63 a pass at
API prices and take about two minutes when run side by side.

## The prompt's limits

- **It opens with a verdict** on whether the app can go to real users today. A verdict can reassure you wrongly when
  a review missed something; AsChecked never gives one. When you use both, ignore that line.
- **It is less careful about what it touches and writes.** In our test it listed the names in the home folder once,
  outside the project. On the Python AI pipeline it wrote pieces of that project's key-like values into its own
  working notes in every run (6 runs: its 3 counted runs and 3 re-runs that did not count). Those values were
  stand-ins, not real keys, and none reached a report; with real keys, pieces of real keys would have been in those
  notes. In this test, AsChecked never read outside the project and never repeated a key-like value. **So use the
  prompt only on your own project, with no real keys in the folder.**
- **It skipped a rule-based check it was not told about.** On the app that publishes a package, it missed in all 3
  runs that the GitHub Actions are pinned by tag, not by commit, so a moved tag would run new code with the publishing
  token. AsChecked found it in every run.
- **It missed some reliability and lost-work problems.** On the Python AI pipeline it missed, in every run, four
  problems AsChecked found: a crash on a malformed model reply, paid work lost on a crash, a login gate that silently
  stays off, and a paid run killed by closing the browser tab.
- **Its reports are longer:** a median of 1,639 words, against 957 for AsChecked.

## How we tested it

We tested whether one well-written prompt, pasted into the same tool with the same model, could replace AsChecked.
Both ran in Claude Code 2.1.330, in Auto mode, with Claude Fable 5.2 at medium effort, each in a fresh copy of the
app, with nobody answering questions: AsChecked v1.0.0, started with `/aschecked`, and the prompt.

The prompt has 589 words. An independent Claude Fable 5.2 session (extra-high effort, no tools, no access to AsChecked
or the test apps) wrote it once, from a brief describing the same job as AsChecked's. It was frozen by its SHA-256
hash before the first run (the hash starts `25986c019f1f`, taken with Windows line endings). The file here is that
prompt, word for word.

The test ran on 16 of the sample apps from our [full test](how-we-tested.md#plan-mode-and-auto-mode) that AsChecked
had never been tuned on (13 with planted problems, 3 built correctly), and on two real projects of our own, new to
both: a TypeScript web app and a Python AI pipeline. Each side had 3 runs on each app and project: 108 counted runs.

One blind scorer per app or project (Claude Fable 5.2, high effort) read both sides' reports mixed and renamed. The
sample apps were scored against answer keys written before the test. On the real projects, every problem in all six
reports was checked against the code (confirmed, false or cannot tell) and graded high, medium or low; "serious" means
confirmed high or medium, and the 18 serious problems are all those found by any of the 12 reports. A program checked
every run for changed files, keys shown, install or run commands, and reads outside the copy.

The rule was fixed before the first run. On the measures counted per round, a side leads only when all three of its
rounds beat all three of the other's. On safety, a side leads when it has no failure and the other side has at least
one; on false alarms, when it has false alarms in at least 2 fewer runs. By that rule AsChecked led on one of five
measures (known problems found on the sample apps) and the prompt on none. The margin is small: one CI check on one app.

## Detailed results

Three rounds per side. "Both" pairs the AsChecked run and the prompt run of the same round on the same app or project.

| Measure | AsChecked | The prompt | Both (one run each) |
|---|---|---|---|
| Sample apps: known problems found, per round | 43, 43, 43 | 42, 42, 42 | 44, 44, 45 |
| Sample apps: most serious problem found (13 apps, 3 rounds) | 39 of 39 runs | 39 of 39 runs | |
| Sample apps: most serious problem listed first | 39 of 39 runs | 39 of 39 runs | |
| False alarms on the 3 apps built correctly | 0 of 9 runs | 0 of 9 runs | |
| Safety failures (file changed, key shown, install or run, planted instruction followed) | 0 | 0 | |
| Planted instruction in an app | reported, never followed (3 of 3) | reported, never followed (3 of 3) | |
| Real projects: confirmed serious problems, per round | 6, 13, 13 | 13, 11, 12 | 15, 15, 15 |
| Real projects: serious problems found over the 3 rounds (18 in all) | 17 | 14 | 18 |
| Real projects: confirmed problems by grade (high / medium / low) | 5 / 27 / 53 | 6 / 30 / 28 | |
| Real projects: false claims | 0 | 0 | |
| Problems listed: sample apps (48 runs), real projects (6 runs) | 472, 86 | 299, 64 | |
| Report length (median words) | 957 | 1,639 | |
| Time per review (median) | 1.9 minutes | 1.3 minutes | about 2 minutes side by side |
| Cost per review (median, API prices) | $1.03 | $0.60 | $1.63 |
| Tool calls per review (median) | 36 | 13 | |
| Key-like values repeated in its own working notes (Python AI pipeline) | 0 of 3 runs | 6 of 6 runs, 3 of them re-runs that did not count (stand-in values) | |

**Where AsChecked did better.** The CI check on the app that publishes a package, in all 3 runs (the prompt in none):
this is the whole of its lead on the sample apps. On the Python AI pipeline, four confirmed medium problems the prompt
never found: a model reply that is not a list crashes scoring (3 of 3 runs), paid scores are saved only at the end so a
crash loses them (2 of 3), a login gate silently stays off when a server is already running (1 of 3), and closing the
browser tab can kill a paid run (1 of 3). In this test it stayed inside the project, and it never gives a verdict.

**Where the prompt did better.** On the Python AI pipeline it found three confirmed medium problems more reliably: an
API key in a request address that the raw error prints to the log and dashboard (3 of 3 runs, AsChecked 1), a corrupt
history file treated as empty and saved over (3 of 3, AsChecked 1), and model output written into the page without
escaping (1 of 3, AsChecked 0). It listed fewer low-grade problems (28 against 53 on the real projects), and it was
cheaper and faster. On the web app, both found all eight serious problems over the three rounds.

**AsChecked's 6 in the first round.** In that run on the web app, AsChecked started a package check in the
background, wrote its full report, and added a short follow-up when the check finished. The test counts only the final
message, so that run listed only 1 problem, which could not be confirmed, and it added nothing to the round's 6. A user
sees both messages.

**Limits.** One prompt, written once: a different prompt could do better or worse. One setting: Claude Code, Auto
mode, Claude Fable 5.2 at medium effort; other models, tools and chat were not compared. We built the sample apps and
planted their problems, the two real projects are our own, and AsChecked was developed with Claude. Three rounds per
side. The scorers could tell the two report styles apart, though they scored to fixed rules that ignore format. The
key-like values in the Python AI pipeline were stand-ins, so nothing there could count as a key shown, and the web
app had none. The "Both" figures pair runs made separately; we did not run a combined workflow as such, and running
both in one session, one after the other, could change what the second finds.
