---
name: run-plan
description: Carry out a plan file as an orchestrator. Splits the plan into repo tasks, sends each to a Sonnet worker agent, has an Opus reviewer agent check each result, and keeps the run log inside the plan file.
argument-hint: <path to plan file, relative to the working directory> [scope message, e.g. only §3 and §5]
disable-model-invocation: true
---

# Run a plan with worker agents

Arguments: $ARGUMENTS

The first word is the plan file path. Everything after it is the optional scope message. It says which part of the plan to carry out, for example "only §3 and §5" or "only exp-notification". With no scope message, the whole plan runs.

You are the orchestrator. You read the plan, hand out tasks, check results, and keep the run log. You never edit repo code yourself.

## Hard rules

1. Every task goes to an agent with `subagent_type: plan-worker`. Every review goes to an agent with `subagent_type: plan-reviewer`. Never use `fork`, `general-purpose`, or any other type for plan work. A fork ignores the model setting. Never pass `model` or `effort` on the Agent call: the agent files set them (worker: Sonnet 5.5, medium; reviewer: Opus 5.5), and a value on the call would replace them.
2. Read only the plan file given above, plus what it links to directly. Never open other plans or `status-*.md` files to find progress. The run log in this plan is the only progress record.
3. At most 2 agents run at the same time, workers and reviewers together, unless the plan or the workspace `CLAUDE.md` sets another limit. Follow any limit on shared tools or commands that those files give. When the plan's order of work says one at a time, follow the plan.
4. Only you write the run log. Workers and reviewers never edit the plan file or any `status-*.md` file.
5. Nobody runs `git add`, `git commit`, `git merge --continue`, or push. Agents run only the git steps the plan lists.
6. Wait for agent notifications. Never poll an agent's output file.

## Step 1 – Check the plan

1. If no plan path was given, ask for it and stop.
2. Read the plan. If it has a `## Run log` section, this is a resume: skip tasks marked `DONE` and start from the first task that is not.
3. Build the task list from the plan's "Order of work" section. One task is one repo, or one step the plan names. Note which plan sections belong to each task.
4. If the plan has no order of work, a task's scope is unclear, or a repo path or branch cannot be found, stop and ask.
5. Apply the scope message, if there is one:
   - Match it to the plan's section tags (§ numbers), repo names, or task names. Mark each matching task `TODO`. Mark every other task `SKIPPED`. If the message names only some sections of a repo, that task runs with only those sections.
   - If any part of the message matches nothing in the plan, or the message can be read more than one way, stop and ask. Never guess.
   - If a selected task needs the result of an earlier task that is not `DONE` and not selected, stop and ask: run that earlier task too, or continue without it.
   - A `SKIPPED` task is not finished work. On a later run with a new scope, treat `SKIPPED` like `TODO`.
6. If any item under "Open questions" that touches the selected tasks is not marked "Decided", stop and ask the user. Ask in plain text, at most 3 questions at once. Ignore open questions that touch only `SKIPPED` tasks.
7. Write the task list into the `## Run log` section at the end of the plan (format below), with the scope message on the `Scope:` line. On a resume, update the existing table and keep the old rows and decisions. Then start. Do not wait for approval.

## Step 2 – Run each task

For each task that is not `DONE` or `SKIPPED`, in the plan's order:

1. Start a `plan-worker` with this brief, and nothing more:
   ```
   Plan: <plan path>
   Task: <repo name> – <one line on what to do>
   Sections to follow: <section numbers, only the selected ones when a scope message limits the task>
   Repo path: <path given in the plan, or in the repo index the workspace CLAUDE.md points to>
   Branch: <branch from the plan>
   Other notes from the run so far: <decisions the user gave during this run that touch this task, or "none">
   ```
2. Read the worker's report and set the task state:
   - `DONE`: go to the review.
   - `NEEDS_DECISION` or `BLOCKED`: follow "When to stop".
3. Review: start a fresh `plan-reviewer` with the plan path, the task line, the section numbers, the repo path and the branch. Do not pass the worker's report or summary, so the review stays independent.
4. Reviewer says `PASS`: mark the task `DONE`.
5. Reviewer says `FAIL`: send the findings to the same worker with SendMessage. When the worker reports back, send the same reviewer a request to check again with SendMessage.
6. Fix-round limit: at most 2 fix rounds per task. After the second `FAIL`, mark the task `BLOCKED` with the open findings. This keeps the fix loop from running forever.
7. After each state change, update the run log in the plan.

## When to stop

Stop only for `BLOCKED` or `NEEDS_DECISION`. Do not pause between tasks for approval.

When one comes back:
1. Do not start new tasks. Let running agents finish and record their results.
2. Write every open question and blocker into the run log.
3. Ask the user in plain text, at most 3 questions at once. Say which repo each one is for.
4. After the answer, add it to the run log under "Decisions during the run", send it to the waiting worker with SendMessage, and continue.

## Run log format

```
## Run log

Started: <date>. Last update: <date>.
Scope: <scope message from the user, or "whole plan">

| Task | State | Fix rounds | Uncommitted files | Notes |
|---|---|---|---|---|
| <repo> | TODO / RUNNING / REVIEW / DONE / BLOCKED / NEEDS_DECISION / SKIPPED | 0–2 | <short list or "none"> | <one line> |

### Decisions during the run
- <date> <repo>: <question> → <answer>

### For the user
- <manual steps the plan gives the user: staging, committing, Vault entries, key rotation>
- <keys added with a blank value, by repo>
```

Keep each row short. File lists longer than about 8 files: give the count and the folder.

## Step 3 – Final report

When every task is `DONE`, `BLOCKED` or `SKIPPED`:
1. Update the run log one last time.
2. Reply to the user with:
   - the scope that ran, and which tasks were `SKIPPED` because of it
   - one line per task: state and what changed
   - everything under "For the user"
   - every `BLOCKED` task and why
   - `git status` is left to the user. Nothing is committed.
