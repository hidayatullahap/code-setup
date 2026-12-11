import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_PATH = Path(__file__).parent / "set-config-keys.py"
REDACTED = "<REDACTED>"
SECRET = "hunter2-plain"
EXIT_OK = 0
EXIT_FAILURE = 1


def run_script(*arguments):
    return subprocess.run(
        [sys.executable, str(SCRIPT_PATH), *[str(argument) for argument in arguments]], capture_output=True
    )


class ConfigFolderTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def write_file(self, name, content):
        path = Path(self.folder.name) / name
        path.write_bytes(content)
        return path

    def assert_no_secret_shown(self, result):
        self.assertNotIn(SECRET.encode(), result.stdout + result.stderr)


class SetEnvTests(ConfigFolderTest):
    def test_blank_keys_are_added_and_line_endings_stay(self):
        path = self.write_file("dev.env", b"HOST=example.com\r\n")
        result = run_script("set", path, "FIRST_KEY=", "SECOND_KEY=")
        self.assertEqual(result.returncode, EXIT_OK)
        self.assertEqual(path.read_bytes(), b"HOST=example.com\r\nFIRST_KEY=\r\nSECOND_KEY=\r\n")
        self.assertIn(b"FIRST_KEY added = (empty)", result.stdout)

    def test_existing_secret_is_replaced_and_report_hides_both_values(self):
        path = self.write_file("dev.env", f"export DB_PASSWORD={SECRET}\n".encode())
        result = run_script("set", path, "DB_PASSWORD=new-secret-value")
        self.assertEqual(result.returncode, EXIT_OK)
        self.assertEqual(path.read_bytes(), b"export DB_PASSWORD=new-secret-value\n")
        self.assertIn(f"DB_PASSWORD replaced = {REDACTED} (was {REDACTED})".encode(), result.stdout)
        self.assert_no_secret_shown(result)

    def test_same_value_is_reported_unchanged_and_file_is_not_rewritten(self):
        path = self.write_file("dev.env", b"HOST=example.com")
        result = run_script("set", path, "HOST=example.com")
        self.assertEqual(result.returncode, EXIT_OK)
        self.assertIn(b"HOST unchanged = example.com", result.stdout)
        self.assertEqual(path.read_bytes(), b"HOST=example.com")

    def test_commented_key_does_not_count_as_present(self):
        path = self.write_file("dev.env", b"# HOST=old\n")
        run_script("set", path, "HOST=new")
        self.assertEqual(path.read_bytes(), b"# HOST=old\nHOST=new\n")

    def test_repeated_key_in_file_is_refused_and_nothing_is_written(self):
        content = b"HOST=a\nHOST=b\n"
        path = self.write_file("dev.env", content)
        result = run_script("set", path, "OTHER=x", "HOST=c")
        self.assertEqual(result.returncode, EXIT_FAILURE)
        self.assertIn(b"Nothing was written", result.stderr)
        self.assertEqual(path.read_bytes(), content)

    def test_multi_line_value_is_refused(self):
        content = b'KEY="line one\nline two"\n'
        path = self.write_file("dev.env", content)
        result = run_script("set", path, "KEY=x")
        self.assertEqual(result.returncode, EXIT_FAILURE)
        self.assertEqual(path.read_bytes(), content)

    def test_target_that_is_not_a_config_file_is_refused(self):
        path = self.write_file("notes.txt", b"")
        result = run_script("set", path, "KEY=x")
        self.assertEqual(result.returncode, EXIT_FAILURE)


class SetJsonTests(ConfigFolderTest):
    def test_nested_key_is_created_and_format_stays(self):
        path = self.write_file("dev.json", b'\xef\xbb\xbf{\r\n    "Host": "example.com"\r\n}\r\n')
        result = run_script("set", path, "PubSub.Topic=job-status", "PubSub.Retries=3")
        self.assertEqual(result.returncode, EXIT_OK)
        expected = {"Host": "example.com", "PubSub": {"Topic": "job-status", "Retries": 3}}
        written = path.read_bytes()
        self.assertTrue(written.startswith(b"\xef\xbb\xbf{\r\n    \"Host\""))
        self.assertTrue(written.endswith(b"}\r\n"))
        self.assertEqual(json.loads(written.decode("utf-8-sig")), expected)

    def test_writing_inside_a_text_value_is_refused(self):
        content = b'{"Host": "example.com"}'
        path = self.write_file("dev.json", content)
        result = run_script("set", path, "Host.Name=x")
        self.assertEqual(result.returncode, EXIT_FAILURE)
        self.assertEqual(path.read_bytes(), content)


class CopyTests(ConfigFolderTest):
    def test_secret_is_copied_without_being_shown(self):
        source = self.write_file("stg.env", f'DB_PASSWORD="{SECRET}"\nDB_HOST=example.com\n'.encode())
        target = self.write_file("dev.json", b'{\n  "Database": {}\n}\n')
        result = run_script("copy", source, target, "DB_PASSWORD:Db.Password", "DB_HOST:Db.Host")
        self.assertEqual(result.returncode, EXIT_OK)
        self.assertEqual(json.loads(target.read_bytes())["Db"], {"Password": SECRET, "Host": "example.com"})
        self.assertIn(f"Db.Password added = {REDACTED}".encode(), result.stdout)
        self.assertIn(b"Db.Host added = example.com", result.stdout)
        self.assert_no_secret_shown(result)

    def test_json_value_is_copied_to_env_under_new_name(self):
        source = self.write_file("stg.json", json.dumps({"Api": {"Token": SECRET}}).encode())
        target = self.write_file("dev.env", b"")
        result = run_script("copy", source, target, "Api.Token:API_TOKEN")
        self.assertEqual(result.returncode, EXIT_OK)
        self.assertEqual(target.read_bytes(), f"API_TOKEN={SECRET}\n".encode())
        self.assert_no_secret_shown(result)

    def test_copy_that_would_show_a_hidden_value_is_refused(self):
        source = self.write_file("stg.env", f"DB_PASSWORD={SECRET}\n".encode())
        content = b"HOST=example.com\n"
        target = self.write_file("dev.env", content)
        result = run_script("copy", source, target, "DB_PASSWORD:NOTE")
        self.assertEqual(result.returncode, EXIT_FAILURE)
        self.assertEqual(target.read_bytes(), content)
        self.assert_no_secret_shown(result)

    def test_missing_source_key_is_refused_and_nothing_is_written(self):
        source = self.write_file("stg.env", b"HOST=example.com\n")
        content = b"PORT=80\n"
        target = self.write_file("dev.env", content)
        result = run_script("copy", source, target, "HOST", "MISSING_KEY")
        self.assertEqual(result.returncode, EXIT_FAILURE)
        self.assertEqual(target.read_bytes(), content)


if __name__ == "__main__":
    unittest.main()
