"""Every check in plain words, and how to tell its result for one project."""
import re
from dataclasses import dataclass


@dataclass
class Check:
    area: str
    name: str
    rules: tuple      # ids of the findings this check can make
    needs: str        # the kind of file it needs, see kinds()
    looks: str
    why: str
    bad: str
    good: str
    fix: str


CHECKS = [
    # Secrets
    Check("Secrets", "Passwords and keys in files", ("secret",), "always",
          "Reads every line of code, settings, documents, Word files and terminal recordings for passwords, tokens and private keys.",
          "A password in the code is like a house key taped to the front door. Everyone who can see the project can use it.",
          'password = "<the real password>"', 'password = os.environ["DB_PASSWORD"]',
          "Change the password first. Then load it from an environment variable, and remove it from the Git history."),
    Check("Secrets", "Keys in old commits", ("old-secret",), "history",
          "Searches old versions of the project for known token formats.",
          "Git remembers everything. A deleted key can still be read by anyone who has a copy.",
          "Delete the line, commit, and forget about it", "Revoke the key, then clean the history",
          "Revoke the key at the service that made it. Deleting the line is not enough."),
    Check("Secrets", "Settings files in Git", ("env-file",), "git",
          "Looks for .env files that were committed.",
          "These files are made for private settings, so they often hold real passwords.",
          ".env is committed", ".env.example is committed, with empty values",
          "Remove .env from Git, add it to .gitignore, and commit an example file."),

    # Dangerous code
    Check("Dangerous code", "SQL injection", ("py-sql", "js-sql", "java-sql", "php-sql"), "code",
          "Finds database queries that are put together from variables.",
          "A visitor can type SQL into a form and read or delete the whole database.",
          "f\"SELECT * FROM users WHERE name = '{name}'\"", '"SELECT * FROM users WHERE name = ?", (name,)',
          "Put placeholders in the query and pass the values separately."),
    Check("Dangerous code", "Table names from variables", ("py-sql-name",), "py",
          "Finds queries where the table or column name comes from a variable.",
          "It is safe while the program chooses the name, and dangerous when a user can choose it.",
          'f"SELECT * FROM {table}"', "if table not in ALLOWED: raise ValueError",
          "Allow only names from a fixed list."),
    Check("Dangerous code", "Shell commands from variables", ("py-shell", "js-shell"), "pyjs",
          "Finds commands for the operating system that are built from variables.",
          "A value such as \"x; delete everything\" would run as a second command.",
          'os.system("ping " + host)', 'subprocess.run(["ping", host])',
          "Pass the command as a list, without a shell."),
    Check("Dangerous code", "Text that runs as code", ("py-eval", "js-eval"), "pyjs",
          "Finds eval() and exec() used on variables.",
          "If any part of the text comes from a user, they can run anything they want.",
          "eval(user_input)", "json.loads(user_input)",
          "Use a parser, or a fixed list of allowed actions."),
    Check("Dangerous code", "Unsafe file loading", ("py-pickle", "py-yaml"), "py",
          "Finds pickle and unsafe YAML loading.",
          "A harmful file can run code as soon as it is opened.",
          "pickle.load(upload)", "json.load(upload)",
          "Use JSON or yaml.safe_load for files from other people."),
    Check("Dangerous code", "HTML without cleaning", ("js-html",), "js",
          "Finds places where text is put into a web page as raw HTML.",
          "A user can save a script as their name, and it runs for everyone who opens the page.",
          "box.innerHTML = comment", "box.textContent = comment",
          "Use textContent, or clean the HTML first."),
    Check("Dangerous code", "HTTPS checks turned off", ("py-tls", "js-tls"), "pyjs",
          "Finds code that accepts any certificate.",
          "Someone on the same network can read or change the traffic.",
          "requests.get(url, verify=False)", "requests.get(url, timeout=10)",
          "Remove the setting. Install the right certificate if there is an error."),

    # Broken code
    Check("Broken code", "Python files that do not parse", ("py-syntax",), "py",
          "Opens every Python file with Python's own parser. The file is not run.",
          "A file with a syntax error cannot start at all.",
          'text = """never closed', 'text = """closed"""',
          "Open the file at the shown line and fix it."),
    Check("Broken code", "Imports of missing files", ("py-import",), "py",
          "Checks that files imported from the same project are really there.",
          "It may work on the author's computer and fail for everyone else.",
          "from .helpers import total   (no helpers.py)", "helpers.py is committed too",
          "Add the missing file, or remove the import."),
    Check("Broken code", "Unfinished merges", ("conflict",), "always",
          "Looks for the markers that Git leaves when two versions clash.",
          "The file contains two versions at once, so it is broken.",
          "<<<<<<< HEAD", "One clean version of the code",
          "Choose the right version and delete the markers."),
    Check("Broken code", "Paths from one computer", ("my-path",), "always",
          "Looks for folders such as /home/name or C:\\Users\\name in code and settings.",
          "That folder does not exist on other computers.",
          "/home/ravi/project/data.csv", "data/data.csv",
          "Use a path inside the project, or a setting."),

    # Hidden failures
    Check("Hidden failures", "Errors that are ignored", ("py-swallow",), "py",
          "Finds code that catches every error and does nothing.",
          "It is like taking the battery out of a smoke alarm. The problem is still there, but nobody hears it.",
          "except Exception: pass", "except ValueError as err: log.warning(err)",
          "Catch only the error you expect, and log it."),
    Check("Hidden failures", "Requests without a time limit", ("py-timeout",), "py",
          "Finds web requests that can wait forever.",
          "If the other server hangs, this program hangs too.",
          "requests.get(url)", "requests.get(url, timeout=10)",
          "Add a timeout to every request."),
    Check("Hidden failures", "Debug mode", ("py-debug",), "py",
          "Finds debug mode switched on in the code.",
          "Debug pages can show code and settings to visitors.",
          "DEBUG = True", 'DEBUG = os.environ.get("DEBUG") == "1"',
          "Keep it off, and switch it on only with a setting."),
    Check("Hidden failures", "Very long functions", ("py-long",), "py",
          "Finds functions with more than 150 lines.",
          "Long functions are hard to understand and test, so bugs hide there.",
          "One function does ten jobs", "Ten small functions with clear names",
          "Split it into smaller functions when you next change it."),

    # Deployment
    Check("Deployment", "Fixed image versions", ("image-tag",), "docker",
          "Checks that Docker images have an exact version.",
          "\"latest\" changes over time, so two people can run different software.",
          "FROM python:latest", "FROM python:3.13.1",
          "Write the exact version you tested."),
    Check("Deployment", "Containers as root", ("docker-root",), "dockerfile",
          "Checks whether a Dockerfile switches to a normal user.",
          "If someone breaks into the app, root gives them more power.",
          "No USER line", "USER app",
          "Create a normal user, and add a USER line."),
    Check("Deployment", "Containers with full control", ("privileged",), "always",
          "Finds containers in privileged mode.",
          "A break-in to the container becomes a break-in to the whole server.",
          "privileged: true", "Only the one permission that is needed",
          "Remove it, and add only what is needed."),
    Check("Deployment", "Scripts run straight from the internet", ("pipe-shell",), "always",
          "Finds downloads that are run at once.",
          "Nobody checks the script, and its owner can change it at any time.",
          "curl https://site/install.sh | bash", "Download, compare the checksum, then run",
          "Save the file, check it, and then run it."),
    Check("Deployment", "Strangers' code in CI", ("ci-untrusted",), "workflow",
          "Checks GitHub Actions that use code from a stranger's pull request.",
          "A stranger could reach the project's secret keys.",
          "pull_request_target + checkout of the pull request", "on: pull_request",
          "Use the pull_request event for code from other people."),

    # Libraries
    Check("Libraries", "Known security problems", ("known-hole",), "deps",
          "Looks up exact library versions in the public OSV.dev list. Runs only with --deps.",
          "The weakness is public, so attackers know it too.",
          "An old version with a known hole", "The newest fixed version",
          "Read the advisory, update the library, and run the tests."),
    Check("Libraries", "Locked JavaScript versions", ("no-lock",), "node",
          "Checks that a lock file is committed.",
          "Without it, every install can give different versions.",
          "package.json only", "package.json and package-lock.json",
          "Commit the lock file."),
    Check("Libraries", "Exact Python versions", ("loose-req",), "reqs",
          "Looks for libraries in requirements files without an exact version.",
          "A new release can break the project overnight.",
          "requests", "requests==2.32.3",
          "Write exact versions, or use a lock file."),
    Check("Libraries", "Libraries stored in Git", ("deps-in-git",), "git",
          "Looks for folders such as node_modules in Git.",
          "They make the project huge and hide the real changes.",
          "node_modules/ is committed", "node_modules/ is in .gitignore",
          "Remove the folder from Git and ignore it."),

    # Project
    Check("Project", "README", ("no-readme", "thin-readme"), "always",
          "Checks that the main README exists and has real content.",
          "It is the front door. Without it, nobody knows what this is or how to start it.",
          "# MyProject", "What it is, how to start it, how to test it",
          "Write those three parts first."),
    Check("Project", "Automated tests", ("no-tests",), "code",
          "Looks for test files. It does not run them.",
          "Without tests, every change is a guess.",
          "No test files", "Tests for the riskiest feature",
          "Start with one test for the part that would hurt most if it broke."),
    Check("Project", "Automatic checks (CI)", ("no-ci",), "code",
          "Looks for settings that run the tests on every push.",
          "People forget to run tests. A machine does not.",
          "Tests are run by hand, sometimes", "Tests run on every push",
          "Add a small workflow that runs the tests."),
    Check("Project", "Licence", ("no-licence",), "always",
          "Looks for a licence file in the main folder.",
          "Without one, others have no clear right to use a public project. A private company project may not need it.",
          "No LICENSE file", "A LICENSE file that the owner chose",
          "Ask the owner which licence they want."),
    Check("Project", ".gitignore", ("no-gitignore",), "git",
          "Looks for a .gitignore file.",
          "It stops passwords and build files from being committed by accident.",
          "No .gitignore", ".env and build folders are listed",
          "Add one for the language of the project."),
    Check("Project", "Broken links", ("dead-link",), "md",
          "Checks that files linked from Markdown pages exist.",
          "Readers reach a dead end. Sometimes it shows that a file was never added.",
          "[Guide](docs/guide.md)   (no such file)", "The link opens a real file",
          "Add the file, or fix the link."),
    Check("Project", "Very large files", ("big-file",), "git",
          "Finds files over 10 MB in Git.",
          "Everyone has to download them, even after they are deleted.",
          "video.mp4 in Git", "video.mp4 in a release or Git LFS",
          "Move big files out of Git."),
    Check("Project", "Terminal recordings", ("cast-long", "cast-broken"), "cast",
          "Opens every .cast file, and measures its length and pauses.",
          "Nobody watches two hours with long breaks.",
          "One recording of two hours", "One clip of two minutes per topic",
          "Record one short clip per topic, with a clear name."),
]

# What no tool can decide by reading files. (name, how to do it, what a good result looks like)
PERSON = [
    ("Start it from zero", "Follow the README on a clean computer. Write down every step that fails.",
     "It starts without help from the author."),
    ("Run the tests", "Run the project's own test command, and save the output.",
     "All tests pass, and you have the output as proof."),
    ("Try the main feature", "Do the one thing the project is made for, from start to finish.",
     "The result is right, and it is saved correctly."),
    ("Type wrong things", "Send empty fields, very long text, letters instead of numbers, and negative amounts.",
     "You get a clear message. Nothing crashes."),
    ("Check who can see what", "Log in as user A and open the address of something that belongs to user B.",
     "User B's data stays hidden."),
    ("Check access without login", "Log out, then open private pages and endpoints directly.",
     "Every one of them asks you to log in."),
    ("Do it twice at once", "Press the same button twice quickly, or send two requests at the same moment.",
     "The action happens once. Numbers stay right."),
    ("Switch one part off", "Stop the database or the background worker while the app is running.",
     "The user sees a clear message, and the app recovers."),
    ("Try it with a lot of data", "Add thousands of rows and open the slowest page.",
     "The page still opens in a few seconds."),
    ("Restore a backup", "Make a backup, restore it somewhere else, and compare the data.",
     "The data is the same. You know how long it took."),
    ("Check AI and numbers", "Ask where each accuracy number comes from, and run it again on data the model has not seen.",
     "You get the same number, and the data is real."),
    ("Check the promises", "Take each claim in the README or report and look for its proof.",
     "Every claim has a file, a test or a demo behind it."),
]

PROBLEM, LOOK, CLEAR, SKIPPED, NOT_RUN, HIDDEN = (
    "Problem found", "Needs a look", "Nothing found", "Not needed here", "Not run", "Hidden by you")


def kinds(repo, info, wanted=lambda path: True):
    """Which kinds of files the project has, so that a check that had nothing to read is not called clean."""
    exts = {f.ext for f in repo.files if f.kind == "text" and wanted(f.path)}
    paths = [p.lower() for p in repo.all_paths if wanted(p)]

    def named(pattern):
        return any(re.search(pattern, p) for p in paths)

    js = bool(exts & {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte"})
    dockerfile = named(r"(^|/)(dockerfile[^/]*|[^/]*\.dockerfile)$")
    have = {"always": True, "git": bool(repo.tracked), "code": info["code_lines"] > 100, "py": ".py" in exts, "js": js,
            "pyjs": js or ".py" in exts, "dockerfile": dockerfile, "docker": dockerfile or named(r"compose[^/]*\.ya?ml$"),
            "workflow": named(r"^\.github/workflows/"), "node": named(r"(^|/)package\.json$"),
            "reqs": named(r"(^|/)requirements[^/]*\.txt$"), "md": ".md" in exts, "cast": named(r"\.cast$")}
    return sorted(k for k, v in have.items() if v)


def results(data):
    """[(check, result, findings)] for one review."""
    out = []
    for check in CHECKS:
        found = [f for f in data["findings"] if f["rule"] in check.rules]
        if any(f["status"] == "CONFIRMED" for f in found):
            result = PROBLEM
        elif found:
            result = LOOK
        elif set(check.rules) & set(data["hidden_rules"]):
            result = HIDDEN
        elif check.needs == "deps" and "no libraries" in data["kinds"]:
            result = SKIPPED
        elif check.needs in ("history", "deps"):
            result = CLEAR if check.needs in data["kinds"] else NOT_RUN
        else:
            result = CLEAR if check.needs in data["kinds"] else SKIPPED
        out.append((check, result, found))
    return out
