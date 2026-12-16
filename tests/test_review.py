"""Run with: python -m unittest discover tests

The planted secrets are fake and are put together from pieces, so that this file does not look like a leak.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from reviewer import chapters, checks, pdf, project, report, rules, verify  # noqa: E402
from reviewer.files import Repo  # noqa: E402

TOKEN = "gh" + "p_" + "a1B2c3D4e5" * 4
KEY_HEAD = "-----BEGIN " + "PRIVATE KEY-----"
PASSWORD = "Winter" + "-Rain-2291"


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "repo")
        os.mkdir(self.root)

    def write(self, path, text):
        full = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)

    def scan(self, **files):
        for path, text in files.items():
            self.write(path, text)
        repo = Repo(self.root)
        info = project.profile(repo)
        return [f.finish() for f in [*rules.run(repo), *project.run(repo, info)]]

    def rules_for(self, path, text):
        return {f.rule for f in self.scan(**{path: text}) if f.path == path}

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                        "-C", self.root, *args], check=True, capture_output=True)


class FindsRealProblems(Case):
    def test_token(self):
        self.assertIn("secret", self.rules_for("a.txt", f"token {TOKEN}"))

    def test_private_key_with_body(self):
        self.assertIn("secret", self.rules_for("a.pem", KEY_HEAD + "\n" + "Qm9vZ2xl" * 8))

    def test_password_in_code(self):
        self.assertIn("secret", self.rules_for("a.py", f'db_password = "{PASSWORD}"'))

    def test_password_in_html(self):
        self.assertIn("secret", self.rules_for("a.html", f"<td>Password</td><td>{PASSWORD}</td>"))

    def test_password_in_remote_address(self):
        self.assertIn("secret", self.rules_for("a.yml", "url: postgres://app:" + PASSWORD + "@db.company.com/x"))

    def test_sql_value(self):
        self.assertIn("py-sql", self.rules_for("a.py", "db.execute(f\"SELECT * FROM users WHERE name = '{name}'\")"))

    def test_sql_joined_with_plus(self):
        self.assertIn("py-sql", self.rules_for("a.py", "db.execute(\"SELECT * FROM users WHERE id = \" + uid)"))

    def test_shell(self):
        self.assertIn("py-shell", self.rules_for("a.py", "import subprocess\nsubprocess.run('ls ' + x, shell=True)"))

    def test_missing_module(self):
        self.assertIn("py-import", self.rules_for("pkg/a.py", "from .helpers import thing"))

    def test_hidden_error(self):
        self.assertIn("py-swallow", self.rules_for("a.py", "try:\n    x()\nexcept Exception:\n    pass"))

    def test_floating_image(self):
        self.assertIn("image-tag", self.rules_for("docker-compose.yml", "services:\n  a:\n    image: app:${TAG:-stable}"))

    def test_dead_link(self):
        self.assertIn("dead-link", self.rules_for("README.md", "[guide](docs/guide.md)"))

    def test_javascript_sql(self):
        self.assertIn("js-sql", self.rules_for("a.js", "db.query(`SELECT * FROM t WHERE id = ${id}`)"))


class StaysQuiet(Case):
    def test_placeholders(self):
        text = 'password = "your-password-1"\napi_key = "${API_KEY}"\nsecret = os.environ["SECRET_1"]'
        self.assertNotIn("secret", self.rules_for("a.py", text))

    def test_example_key_header(self):
        self.assertNotIn("secret", self.rules_for("a.yml", f"#key: '{KEY_HEAD}aaa'"))

    def test_safe_yaml_loader(self):
        self.assertFalse(self.rules_for("a.py", "import yaml\nyaml.load(f, yaml.BaseLoader)"))

    def test_image_built_here(self):
        self.assertNotIn("image-tag", self.rules_for("docker-compose.yml", "services:\n  a:\n    image: mine\n    build: ."))

    def test_library_version(self):
        self.assertNotIn("secret", self.rules_for("a.json", '{"keyvault-secrets": "^4.11.2"}'))

    def test_local_demo_login(self):
        self.assertNotIn("secret", self.rules_for("a.md", "postgres://demo:demo1234@localhost/demo"))

    def test_code_words_inside_comments_and_text(self):
        self.assertFalse(self.rules_for("a.py", '# eval(x)\nnote = "never call eval(x) or os.system(y)"'))

    def test_safe_sql(self):
        self.assertFalse(self.rules_for("a.py", 'db.execute("SELECT * FROM users WHERE id = ?", (uid,))'))

    def test_table_name_is_only_low(self):
        found = self.scan(**{"a.py": 'db.execute(f"DROP TABLE {name}")'})
        self.assertEqual(["Low"], [f.level for f in found if f.path == "a.py"])

    def test_existing_module(self):
        self.write("pkg/helpers.py", "")
        self.assertNotIn("py-import", self.rules_for("pkg/a.py", "from .helpers import thing"))

    def test_links_in_code_blocks(self):
        self.assertNotIn("dead-link", self.rules_for("README.md", "```\n[x](nothing.md)\n```"))


class Safety(Case):
    def test_secret_never_reaches_the_report(self):
        files = {"a.py": f'password = "{PASSWORD}"', "b.md": f"token {TOKEN} and {TOKEN}", "c.html": f"<b>Password</b> {PASSWORD}"}
        found = [f.as_dict() for f in self.scan(**files)]
        data = {"name": "x", "commit": "", "date": "", "profile": project.profile(Repo(self.root)) | {"good": []},
                "findings": found, "rejected": [], "limits": [], "skipped": [], "kinds": ["always"], "hidden_rules": []}
        for text in (report.markdown(data), report.webpage(data), pdf.review(data), pdf.explained(data), json.dumps(data)):
            self.assertNotIn(PASSWORD, text)
            self.assertNotIn(TOKEN, text)

    def test_project_text_cannot_become_html(self):
        found = [f.as_dict() for f in self.scan(**{"a.js": "eval(x) // <script>alert(1)</script>"})]
        data = {"name": "x", "commit": "", "date": "", "profile": project.profile(Repo(self.root)) | {"good": []},
                "findings": found, "rejected": [], "limits": [], "skipped": [], "kinds": ["always"], "hidden_rules": []}
        for text in (report.webpage(data), pdf.review(data), pdf.explained(data)):
            self.assertNotIn("<script>", text)

    def test_committed_build_folder_is_read(self):
        self.write("build/models.py", "x = 1")
        self.assertNotIn("build/models.py", Repo(self.root).by_path)
        subprocess.run(["git", "init", "-q", self.root], check=True)
        subprocess.run(["git", "-C", self.root, "add", "-A"], check=True)
        self.assertIn("build/models.py", Repo(self.root).by_path)

    def test_private_untracked_files_are_left_alone(self):
        self.git("init", "-q")
        self.write("a.txt", "x")
        self.git("add", ".")
        self.git("commit", "-qm", "one")
        self.write("private.txt", "y")
        self.assertEqual(["a.txt"], Repo(self.root).all_paths)


class History(Case):
    def test_deleted_token_is_found(self):
        self.git("init", "-q")
        for text in (TOKEN, "clean"):
            self.write("a.txt", text)
            self.git("add", ".")
            self.git("commit", "-qm", "change")
        repo = Repo(self.root)
        found = list(project.history(repo, project.current_tokens(repo)))
        self.assertEqual(["old-secret"], [f.rule for f in found])
        self.assertNotIn(TOKEN, found[0].evidence)


class Recordings(Case):
    def cast(self, events):
        return "\n".join(json.dumps(r) for r in [{"version": 2, "width": 80, "height": 24}, *events])

    def test_secret_split_over_events(self):
        self.write("a.cast", self.cast([[1, "o", "token " + TOKEN[:9]], [2, "o", TOKEN[9:] + "\r\n"]]))
        self.assertIn("secret", {f.rule for f in self.scan()})

    def test_long_pause(self):
        self.write("a.cast", self.cast([[1, "o", "a"], [500, "o", "b"]]))
        self.assertIn("cast-long", {f.rule for f in self.scan()})

    def test_broken_recording(self):
        self.write("a.cast", "hello")
        self.assertIn("cast-broken", {f.rule for f in self.scan()})


class AiClaims(Case):
    def judge(self, **claim):
        self.write("app.py", "import os\n\ndef pay(order):\n    return charge(order.total)\n")
        base = {"title": "t", "level": "High", "why": "w", "fix": "f"}
        return verify.judge(Repo(self.root), {**base, **claim})

    def test_real_quote_is_accepted(self):
        self.assertIsNotNone(self.judge(file="app.py", line=4, quote="return charge(order.total)")[0])

    def test_wrong_line_is_corrected(self):
        self.assertEqual(4, self.judge(file="app.py", line=90, quote="return charge(order.total)")[0].line)

    def test_invented_code_is_rejected(self):
        self.assertIsNone(self.judge(file="app.py", line=4, quote="return refund(order.total)")[0])

    def test_invented_file_is_rejected(self):
        self.assertIsNone(self.judge(file="nope.py", line=1, quote="import os and more")[0])

    def test_wrong_missing_claim_is_rejected(self):
        self.assertIsNone(self.judge(absent_text=["charge"])[0])

    def test_right_missing_claim_is_accepted(self):
        self.assertIsNotNone(self.judge(absent_text=["rate limit", "ratelimit"])[0])


    def test_missing_file_claims(self):
        self.assertIsNotNone(self.judge(absent_file="plugin.py")[0])
        self.assertIsNone(self.judge(absent_file="app.py")[0])


class Chapters(Case):
    def check(self, block):
        self.write("src/app.py", "def start():\n    return open_shop()\n")
        self.book = {"about": "A shop.", "chapters": [{"title": "Start", "blocks": [block]}]}
        return chapters.check(Repo(self.root), self.book)

    def code(self, quote, line=2):
        return {"code": {"file": "src/app.py", "line": line, "quote": quote, "explain": "It starts."}}

    def test_real_code_is_accepted_and_line_corrected(self):
        self.assertEqual([], self.check(self.code("return open_shop()", 1)))
        self.assertEqual(2, self.book["chapters"][0]["blocks"][0]["code"]["line"])

    def test_invented_code_is_rejected(self):
        self.assertIn("not in src/app.py", self.check(self.code("return close_shop()"))[0])

    def test_invented_folder_is_rejected(self):
        self.assertIn("lib", self.check({"files": [["src/", "code"], ["lib/", "nothing"]]})[0])

    def test_uneven_table_is_rejected(self):
        self.assertTrue(self.check({"table": {"head": ["a", "b"], "rows": [["1"]]}}))

    def test_password_and_html_are_not_shown(self):
        text = chapters.draw("code", {"file": "a<b", "line": 1, "quote": f'password = "{PASSWORD}"', "explain": "<script>"})
        self.assertNotIn(PASSWORD, text)
        self.assertNotIn("<script>", text)


class Explained(Case):
    def result(self, name, **data):
        base = {"findings": [], "hidden_rules": [], "kinds": ["always"]}
        return next(r for c, r, _ in checks.results({**base, **data}) if c.name == name)

    def test_every_rule_is_explained(self):
        import re
        explained = {r for c in checks.CHECKS for r in c.rules}
        used = {r[0] for r in rules.LINE_RULES}
        for name in ("rules.py", "project.py"):
            with open(os.path.join(HERE, "reviewer", name), encoding="utf-8") as fh:
                used |= set(re.findall(r'(?:Finding\(|make\(f, |missing\()"([a-z-]+)"', fh.read()))
        self.assertEqual(used, explained)

    def test_check_without_files_is_not_called_clean(self):
        self.assertEqual(checks.SKIPPED, self.result("Debug mode"))
        self.assertEqual(checks.CLEAR, self.result("Debug mode", kinds=["py"]))

    def test_only_chosen_folders_count(self):
        self.write("mine/a.py", "x = 1")
        self.write("copied/Dockerfile", "FROM a:1")
        repo = Repo(self.root)
        info = project.profile(repo)
        self.assertIn("dockerfile", checks.kinds(repo, info))
        self.assertNotIn("dockerfile", checks.kinds(repo, info, lambda path: path.startswith("mine/")))

    def test_check_that_did_not_run_says_so(self):
        self.assertEqual(checks.NOT_RUN, self.result("Known security problems"))

    def test_found_and_hidden(self):
        found = [{"rule": "py-debug", "status": "CHECK"}]
        self.assertEqual(checks.LOOK, self.result("Debug mode", findings=found))
        found[0]["status"] = "CONFIRMED"
        self.assertEqual(checks.PROBLEM, self.result("Debug mode", findings=found))
        self.assertEqual(checks.HIDDEN, self.result("Debug mode", kinds=["py"], hidden_rules=["py-debug"]))


class WholeRun(Case):
    def test_only_chosen_folder(self):
        self.write("mine/a.py", 'password = "%s"' % PASSWORD)
        self.write("copied/b.py", 'password = "%s"' % PASSWORD)
        out = os.path.join(self.tmp.name, "out")
        subprocess.run([sys.executable, os.path.join(HERE, "review.py"), self.root, "--out", out, "--only", "mine"],
                       check=True, capture_output=True)
        with open(os.path.join(out, "repo", "findings.json"), encoding="utf-8") as fh:
            paths = {f["path"] for f in json.load(fh)["findings"]}
        self.assertIn("mine/a.py", paths)
        self.assertNotIn("copied/b.py", paths)

    def test_done_shows_ready_and_missing(self):
        self.write("review.pdf", "%PDF %%EOF")
        shown = subprocess.run([sys.executable, os.path.join(HERE, "review.py"), "done", self.root, "--no-open"],
                               check=True, capture_output=True, text=True, encoding="utf-8").stdout
        self.assertIn("1 of 3", shown)
        self.assertRegex(shown, r"\[READY\] +review.pdf")
        self.assertRegex(shown, r"\[MISSING\] +codebase-explained.pdf")

    def test_install_skill(self):
        subprocess.run([sys.executable, os.path.join(HERE, "review.py"), "install-skill", "--to", self.tmp.name],
                       check=True, capture_output=True)
        with open(os.path.join(self.tmp.name, "crack-review", "SKILL.md"), encoding="utf-8") as fh:
            self.assertIn(f"tool folder: `{HERE}`", fh.read())

    def test_scan_then_compare(self):
        self.write("a.py", 'password = "%s"' % PASSWORD)
        out = [os.path.join(self.tmp.name, n) for n in ("one", "two")]
        def run(*args):
            done = subprocess.run([sys.executable, os.path.join(HERE, "review.py"), *args], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(0, done.returncode, done.stderr)
            return done.stdout
        run(self.root, "--out", out[0])
        self.write("a.py", "import os\npassword = os.environ['P']")
        run(self.root, "--out", out[1])
        text = run("compare", os.path.join(out[0], "repo"), os.path.join(out[1], "repo"))
        self.assertIn("Fixed: 1", text)


if __name__ == "__main__":
    unittest.main()
