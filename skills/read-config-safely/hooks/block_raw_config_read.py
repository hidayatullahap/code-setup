import json
import re
import sys

EXIT_ALLOW = 0
EXIT_BLOCK = 2
SHELL_TOOLS = ("Bash", "PowerShell")
GREP_PATH_FIELDS = ("path", "glob")
JSON_TYPE_NAME = "json"
BLOCK_MESSAGE = (
    "Blocked: this file can hold secrets. Do not read env or JSON files directly. "
    "Run `python \"$HOME/.claude/skills/read-config-safely/scripts/sanitize-secrets.py\" <file>` "
    "and read its output instead. Skill: read-config-safely."
)
UNREADABLE_INPUT_MESSAGE = "Blocked: the config-read check could not read its input."

PROTECTED_NAME_PATTERN = re.compile(r"\.json(?!\w)|\.env(?![A-Za-z0-9])", re.IGNORECASE)
SHELL_SEGMENT_SEPARATOR = re.compile(r"[;&|\n]+")
SANITIZER_COMMAND_PATTERN = re.compile(
    r"^\s*(?:python3?|py)(?:\.exe)?\s+(?:-I\s+)?[^\s`<>()|;&]*sanitize-secrets\.py[\"']?"
    r"\s+(?:\"[^\"$`]*\"|'[^']*'|[^\s$`<>()|;&\"']+)\s*$"
)


def names_protected_file(text):
    return PROTECTED_NAME_PATTERN.search(text) is not None


def shell_command_reads_protected_file(command):
    for segment in SHELL_SEGMENT_SEPARATOR.split(command):
        if names_protected_file(segment) and not SANITIZER_COMMAND_PATTERN.match(segment):
            return True
    return False


def grep_reads_protected_file(tool_input):
    if tool_input.get("type") == JSON_TYPE_NAME:
        return True
    return any(names_protected_file(str(tool_input.get(field) or "")) for field in GREP_PATH_FIELDS)


def reads_protected_file(tool_name, tool_input):
    if tool_name == "Read":
        return names_protected_file(str(tool_input.get("file_path") or ""))
    if tool_name == "Grep":
        return grep_reads_protected_file(tool_input)
    if tool_name in SHELL_TOOLS:
        return shell_command_reads_protected_file(str(tool_input.get("command") or ""))
    return False


def main():
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError:
        print(UNREADABLE_INPUT_MESSAGE, file=sys.stderr)
        return EXIT_BLOCK
    tool_input = event.get("tool_input") if isinstance(event, dict) else None
    if not isinstance(tool_input, dict):
        print(UNREADABLE_INPUT_MESSAGE, file=sys.stderr)
        return EXIT_BLOCK
    if reads_protected_file(event.get("tool_name"), tool_input):
        print(BLOCK_MESSAGE, file=sys.stderr)
        return EXIT_BLOCK
    return EXIT_ALLOW


if __name__ == "__main__":
    sys.exit(main())
