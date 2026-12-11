import argparse
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

REDACTED = "<REDACTED>"
EXIT_OK = 0
EXIT_FAILURE = 1
JSON_INDENT = 2
JSON_SUFFIX = ".json"
TEXT_ENCODING = "utf-8-sig"
PIPED_INPUT_PATH = Path("stdin")
JSON_OPENERS = ("{", "[")
QUOTE_CHARACTERS = "\"'"
ENV_COMMENT_PREFIX = "#"
BOOLEAN_WORDS = {"true", "false"}
HTTP_METHOD_WORDS = {"get", "post", "put", "patch", "delete", "head", "options"}
REMOVED_TOP_LEVEL_KEYS = ("redisuniv", "database")
MIN_RANDOM_TOKEN_LENGTH = 24
MIN_RANDOM_TOKEN_ENTROPY = 4.0
HEADER_NAME_FIELDS = {"path", "name", "header", "key"}
HEADER_VALUE_FIELD = "value"

SECRET_KEY_FRAGMENTS = (
    "password", "passwd", "passphrase", "secret", "token", "apikey", "accesskey",
    "privatekey", "signingkey", "encryptionkey", "credential", "connectionstring",
    "authorization", "bearer", "jwt", "cookie",
)
SECRET_KEY_WORDS = {"pin", "cred", "creds", "dsn"}
SECRET_KEY_SUFFIXES = ("key", "pass", "pwd")

KEY_WORD_PATTERN = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")
ENV_ASSIGNMENT_PATTERN = re.compile(
    r"^(?P<prefix>\s*(?:#\s*)?(?:export\s+)?)(?P<key>[A-Za-z_][A-Za-z0-9_.-]*)"
    r"(?P<separator>\s*=\s*)(?P<value>.*)$"
)
URL_CREDENTIALS_PATTERN = re.compile(r"(?P<user>[^\s/:@;,\"'&=]*):(?P<password>[^\s/]+)@")
KEY_VALUE_PAIR_PATTERN = re.compile(r"(?P<name>[^;&=\s?][^;&=?]*)=(?P<value>[^;&]*)")
ROUTE_VALUE_PATTERN = re.compile(r"^(?:/\S*|https?://\S+)$", re.IGNORECASE)
IP_ADDRESS_URL_PATTERN =re.compile(r"://(?:[^/@\s]*@)?\d{1,3}(?:\.\d{1,3}){3}\b")
RANDOM_TOKEN_CHARACTERS =re.compile(r"^[A-Za-z0-9+/=_-]+$")
SECRET_SHAPE_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z ]+-----"),
    re.compile(r"^(Basic|Bearer|Digest|Negotiate)\s+[A-Za-z0-9+/=._~-]{8,}$", re.IGNORECASE),
    re.compile(r"hooks\.slack\.com/services/\S+"),
    re.compile(r"discord(?:app)?\.com/api/webhooks/\S+"),
    re.compile(r"^eyJ[\w-]+\.[\w-]+\.[\w-]*$"),
    re.compile(r"^(AKIA|ASIA)[0-9A-Z]{16}$"),
    re.compile(r"^(ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}$"),
    re.compile(r"^github_pat_\w{20,}$"),
    re.compile(r"^glpat-[\w-]{20,}$"),
    re.compile(r"^xox[abprs]-[\w-]{10,}$"),
    re.compile(r"^sk-[\w-]{20,}$"),
    re.compile(r"^(sk|rk|pk)_(live|test)_\w{16,}$"),
    re.compile(r"^AIza[\w-]{35}$"),
    re.compile(r"^ya29\.[\w.-]{20,}$"),
    re.compile(r"^[0-9a-fA-F]{32,}$"),
)


def split_key_words(name):
    return [word.lower() for word in KEY_WORD_PATTERN.findall(name)]


def is_secret_key(name):
    words = split_key_words(name)
    joined_words = "".join(words)
    if any(fragment in joined_words for fragment in SECRET_KEY_FRAGMENTS):
        return True
    return any(word in SECRET_KEY_WORDS or word.endswith(SECRET_KEY_SUFFIXES) for word in words)


def shannon_entropy(text):
    total = len(text)
    return -sum((count / total) * math.log2(count / total) for count in Counter(text).values())


def is_random_token(text):
    if len(text) < MIN_RANDOM_TOKEN_LENGTH or not RANDOM_TOKEN_CHARACTERS.match(text):
        return False
    if not any(character.isdigit() for character in text):
        return False
    return shannon_entropy(text) >= MIN_RANDOM_TOKEN_ENTROPY


def looks_like_secret(text):
    candidate = text.strip().strip(QUOTE_CHARACTERS)
    if any(pattern.search(candidate) for pattern in SECRET_SHAPE_PATTERNS):
        return True
    return is_random_token(candidate)


def mask_url_credentials(text):
    return URL_CREDENTIALS_PATTERN.sub(rf"\g<user>:{REDACTED}@", text)


def mask_key_value_pairs(text):
    def mask_pair(match):
        name, value = match.group("name"), match.group("value")
        if value.strip() and (is_secret_key(name) or looks_like_secret(value)):
            return f"{name}={REDACTED}"
        return f"{name}={mask_key_value_pairs(value)}"

    return KEY_VALUE_PAIR_PATTERN.sub(mask_pair, text)


def parse_json_container(text):
    stripped = text.strip()
    if not stripped.startswith(JSON_OPENERS):
        return None
    try:
        return json.loads(stripped)
    except ValueError:
        return None


def sanitize_string(value):
    if looks_like_secret(value):
        return REDACTED
    container = parse_json_container(value)
    if container is None:
        return mask_key_value_pairs(mask_url_credentials(value))
    sanitized = sanitize_json_node(container)
    if sanitized == container:
        return value
    return json.dumps(sanitized, ensure_ascii=False)


def is_ip_address_url(value):
    return isinstance(value, str) and IP_ADDRESS_URL_PATTERN.search(value) is not None


def is_plain_route(value):
    if not isinstance(value, str):
        return False
    text = value.strip().strip(QUOTE_CHARACTERS)
    if is_ip_address_url(text):
        return False
    return text.lower() in HTTP_METHOD_WORDS or ROUTE_VALUE_PATTERN.match(text) is not None


def should_drop_json_child(child):
    if is_ip_address_url(child):
        return True
    return isinstance(child, dict) and any(is_ip_address_url(value) for value in child.values())


def drop_removed_top_level_keys(document):
    if not isinstance(document, dict):
        return document
    return {
        name: child for name, child in document.items() if name.lower() not in REMOVED_TOP_LEVEL_KEYS
    }


def last_key_word(name):
    words = split_key_words(name)
    return words[-1] if words else ""


def find_secret_header_value_fields(node):
    names_secret_header = any(
        last_key_word(field) in HEADER_NAME_FIELDS and isinstance(child, str) and is_secret_key(child)
        for field, child in node.items()
    )
    if not names_secret_header:
        return set()
    return {field for field in node if last_key_word(field) == HEADER_VALUE_FIELD}


def sanitize_json_node(node, inside_secret_key=False):
    if isinstance(node, dict):
        secret_header_fields = find_secret_header_value_fields(node)
        return {
            name: sanitize_json_node(
                child, inside_secret_key or is_secret_key(name) or name in secret_header_fields
            )
            for name, child in node.items()
            if not should_drop_json_child(child)
        }
    if isinstance(node, list):
        return [
            sanitize_json_node(child, inside_secret_key)
            for child in node
            if not should_drop_json_child(child)
        ]
    if node is None or isinstance(node, bool) or node == "":
        return node
    if inside_secret_key and not is_plain_route(node):
        return REDACTED
    if isinstance(node, str):
        return sanitize_string(node)
    return node


def sanitize_env_value(key, raw_value):
    plain_value = raw_value.strip().strip(QUOTE_CHARACTERS)
    if not plain_value or plain_value.lower() in BOOLEAN_WORDS:
        return raw_value
    if is_secret_key(key) and not is_plain_route(plain_value):
        return REDACTED
    sanitized = sanitize_string(plain_value)
    return raw_value if sanitized == plain_value else sanitized


def sanitize_env_line(line):
    match = ENV_ASSIGNMENT_PATTERN.match(line)
    if match:
        if match.group("key").lower() in REMOVED_TOP_LEVEL_KEYS or is_ip_address_url(match.group("value")):
            return None
        value = sanitize_env_value(match.group("key"), match.group("value"))
        return f"{match.group('prefix')}{match.group('key')}{match.group('separator')}{value}"
    stripped = line.strip()
    if not stripped:
        return line
    if stripped.startswith(ENV_COMMENT_PREFIX):
        return REDACTED if looks_like_secret(stripped.lstrip(ENV_COMMENT_PREFIX)) else line
    return REDACTED


def find_open_quote(match):
    if match is None or ENV_COMMENT_PREFIX in match.group("prefix"):
        return None
    value = match.group("value").lstrip()
    if not value or value[0] not in QUOTE_CHARACTERS:
        return None
    return None if value[0] in value[1:] else value[0]


def sanitize_env_text(text):
    sanitized_lines = []
    open_quote = None
    for line in text.split("\n"):
        if open_quote:
            sanitized_lines.append(REDACTED)
            open_quote = None if open_quote in line else open_quote
            continue
        sanitized_line = sanitize_env_line(line)
        if sanitized_line is not None:
            sanitized_lines.append(sanitized_line)
        open_quote = find_open_quote(ENV_ASSIGNMENT_PATTERN.match(line))
    return "\n".join(sanitized_lines)


def is_json_document(path, text):
    return path.suffix.lower() == JSON_SUFFIX or text.lstrip().startswith(JSON_OPENERS)


def sanitize_document(path, text):
    if not is_json_document(path, text):
        return sanitize_env_text(text)
    sanitized = sanitize_json_node(drop_removed_top_level_keys(json.loads(text)))
    return json.dumps(sanitized, indent=JSON_INDENT, ensure_ascii=False) + "\n"


def read_arguments(argv):
    parser = argparse.ArgumentParser(
        description="Print an env or JSON file with secret values replaced by " + REDACTED
    )
    parser.add_argument("path", type=Path, nargs="?")
    parser.add_argument(
        "--stdin", action="store_true", help="read the file text from piped input, such as from git show"
    )
    arguments = parser.parse_args(argv)
    if arguments.stdin and arguments.path is not None:
        parser.error("give a file path or --stdin, not both")
    if not arguments.stdin and arguments.path is None:
        parser.error("give a file path or --stdin")
    return arguments


def read_input_text(arguments):
    if arguments.stdin:
        return sys.stdin.buffer.read().decode(TEXT_ENCODING)
    return arguments.path.read_text(encoding=TEXT_ENCODING)


def main(argv):
    arguments = read_arguments(argv)
    try:
        text = read_input_text(arguments)
        output = sanitize_document(arguments.path or PIPED_INPUT_PATH, text)
    except UnicodeDecodeError:
        print("error: file is not valid UTF-8 text", file=sys.stderr)
        return EXIT_FAILURE
    except json.JSONDecodeError as error:
        print(f"error: invalid JSON: {error.msg} at line {error.lineno} column {error.colno}", file=sys.stderr)
        return EXIT_FAILURE
    except RecursionError:
        print("error: file is nested too deeply to sanitize", file=sys.stderr)
        return EXIT_FAILURE
    except OSError as error:
        print(f"error: cannot read file: {error.strerror}", file=sys.stderr)
        return EXIT_FAILURE
    sys.stdout.buffer.write(output.encode("utf-8"))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
