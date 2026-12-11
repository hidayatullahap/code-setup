import json
import re
import shlex
import sys

EXIT_ALLOW = 0
EXIT_BLOCK = 2
SHELL_TOOLS = ("Bash", "PowerShell")
GREP_PATH_FIELDS = ("path", "glob")
JSON_TYPE_NAME = "json"
LINE_BREAK = "\n"
SEGMENT_SEPARATORS = ";&|" + LINE_BREAK
PIPE = "|"
AMPERSAND = "&"
REDIRECT_CHARACTER = ">"
QUOTE_CHARACTERS = "\"'"
SINGLE_QUOTE = "'"
ESCAPE_CHARACTER = "\\"
GREP_COMMAND_NAMES = {"grep", "egrep", "fgrep", "rg"}
BLOCK_MESSAGE = (
    "Blocked: this file can hold secrets. Do not read env or JSON files directly. "
    "Run `python \"$HOME/.claude/skills/read-config-safely/scripts/sanitize-secrets.py\" <file>` "
    "and read its output instead. Write the script path out in full, not as a variable such as $S. "
    "You may pipe the output, or save it with `>` to a file that is not an env or JSON file. "
    "Skill: read-config-safely."
)
UNREADABLE_INPUT_MESSAGE = "Blocked: the config-read check could not read its input."

SHELL_BLOCK_KEYWORD = r"^\s*(?:(?:do|then|else|time)\s+)?"
GIT_PREFIX = r"git\s+(?:-C\s+\S+\s+)?"
SANITIZER_SCRIPT = r"(?:python3?|py)(?:\.exe)?\s+(?:-I\s+)?[^\s`<>()|;&]*sanitize-secrets\.py[\"']?"
PLAIN_ARGUMENTS = r"(?:[^<>`()$\n]|\$(?!\())+"

PROTECTED_NAME_PATTERN = re.compile(r"\.json(?!\w)|\.env(?![A-Za-z0-9])", re.IGNORECASE)
OUTPUT_REDIRECT_PATTERN = re.compile(r"\s*\d*>>?\s*(?P<target>\"[^\"]*\"|'[^']*'|[^\s\"'<>]+)")
COMMAND_SUBSTITUTION_PATTERN = re.compile(r"\$\(|`|<\(")
XARGS_PATTERN = re.compile(r"\bxargs\b")
HEREDOC_PATTERN = re.compile(r"<<-?\s*[\"']?[A-Za-z_]")
SHELL_FOR_LIST_PATTERN = re.compile(SHELL_BLOCK_KEYWORD + r"for\s+\w+\s+in(?:\s+[^\s()\[\]{}:=,]+)*\s*$")
SANITIZER_COMMAND_PATTERN = re.compile(
    SHELL_BLOCK_KEYWORD
    + SANITIZER_SCRIPT
    + r"\s+(?:\"(?:[^\"$`]|\$(?!\())*\"|'[^']*'|(?:[^\s$`<>()|;&\"']|\$(?!\())+)\s*$"
)
CONFIG_WRITER_COMMAND_PATTERN = re.compile(
    SHELL_BLOCK_KEYWORD
    + r"(?:python3?|py)(?:\.exe)?\s+(?:-I\s+)?[^\s`<>()|;&]*set-config-keys\.py[\"']?\s+"
    + PLAIN_ARGUMENTS
    + r"$"
)
SANITIZER_STDIN_COMMAND_PATTERN =re.compile(SHELL_BLOCK_KEYWORD + SANITIZER_SCRIPT + r"\s+--stdin\s*$")
PIPED_SOURCE_COMMAND_PATTERN = re.compile(
    SHELL_BLOCK_KEYWORD + r"(?:cat|" + GIT_PREFIX + r"show)\s+" + PLAIN_ARGUMENTS + r"$"
)
NAME_ONLY_COMMAND_PATTERN = re.compile(
    SHELL_BLOCK_KEYWORD
    + r"(?:ls|stat|test|file|find|wc|echo|"
    + GIT_PREFIX
    + r"(?:status|ls-files|checkout))\b"
)
GREP_FILE_READING_FLAG_PATTERN = re.compile(r"^(?:-[A-Za-z0-9]*[rRf]|--(?:recursive|dereference-recursive|file))")
GIT_DIFF_COMMAND_PATTERN = re.compile(SHELL_BLOCK_KEYWORD + GIT_PREFIX + r"diff\b")
GIT_NAME_ONLY_FLAG_PATTERN = re.compile(r"\s--(?:stat|name-only|name-status|numstat|shortstat)\b")
GIT_PATCH_FLAG_PATTERN = re.compile(r"\s(?:-p|--patch|-u|-U\d*|--unified|--word-diff)\b")
FIND_RUN_FLAG_PATTERN = re.compile(r"\s-(?:exec|execdir|ok|okdir)\b")


def names_protected_file(text):
    return PROTECTED_NAME_PATTERN.search(text) is not None


def redirects_into_protected_file(segment):
    return any(
        names_protected_file(match.group("target")) for match in OUTPUT_REDIRECT_PATTERN.finditer(segment)
    )


def is_trusted_script_command(command):
    return SANITIZER_COMMAND_PATTERN.match(command) or CONFIG_WRITER_COMMAND_PATTERN.match(command)


def is_git_diff_of_names_only(command):
    if not GIT_DIFF_COMMAND_PATTERN.match(command):
        return False
    return GIT_NAME_ONLY_FLAG_PATTERN.search(command) is not None and not GIT_PATCH_FLAG_PATTERN.search(command)


def is_name_only_command(command):
    if COMMAND_SUBSTITUTION_PATTERN.search(command) or FIND_RUN_FLAG_PATTERN.search(command):
        return False
    if NAME_ONLY_COMMAND_PATTERN.match(command) or SHELL_FOR_LIST_PATTERN.match(command):
        return True
    return is_git_diff_of_names_only(command)


def is_grep_naming_config_only_in_pattern(command):
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    if not words or words[0] not in GREP_COMMAND_NAMES:
        return False
    if any(GREP_FILE_READING_FLAG_PATTERN.match(word) for word in words[1:]):
        return False
    searched_files = [word for word in words[1:] if not word.startswith("-")][1:]
    return not any(names_protected_file(word) for word in searched_files)


def segment_reads_protected_file(segment):
    if not names_protected_file(segment):
        return False
    if LINE_BREAK in segment.strip() or redirects_into_protected_file(segment):
        return True
    command = OUTPUT_REDIRECT_PATTERN.sub("", segment)
    if is_trusted_script_command(command) or is_name_only_command(command):
        return False
    return not is_grep_naming_config_only_in_pattern(command)


def is_piped_into_sanitizer(segment, following_segment):
    if following_segment is None or not PIPED_SOURCE_COMMAND_PATTERN.match(segment):
        return False
    next_command, separator = following_segment
    if separator.strip() != PIPE:
        return False
    return SANITIZER_STDIN_COMMAND_PATTERN.match(OUTPUT_REDIRECT_PATTERN.sub("", next_command)) is not None


def next_quote_state(character, quote, escaped):
    if escaped:
        return quote, False
    if character == ESCAPE_CHARACTER and quote != SINGLE_QUOTE:
        return quote, True
    if quote:
        return (None if character == quote else quote), False
    return (character if character in QUOTE_CHARACTERS else None), False


def split_shell_segments(command):
    segments = []
    current = ""
    separator = ""
    separator_before = ""
    quote = None
    escaped = False
    for character in command:
        is_stream_copy = character == AMPERSAND and current.endswith(REDIRECT_CHARACTER) and not separator
        if not escaped and quote is None and character in SEGMENT_SEPARATORS and not is_stream_copy:
            separator += character
            continue
        if separator:
            segments.append((current, separator_before))
            current, separator_before, separator = "", separator, ""
        current += character
        quote, escaped = next_quote_state(character, quote, escaped)
    segments.append((current, separator_before))
    return segments


def shell_command_reads_protected_file(command):
    if names_protected_file(command) and (XARGS_PATTERN.search(command) or HEREDOC_PATTERN.search(command)):
        return True
    segments = split_shell_segments(command)
    for index, (segment, _) in enumerate(segments):
        following_segment = segments[index + 1] if index + 1 < len(segments) else None
        if not segment_reads_protected_file(segment):
            continue
        if not is_piped_into_sanitizer(segment, following_segment):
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
