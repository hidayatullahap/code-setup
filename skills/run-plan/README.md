# run-plan

Runs a plan file with helper agents. A worker agent does each task. A reviewer agent checks each result. The main session keeps a run log inside the plan file.

## Files

- `SKILL.md` – the skill. Start it with `/run-plan <path to plan file>`. Add a scope message after the path to run only part of the plan, for example `/run-plan plan.md only §3 and §5`.
- `agents/plan-worker.md` – the worker agent. It does one task in one repo.
- `agents/plan-reviewer.md` – the reviewer agent. It checks one finished task and changes nothing.

The skill needs both agent files. Without them, the skill cannot start its workers and reviewers.

## Install for all projects

Copy the skill folder and the two agent files into your Claude folder (`~/.claude`; on Windows, `%USERPROFILE%\.claude`):

| From | To |
|---|---|
| `skills/run-plan/` (without `agents/`) | `~/.claude/skills/run-plan/` |
| `skills/run-plan/agents/plan-worker.md` | `~/.claude/agents/plan-worker.md` |
| `skills/run-plan/agents/plan-reviewer.md` | `~/.claude/agents/plan-reviewer.md` |

Run these commands from the root of this repo:

```
mkdir -p ~/.claude/skills/run-plan ~/.claude/agents
cp skills/run-plan/SKILL.md skills/run-plan/README.md ~/.claude/skills/run-plan/
cp skills/run-plan/agents/*.md ~/.claude/agents/
```

Restart Claude Code after copying so it loads the new agents.

## Install for one project

Copy the same files into the project's `.claude` folder instead:

- `.claude/skills/run-plan/`
- `.claude/agents/`

## Notes

- The agent files must sit in an `agents` folder that Claude Code reads (`~/.claude/agents` or `.claude/agents`). Keeping them only inside `skills/run-plan/agents/` does not load them.
- The agent files set the models: the worker uses Sonnet, the reviewer uses Opus. Edit the top of each agent file to change this.
- The agents hold no language or workspace rules. They read the `CLAUDE.md` or `AGENTS.md` in the workspace root and in the repo, and take build and test commands from the plan and those files.
- If a `read-config-safely` skill is installed, the agents use it to read env and config files.
