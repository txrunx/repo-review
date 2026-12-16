# Repo Review

Give it any project. It tells you what is wrong, what is missing, and what to say on the call, and it shows the file and line for each code problem.

You need Python 3.10 or newer, and Git. There is nothing else to install.

## Run a review

On Windows, double-click `review.cmd`, paste the link, and press Enter. Both PDF files open by themselves.

Or open a terminal in this folder and run:

```powershell
.\review.cmd https://github.com/owner/project
```

A folder on your computer works too:

```powershell
.\review.cmd C:\work\project
```

On Mac or Linux, use `python3 review.py` instead of `.\review.cmd`.

Every review makes two PDF files in `reviews\<project>`:

- `review.pdf`: the result, what to say on the call, a list of what has to be fixed, and the proof for each finding.
- `checks-explained.pdf`: every check in plain words, its result for this project, an example, and how to fix it. It ends with the checks that a person must do by hand.

The PDF files are made with Edge or Chrome. Without one of them, open `report.html`.

## Run it in VS Code

1. Open this folder in VS Code.
2. Press **Ctrl+Shift+B**.
3. Paste the link and press Enter.

## Make it deeper with Claude

The command finds problems that follow a pattern. It cannot judge whether the product makes sense, or whether a permission check is missing. Claude can.

Install the skill once, so that it works from any folder:

```powershell
.\review.cmd install-skill
```

Then start a new Claude Code session and type:

```text
/crack-review https://github.com/owner/project
```

`/crack-review` is typed in Claude, not in PowerShell. To start it from a terminal, for example in VS Code, install Claude Code for the terminal once:

```powershell
winget install Anthropic.ClaudeCode
```

Open a new terminal in this folder. Then run:

```powershell
.\crack-review.cmd https://github.com/owner/project
```

If you move this folder, install the skill again.

Claude reads the code and lists what it found. The tool then checks each claim against the real files. It rejects a claim when the quoted code is not in the file, or when something "missing" is actually there.

It also makes a third PDF, `codebase-explained.pdf`. It explains the whole project in chapters: what it is for, how people use it, how the parts work together, the path of one click through the code, how to start it, and how to explain it on a call. The tool refuses to make this PDF when a code example or folder in it is not in the project.

This proves that the code exists. It does not prove that Claude understood it correctly, so open the important ones yourself.

## What it checks

| Area | Examples |
| --- | --- |
| Secrets | Tokens, keys and passwords in code, documents, Word files, terminal recordings and old commits |
| Dangerous code | SQL injection, shell commands built from variables, `eval`, HTTPS checks turned off |
| Broken code | Python that does not parse, imports of files that are missing, unfinished merges |
| Hidden failures | Errors that are silently ignored, web requests that can wait forever |
| Deployment | Images without a fixed version, containers with too much power |
| Project | README, licence, tests, CI, locked versions, dead links, huge files |
| Recordings | `.cast` files that are broken, too long or full of pauses |
| Libraries | Known security problems, only with `--deps` |

Python gets the most exact checks, because the tool uses Python's own parser. JavaScript, TypeScript, Java, Kotlin, C# and PHP get a smaller set of pattern checks. Other languages get the secret, deployment and project checks.

## How to read a finding

- **Confirmed**: the files prove it.
- **Needs a person to check**: the pattern is there, but it may be fine. Open the line and decide.

Hide a false alarm by putting its id in `reviews\<project>\ignore.txt`, one per line:

```text
a1b2c3d4e5  # test data, not a real password
```

## More commands

Report only some folders. Use this when someone copied a big open-source project and added their own work:

```powershell
.\review.cmd https://github.com/owner/project --only "their-folder,another-folder"
```

Check library versions for known security problems:

```powershell
.\review.cmd https://github.com/owner/project --deps
```

See what was fixed. Save the first review in its own folder, then compare:

```powershell
.\review.cmd C:\work\project --out before
.\review.cmd C:\work\project --out after
.\review.cmd compare before\project after\project
```

See which PDF files are ready, and open them:

```powershell
python review.py done reviews\owner-project
```

Run the tool's own tests:

```powershell
python -m unittest discover tests
```

## Privacy

- The normal review runs on your computer and sends no code anywhere. It only contacts the Git server to copy the project.
- `--deps` sends library names and versions to [OSV.dev](https://osv.dev), not code.
- `/crack-review` lets Claude read the code. **Ask your company before using it on private code.**
- The tool never runs the project it reviews. Secrets it recognises are hidden in reports.
- Reports stay in `reviews`, which Git ignores. If you use `--out`, keep that folder out of Git too.

## Limits

It does not start the project, run its tests, or read PDF files. A clean report does not mean that a project is safe.

## Credit

The idea of reviewing a project area by area comes from [Crack Any Codebase with AI](https://github.com/zachary62/Crack-Any-Codebase-with-AI). That project has no licence, so this tool contains none of its code or prompts.
