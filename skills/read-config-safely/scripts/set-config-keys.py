import argparse
import importlib.util
import json
import re
import sys
from collections import Counter, namedtuple
from pathlib import Path

EXIT_OK = 0
EXIT_FAILURE = 1
SANITIZER_PATH = Path(__file__).parent / "sanitize-secrets.py"
SET_COMMAND = "set"
COPY_COMMAND = "copy"
TEXT_ENCODING = "utf-8"
BYTE_ORDER_MARK = "\ufeff"
CRLF = "\r\n"
LF = "\n"
LINE_BREAK_CHARACTERS = "\r\n"
KEY_PATH_SEPARATOR = "."
RENAME_SEPARATOR = ":"
ASSIGNMENT_SEPARATOR = "="
DEFAULT_JSON_INDENT = 2
EMPTY_DISPLAY = "(empty)"
MISSING = object()
CONFIG_FILE_NAME_PATTERN = re.compile(r"\.json(?!\w)|\.env(?![A-Za-z0-9])", re.IGNORECASE)
JSON_INDENT_PATTERN = re.compile(r"\n([ \t]+)\S")
ENV_KEY_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")

KeyChange = namedtuple("KeyChange", ["key", "value", "hides_value"])


class ConfigEditError(Exception):
    pass


def load_sanitizer():
    spec = importlib.util.spec_from_file_location("sanitize_secrets", SANITIZER_PATH)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {SANITIZER_PATH.name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sanitizer = load_sanitizer()


def env_assignment_key(line):
    match = sanitizer.ENV_ASSIGNMENT_PATTERN.match(line)
    if match is None or sanitizer.ENV_COMMENT_PREFIX in match.group("prefix"):
        return None
    return match.group("key")


def unquote_env_text(text):
    stripped = text.strip()
    if len(stripped) > 1 and stripped[0] == stripped[-1] and stripped[0] in sanitizer.QUOTE_CHARACTERS:
        return stripped[1:-1]
    return stripped


class EnvDocument:
    def __init__(self, text):
        self.newline = CRLF if CRLF in text else LF
        self.lines = text.split(self.newline)

    def render(self):
        return self.newline.join(self.lines)

    def find_assignment(self, key):
        indexes = [index for index, line in enumerate(self.lines) if env_assignment_key(line) == key]
        if len(indexes) > 1:
            raise ConfigEditError(f"{key} appears {len(indexes)} times; fix the file by hand first")
        if not indexes:
            return None, None
        match = sanitizer.ENV_ASSIGNMENT_PATTERN.match(self.lines[indexes[0]])
        if sanitizer.find_open_quote(match):
            raise ConfigEditError(f"{key} has a value that spans several lines; edit it by hand")
        return indexes[0], match

    def get(self, key):
        _, match = self.find_assignment(key)
        return MISSING if match is None else match.group("value")

    def set(self, key, value):
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        if not ENV_KEY_PATTERN.match(key):
            raise ConfigEditError(f"{key} is not a valid env key name")
        if any(character in text for character in LINE_BREAK_CHARACTERS):
            raise ConfigEditError(f"the value for {key} has a line break; an env value must fit on one line")
        index, match = self.find_assignment(key)
        if match is not None:
            self.lines[index] = f"{match.group('prefix')}{key}{match.group('separator')}{text}"
            return
        insert_at = len(self.lines) - 1 if self.lines[-1] == "" else len(self.lines)
        self.lines.insert(insert_at, f"{key}{ASSIGNMENT_SEPARATOR}{text}")

    def value_from_argument(self, text):
        return text

    def value_from_env_text(self, text):
        return text


def split_key_path(key_path):
    parts = key_path.split(KEY_PATH_SEPARATOR)
    if not all(parts):
        raise ConfigEditError(f"{key_path} has an empty part; write nested keys like PubSub.Topic")
    return parts


def child_of(node, part):
    if isinstance(node, dict):
        return node.get(part, MISSING)
    if isinstance(node, list) and part.isdigit() and int(part) < len(node):
        return node[int(part)]
    return MISSING


def assign_child(node, part, value, key_path):
    if isinstance(node, dict):
        node[part] = value
        return
    if isinstance(node, list) and part.isdigit() and int(part) < len(node):
        node[int(part)] = value
        return
    raise ConfigEditError(f"cannot write {key_path}: {part} is not a field or an existing list item")


class JsonDocument:
    def __init__(self, text):
        self.newline = CRLF if CRLF in text else LF
        self.ends_with_newline = text.endswith(LF)
        indent_match = JSON_INDENT_PATTERN.search(text)
        self.indent = indent_match.group(1) if indent_match else DEFAULT_JSON_INDENT
        self.data = json.loads(text)

    def render(self):
        text = json.dumps(self.data, indent=self.indent, ensure_ascii=False).replace(LF, self.newline)
        return text + self.newline if self.ends_with_newline else text

    def get(self, key_path):
        node = self.data
        for part in split_key_path(key_path):
            node = child_of(node, part)
            if node is MISSING:
                return MISSING
        return node

    def set(self, key_path, value):
        *parents, last = split_key_path(key_path)
        node = self.data
        for part in parents:
            child = child_of(node, part)
            if child is MISSING and isinstance(node, dict):
                child = node[part] = {}
            if not isinstance(child, (dict, list)):
                raise ConfigEditError(f"cannot write {key_path}: {part} is not an object")
            node = child
        assign_child(node, last, value, key_path)

    def value_from_argument(self, text):
        try:
            return json.loads(text)
        except ValueError:
            return text

    def value_from_env_text(self, text):
        return unquote_env_text(text)


def load_document(path, text):
    if sanitizer.is_json_document(path, text):
        return JsonDocument(text)
    return EnvDocument(text)


def sanitized_view(path, text):
    return load_document(path, sanitizer.sanitize_document(path, text))


def display(value):
    if value is MISSING:
        return sanitizer.REDACTED
    if value == "":
        return EMPTY_DISPLAY
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def build_set_changes(target, assignments):
    changes = []
    for assignment in assignments:
        key, separator, text = assignment.partition(ASSIGNMENT_SEPARATOR)
        if not separator or not key:
            raise ConfigEditError("each change must look like KEY=VALUE; use KEY= for an empty value")
        changes.append(KeyChange(key, target.value_from_argument(text), False))
    return changes


def build_copy_changes(source_path, source_text, target, key_pairs):
    source = load_document(source_path, source_text)
    source_view = sanitized_view(source_path, source_text)
    changes = []
    for pair in key_pairs:
        source_key, _, target_key = pair.partition(RENAME_SEPARATOR)
        value = source.get(source_key)
        if value is MISSING:
            raise ConfigEditError(f"{source_path.name} has no key {source_key}")
        hides_value = display(source_view.get(source_key)) != display(value)
        if isinstance(source, EnvDocument):
            value = target.value_from_env_text(value)
        changes.append(KeyChange(target_key or source_key, value, hides_value))
    return changes


def refuse_repeated_keys(changes):
    repeated = [key for key, count in Counter(change.key for change in changes).items() if count > 1]
    if repeated:
        raise ConfigEditError(f"each key may appear once per run: {', '.join(repeated)}")


def describe_change(file_name, change, old_value, new_value, old_display, new_display):
    if old_value is MISSING:
        return f"{file_name}: {change.key} added = {new_display}"
    if old_value == new_value:
        return f"{file_name}: {change.key} unchanged = {new_display}"
    return f"{file_name}: {change.key} replaced = {new_display} (was {old_display})"


def apply_changes(target_path, target_text, target, changes):
    old_values = [target.get(change.key) for change in changes]
    for change in changes:
        target.set(change.key, change.value)
    new_text = target.render()
    old_view = sanitized_view(target_path, target_text)
    new_view = sanitized_view(target_path, new_text)
    report = []
    for change, old_value in zip(changes, old_values):
        new_value = target.get(change.key)
        new_display = display(new_view.get(change.key))
        if change.hides_value and new_display == display(new_value):
            raise ConfigEditError(
                f"{change.key} would show a value the source hides; "
                "pick a target key name that looks secret, such as one ending in _PASSWORD or _TOKEN"
            )
        old_display = display(old_view.get(change.key))
        report.append(describe_change(target_path.name, change, old_value, new_value, old_display, new_display))
    return new_text, report


def read_config(path):
    text = path.read_bytes().decode(TEXT_ENCODING)
    has_byte_order_mark = text.startswith(BYTE_ORDER_MARK)
    return (text[1:] if has_byte_order_mark else text), has_byte_order_mark


def write_config(path, text, has_byte_order_mark):
    prefix = BYTE_ORDER_MARK if has_byte_order_mark else ""
    path.write_bytes((prefix + text).encode(TEXT_ENCODING))


def run(arguments):
    target_path = arguments.target
    if not CONFIG_FILE_NAME_PATTERN.search(target_path.name):
        raise ConfigEditError("the target must be an env or JSON file, such as dev.env or stg.json")
    target_text, has_byte_order_mark = read_config(target_path)
    target = load_document(target_path, target_text)
    if arguments.command == SET_COMMAND:
        changes = build_set_changes(target, arguments.changes)
    else:
        source_text, _ = read_config(arguments.source)
        changes = build_copy_changes(arguments.source, source_text, target, arguments.keys)
    refuse_repeated_keys(changes)
    new_text, report = apply_changes(target_path, target_text, target, changes)
    if new_text != target_text:
        write_config(target_path, new_text, has_byte_order_mark)
    return report


def read_arguments(argv):
    parser = argparse.ArgumentParser(
        description="Add or replace keys in an env or JSON file. Reports values with secrets shown as "
        + sanitizer.REDACTED
    )
    commands = parser.add_subparsers(dest="command", required=True)
    set_parser = commands.add_parser(SET_COMMAND, help="write values you give")
    set_parser.add_argument("target", type=Path)
    set_parser.add_argument("changes", nargs="+", metavar="KEY=VALUE")
    copy_parser = commands.add_parser(COPY_COMMAND, help="copy values from another config file")
    copy_parser.add_argument("source", type=Path)
    copy_parser.add_argument("target", type=Path)
    copy_parser.add_argument("keys", nargs="+", metavar="KEY[:TARGET_KEY]")
    return parser.parse_args(argv)


def main(argv):
    arguments = read_arguments(argv)
    try:
        report = run(arguments)
    except ConfigEditError as error:
        print(f"error: {error}. Nothing was written.", file=sys.stderr)
        return EXIT_FAILURE
    except UnicodeDecodeError:
        print("error: a file is not valid UTF-8 text. Nothing was written.", file=sys.stderr)
        return EXIT_FAILURE
    except json.JSONDecodeError as error:
        print(f"error: invalid JSON: {error.msg} at line {error.lineno} column {error.colno}", file=sys.stderr)
        return EXIT_FAILURE
    except RecursionError:
        print("error: a file is nested too deeply. Nothing was written.", file=sys.stderr)
        return EXIT_FAILURE
    except OSError as error:
        print(f"error: cannot read or write file: {error.strerror}", file=sys.stderr)
        return EXIT_FAILURE
    sys.stdout.buffer.write(("\n".join(report) + "\n").encode(TEXT_ENCODING))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
