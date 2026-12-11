import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_PATH = Path(__file__).parent / "sanitize-secrets.py"
REDACTED = "<REDACTED>"
SECRET = "hunter2-plain"
ENCODED_LOGIN = "Zm9vOmJhcjEyMw=="
EXIT_OK = 0
EXIT_FAILURE = 1


def load_sanitizer():
    spec = importlib.util.spec_from_file_location("sanitize_secrets", SCRIPT_PATH)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {SCRIPT_PATH.name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sanitizer = load_sanitizer()


def sanitize_json_text(text):
    return sanitizer.sanitize_document(Path("config.json"), text)


def sanitize_env_text(text):
    return sanitizer.sanitize_document(Path("config.env"), text)


def sanitize_json_value(value):
    return sanitize_json_text(json.dumps(value))


def run_script_on_bytes(content, file_name):
    with tempfile.TemporaryDirectory() as folder:
        file_path = Path(folder) / file_name
        file_path.write_bytes(content)
        return subprocess.run(
            [sys.executable, str(SCRIPT_PATH), str(file_path)], capture_output=True
        )


def run_script_on_piped_input(content, *extra_arguments):
    return subprocess.run(
        [sys.executable, str(SCRIPT_PATH), *extra_arguments], input=content, capture_output=True
    )


class SecretKeyNameTests(unittest.TestCase):
    def test_secret_looking_names_hide_their_value(self):
        names = (
            "ClientSecret", "client_secret", "CLIENT_SECRET", "apiKey", "api-key", "API_KEY",
            "AccessKeyId", "dbpassword", "DBPASS", "DB_PWD", "adminpass", "Passphrase",
            "privateKey", "ConnectionString", "jwt", "DbPwd", "SSHKEY", "Authorization",
        )
        for name in names:
            with self.subTest(name=name):
                self.assertNotIn(SECRET, sanitize_json_value({name: SECRET}))

    def test_plain_names_keep_their_value(self):
        document = {"Host": "example.com", "ServiceName": "Cash", "Port": "8080", "Region": "id"}
        output = json.loads(sanitize_json_value(document))
        self.assertEqual(output, document)

    def test_numbers_under_secret_names_are_hidden(self):
        self.assertNotIn("123456", sanitize_json_value({"pin": 123456}))

    def test_empty_null_and_boolean_values_stay(self):
        document = {"Password": "", "Token": None, "Password2": True}
        self.assertEqual(json.loads(sanitize_json_value(document)), document)

    def test_route_under_secret_name_stays_but_query_secret_is_hidden(self):
        output = sanitize_json_value({"TokenUrl": "/oauth/token", "OtherToken": f"/oauth?token={SECRET}"})
        self.assertIn("/oauth/token", output)
        self.assertNotIn(SECRET, output)


class HeaderPairTests(unittest.TestCase):
    def test_login_scheme_values_are_hidden_in_any_case(self):
        for scheme in ("Basic", "basic", "BEARER", "Bearer", "Digest", "Negotiate"):
            with self.subTest(scheme=scheme):
                output = sanitize_json_value({"Note": f"{scheme} {ENCODED_LOGIN}"})
                self.assertNotIn(ENCODED_LOGIN, output)

    def test_short_words_after_a_scheme_stay_visible(self):
        output = sanitize_json_value({"Notes": "Basic setup", "Mode": "Bearer"})
        self.assertIn("Basic setup", output)
        self.assertIn("Bearer", output)

    def test_value_next_to_secret_header_name_is_hidden(self):
        pairs = (
            ("Path", "Value"), ("path", "value"), ("Name", "Value"), ("Header", "Value"),
            ("Key", "Value"), ("HeaderName", "HeaderValue"), ("name", "value"),
        )
        header_names = (
            "Authorization", "authorization", "Proxy-Authorization", "X-Api-Key",
            "X-Auth-Token", "Cookie", "Set-Cookie",
        )
        for name_field, value_field in pairs:
            for header_name in header_names:
                with self.subTest(name_field=name_field, header_name=header_name):
                    output = sanitize_json_value({name_field: header_name, value_field: SECRET})
                    self.assertNotIn(SECRET, output)

    def test_value_next_to_plain_header_name_stays_visible(self):
        output = sanitize_json_value([
            {"Path": "Content-Type", "Value": "application/json"},
            {"Path": "Accept-Encoding", "Value": "gzip, deflate, br"},
        ])
        self.assertIn("application/json", output)
        self.assertIn("gzip, deflate, br", output)

    def test_non_text_values_next_to_secret_header_are_hidden(self):
        for value in (12345, ["a-secret-item"], {"inner": "a-secret-item"}):
            with self.subTest(value=value):
                output = sanitize_json_value({"Path": "Authorization", "Value": value})
                self.assertNotIn("12345", output)
                self.assertNotIn("a-secret-item", output)

    def test_container_style_environment_lists_hide_secret_entries(self):
        output = sanitize_json_value([
            {"name": "DB_PASSWORD", "value": SECRET},
            {"name": "LOG_LEVEL", "value": "debug"},
        ])
        self.assertNotIn(SECRET, output)
        self.assertIn("debug", output)


class SecretShapeTests(unittest.TestCase):
    def test_known_secret_shapes_are_hidden(self):
        shapes = {
            "jwt": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0." + "abc123",
            "aws": "AKIA" + "ABCDEFGHIJKLMNOP",
            "github": "ghp_" + "A1" * 20,
            "hex": "a1b2c3d4" * 5,
            "slack_webhook": "https://hooks.slack.com/services/T0000000/B0000000/" + "a1b2c3d4e5f6g7h8",
            "discord_webhook": "https://discord.com/api/webhooks/123456789/" + "a1b2c3d4e5f6g7h8",
            "private_key": "-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----",
        }
        for label, secret in shapes.items():
            with self.subTest(shape=label):
                output = sanitize_json_value({"Setting": secret})
                self.assertIn(REDACTED, output)

    def test_long_random_string_is_hidden(self):
        random_text = "q8Zr2LmX9aVb4NcT7yHd1KwS5pEf"
        self.assertNotIn(random_text, sanitize_json_value({"Setting": random_text}))

    def test_long_plain_names_stay_visible(self):
        document = {"Topic": "dina_bifast_transfer_transaction", "Project": "dina-proc-transfers"}
        self.assertEqual(json.loads(sanitize_json_value(document)), document)


class ConnectionStringTests(unittest.TestCase):
    def test_password_is_hidden_and_host_stays(self):
        cases = (
            "postgres://admin:%s@db.internal.example.com:5432/app" % SECRET,
            "admin:%s@tcp(db.internal.example.com:3306)/app" % SECRET,
            "Server=db.internal.example.com;User Id=sa;Pwd=%s;" % SECRET,
            "https://db.internal.example.com/v1?token=%s&x=1" % SECRET,
        )
        for text in cases:
            with self.subTest(text=text):
                output = sanitize_json_value({"Setting": text})
                self.assertNotIn(SECRET, output)
                self.assertIn("db.internal.example.com", output)

    def test_password_containing_at_sign_is_fully_hidden(self):
        output = sanitize_json_value({"Setting": "postgres://admin:hun@ter2@db.example.com/app"})
        self.assertNotIn("hun", output)
        self.assertNotIn("ter2", output)
        self.assertIn("db.example.com", output)

    def test_secret_inside_json_text_is_hidden(self):
        nested_text = json.dumps({"password": SECRET, "host": "example.com"})
        output = sanitize_json_value({"Payload": nested_text})
        self.assertNotIn(SECRET, output)
        self.assertIn("example.com", output)


class RemovalTests(unittest.TestCase):
    def test_object_with_ip_url_is_removed_whole(self):
        output = sanitize_json_value({"Service": {"Host": "http://10.0.0.5:8080", "Name": "kept-name"}})
        self.assertNotIn("10.0.0.5", output)
        self.assertNotIn("kept-name", output)

    def test_ip_url_with_login_in_a_list_is_removed(self):
        output = sanitize_json_value({"Hosts": ["http://user:pw@10.1.2.3/x", "https://example.com"]})
        self.assertNotIn("10.1.2.3", output)
        self.assertIn("https://example.com", output)

    def test_removed_top_level_blocks_ignore_letter_case(self):
        for block_name in ("RedisUniv", "Database", "database", "REDISUNIV", "redisUniv"):
            with self.subTest(block_name=block_name):
                output = sanitize_json_value({block_name: {"Name": "block-content"}, "Other": "kept"})
                self.assertNotIn("block-content", output)
                self.assertIn("kept", output)

    def test_top_level_list_is_still_sanitized(self):
        self.assertNotIn(SECRET, sanitize_json_text(json.dumps([{"password": SECRET}])))

    def test_plain_values_stay_visible(self):
        document = {
            "Host": "https://example.com/api",
            "Method": "POST",
            "Url": "/v1/cash",
            "Listen": "0.0.0.0:8080",
        }
        self.assertEqual(json.loads(sanitize_json_value(document)), document)


class EnvFileTests(unittest.TestCase):
    def test_secret_assignments_are_hidden_in_every_form(self):
        lines = (
            f"PASSWORD={SECRET}",
            f"export PASSWORD={SECRET}",
            f"# PASSWORD={SECRET}",
            f"PASSWORD = {SECRET}",
            f'PASSWORD="{SECRET}"',
            f"db.password={SECRET}",
            f"DBPASS={SECRET}",
            f"AUTH_HEADER=Basic {ENCODED_LOGIN}",
        )
        for line in lines:
            with self.subTest(line=line):
                output = sanitize_env_text(line)
                self.assertNotIn(SECRET, output)
                self.assertNotIn(ENCODED_LOGIN, output)

    def test_plain_assignments_comments_and_blank_lines_stay(self):
        text = "APP_NAME=cash\n\n# a note\nENABLED=true\nTOKEN_URL=/oauth/token\nEMPTY_PASSWORD="
        self.assertEqual(sanitize_env_text(text), text)

    def test_multi_line_quoted_values_are_fully_hidden(self):
        for quote in ('"', "'"):
            with self.subTest(quote=quote):
                text = f"KEY={quote}-----BEGIN KEY-----\nline-one\nline-two\n-----END KEY-----{quote}\nNEXT=ok"
                output = sanitize_env_text(text)
                self.assertNotIn("line-one", output)
                self.assertNotIn("line-two", output)
                self.assertIn("NEXT=ok", output)

    def test_windows_line_endings_are_handled(self):
        output = sanitize_env_text(f"PASSWORD={SECRET}\r\nAPP_NAME=cash\r\n")
        self.assertNotIn(SECRET, output)
        self.assertIn("APP_NAME=cash", output)

    def test_lines_that_do_not_parse_are_hidden(self):
        output = sanitize_env_text(f"password: {SECRET}\njust some words")
        self.assertNotIn(SECRET, output)
        self.assertNotIn("just some words", output)

    def test_ip_url_and_removed_blocks_are_dropped(self):
        text = "HOST=http://10.0.0.5:8080\nDATABASE=prod-db\nRedisUniv=cache-host\ndatabase=lowercase-db\nKEEP=yes"
        output = sanitize_env_text(text)
        for hidden in ("10.0.0.5", "prod-db", "cache-host", "lowercase-db"):
            self.assertNotIn(hidden, output)
        self.assertIn("KEEP=yes", output)

    def test_value_with_equals_signs_keeps_plain_parts(self):
        output = sanitize_env_text(f"DATABASE_URL=postgres://u:{SECRET}@db.example.com/app?sslmode=require")
        self.assertNotIn(SECRET, output)
        self.assertIn("sslmode=require", output)


class CommandLineTests(unittest.TestCase):
    def test_invalid_json_fails_without_printing_the_content(self):
        result = run_script_on_bytes(('{"password": "%s",}' % SECRET).encode(), "bad.json")
        self.assertEqual(result.returncode, EXIT_FAILURE)
        self.assertIn(b"error:", result.stderr)
        self.assertNotIn(SECRET.encode(), result.stderr + result.stdout)

    def test_non_text_file_fails_with_error(self):
        result = run_script_on_bytes(b"\xff\xfe\x00\x81\x82", "binary.env")
        self.assertEqual(result.returncode, EXIT_FAILURE)
        self.assertIn(b"error:", result.stderr)

    def test_missing_file_fails_with_error(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), "does-not-exist.json"], capture_output=True
        )
        self.assertEqual(result.returncode, EXIT_FAILURE)
        self.assertIn(b"error:", result.stderr)

    def test_file_with_byte_order_mark_is_read(self):
        content = b"\xef\xbb\xbf" + json.dumps({"password": SECRET, "Host": "example.com"}).encode()
        result = run_script_on_bytes(content, "bom.json")
        self.assertEqual(result.returncode, EXIT_OK)
        self.assertNotIn(SECRET.encode(), result.stdout)
        self.assertIn(b"example.com", result.stdout)

    def test_deeply_nested_json_fails_with_error_not_a_crash(self):
        depth = 5000
        result = run_script_on_bytes(("[" * depth + "]" * depth).encode(), "deep.json")
        self.assertEqual(result.returncode, EXIT_FAILURE)
        self.assertIn(b"error:", result.stderr)
        self.assertNotIn(b"Traceback", result.stderr)

    def test_piped_env_text_is_sanitized(self):
        content = f"DB_PASSWORD={SECRET}\nDB_HOST=example.com\n".encode()
        result = run_script_on_piped_input(content, "--stdin")
        self.assertEqual(result.returncode, EXIT_OK)
        self.assertNotIn(SECRET.encode(), result.stdout)
        self.assertIn(b"DB_HOST=example.com", result.stdout)

    def test_piped_json_text_is_sanitized(self):
        content = b"\xef\xbb\xbf" + json.dumps({"password": SECRET, "Host": "example.com"}).encode()
        result = run_script_on_piped_input(content, "--stdin")
        self.assertEqual(result.returncode, EXIT_OK)
        self.assertNotIn(SECRET.encode(), result.stdout)
        self.assertIn(b"example.com", result.stdout)

    def test_piped_invalid_json_fails_without_printing_the_content(self):
        result = run_script_on_piped_input(('{"password": "%s",}' % SECRET).encode(), "--stdin")
        self.assertEqual(result.returncode, EXIT_FAILURE)
        self.assertNotIn(SECRET.encode(), result.stderr + result.stdout)

    def test_path_and_stdin_together_are_refused(self):
        result = run_script_on_piped_input(b"", "--stdin", "config.json")
        self.assertNotEqual(result.returncode, EXIT_OK)
        self.assertIn(b"not both", result.stderr)

    def test_no_path_and_no_stdin_is_refused(self):
        result = run_script_on_piped_input(b"")
        self.assertNotEqual(result.returncode, EXIT_OK)
        self.assertIn(b"error:", result.stderr)


if __name__ == "__main__":
    unittest.main()
