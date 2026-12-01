"""Guard against `run:` blocks whose failures are masked by a pipeline.

GitHub's implicit shell on Linux is `bash -e {0}` — **no `pipefail`**. So in

    python3 .github/scripts/release.py plan | tee -a "$GITHUB_OUTPUT"

the block's exit status is `tee`'s, which is always 0. A script that crashed
therefore produced a SUCCESSFUL step with no outputs, and every downstream
`release == 'true'` gate silently evaluated false. That is how the Python 3.8
`ImportError` in `release.py` dropped every release from 2026-11-18 (run
44375511939) without anything going red.

The first test is a lint over every workflow: a `run:` block that pipes must
declare `pipefail` itself (or inherit a bash shell that does). The second is a
behavioural proof that the masking is real, so the lint cannot rot into a rule
that guards nothing.

Why not run the workflow? Driving `.github/workflows/release.yaml` needs the
Actions runner, its secrets and a `workflow_dispatch` on `master`, none of which
a unit test can supply. These two checks cover the mechanism instead.
"""

from __future__ import annotations

import pathlib
import re
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[1]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.y*ml"))

# A real command-level pipe. `|` also appears inside quoted jq expressions
# (`select(... | ...)`), regex flags (`re.MULTILINE | re.DOTALL`) and YAML
# folded scalars, so a bare "contains |" would produce false positives.
PIPE_RE = re.compile(
    r"(?<![|])\|(?![|])\s*(?:$|(?:tee|while|until|grep|sed|awk|jq|head|tail|"
    r"sort|uniq|cut|tr|wc|cat|xargs|tee|python3?|bash|sh)\b)",
    re.MULTILINE,
)
PIPEFAIL_RE = re.compile(r"^(?:\s*)set\s+(?:-o\s+pipefail|-euo\s+pipefail|-euxo\s+pipefail)",
                         re.MULTILINE)
SHELL_BASHPIPEFAIL_RE = re.compile(r"shell:\s*bash\b")


def iter_run_blocks(text: str):
    """Yield `(header, body)` for each `run:` key, without a YAML dependency.

    The CI job installs only pytest, so `import yaml` is not an option; the
    workflow files are hand-formatted and regular enough for this.
    """
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        match = re.match(r"^(\s*)(?:-\s+)?run:\s*(.*)$", line)
        if not match:
            index += 1
            continue
        # Column of the `r` in `run:`, so a block body is anything indented deeper.
        key_indent = line.index("run:")
        inline = match.group(2).strip()
        # Find the step's `- name:` line, if any, for a useful message.
        header = ""
        for back in range(index - 1, max(index - 12, -1), -1):
            candidate = lines[back].strip()
            if candidate.startswith(("- name:", "name:")):
                header = candidate
                break
        if inline and inline[0] not in "|>":
            yield header, inline
            index += 1
            continue
        body = []
        index += 1
        while index < len(lines):
            line = lines[index]
            if line.strip() and (len(line) - len(line.lstrip())) <= key_indent:
                break
            body.append(line)
            index += 1
        yield header, "\n".join(body)


def test_every_piping_run_block_declares_pipefail():
    problems = []
    checked = 0
    for workflow in WORKFLOWS:
        text = workflow.read_text(encoding="utf-8")
        workflow_has_bash = bool(SHELL_BASHPIPEFAIL_RE.search(text))
        for header, body in iter_run_blocks(text):
            if not PIPE_RE.search(body):
                continue
            checked += 1
            if PIPEFAIL_RE.search(body) or workflow_has_bash:
                continue
            first = body.strip().splitlines()[0] if body.strip() else "<inline>"
            problems.append(
                f"{workflow.name} {header or ''}: `run:` block pipes without "
                f"`set -o pipefail`, so a failure on the left of the pipe is "
                f"masked. Offending command: {first}"
            )

    assert checked, "the pipe detector found no pipelines at all; it is broken"
    assert not problems, "\n".join(problems)


def test_no_run_block_swallows_failure_with_or_echo():
    """`cmd || echo ...` turns any failure into success — see ci.yaml's pytest."""
    problems = []
    for workflow in WORKFLOWS:
        text = workflow.read_text(encoding="utf-8")
        for header, body in iter_run_blocks(text):
            for line in body.splitlines():
                code = line.split("#", 1)[0]
                if re.search(r"\|\|\s*echo\b", code) and "pytest" in code:
                    problems.append(f"{workflow.name} {header}: {line.strip()}")
    assert not problems, "\n".join(problems)


def test_pipe_without_pipefail_returns_zero(tmp_path):
    """The masking, demonstrated: the same failure is 0 without `pipefail`."""
    output = tmp_path / "github_output"
    command = (
        f"bash -e -c \"sh -c 'echo release=false; exit 1' | tee -a {output}\""
    )
    result = subprocess.run(command, check=False, shell=True, capture_output=True, text=True)
    assert result.returncode == 0, (
        "expected GitHub's default bash (`-e`, no pipefail) to hide the failing "
        f"left-hand command; got {result.returncode}"
    )
    # The output file was still written, which is why the workflow looked fine
    # and simply took the `release=false` path.
    assert "release=false" in output.read_text()


def test_pipefail_makes_the_same_failure_fatal(tmp_path):
    output = tmp_path / "github_output"
    command = (
        "bash -e -c \"set -o pipefail; "
        f"sh -c 'echo release=false; exit 1' | tee -a {output}\""
    )
    result = subprocess.run(command, check=False, shell=True, capture_output=True, text=True)
    assert result.returncode != 0, "pipefail did not propagate the failure"


# --------------------------------------------------------------------------
# The real "Plan the next release" block, executed as the runner would.
# --------------------------------------------------------------------------

PLAN_STEP = "Plan the next release"


def _plan_step_script(tmp_path: pathlib.Path) -> pathlib.Path:
    """Extract the plan step's shell body exactly as GitHub would run it."""
    for workflow in WORKFLOWS:
        text = workflow.read_text(encoding="utf-8")
        for header, body in iter_run_blocks(text):
            if PLAN_STEP in header:
                script = tmp_path / "plan-step.sh"
                script.write_text(body + "\n", encoding="utf-8")
                return script
    raise AssertionError(f"no `{PLAN_STEP}` run block found in .github/workflows")


def _run_plan_step(script: pathlib.Path, output: pathlib.Path, path_prefix: str):
    env = {
        # `path_prefix` may shadow `python3`; the rest is a normal PATH.
        "PATH": f"{path_prefix}:/usr/local/bin:/usr/bin:/bin",
        "GITHUB_OUTPUT": str(output),
        "EXPLICIT_VERSION": "",
        "GITHUB_REPOSITORY": "HolyBitsLLC/ha-lumin-smart-panel",
        "HOME": str(pathlib.Path.home()),
    }
    return subprocess.run(
        ["bash", str(script)],
        cwd=str(ROOT),
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )


def test_plan_step_succeeds_and_emits_outputs(tmp_path):
    """Control: the real block still works, whatever the plan currently says."""
    script = _plan_step_script(tmp_path)
    output = tmp_path / "github_output"
    output.touch()
    result = _run_plan_step(script, output, path_prefix="/usr/bin")
    assert result.returncode == 0, result.stderr
    written = output.read_text()
    assert "release=" in written
    assert "version=" in written


def test_plan_step_fails_when_the_script_fails(tmp_path):
    """Bug 2: a crashing release.py must fail the step, not report success.

    `python3` is shadowed by a shim that reproduces the 3.8 `ImportError`, so
    this asserts the workflow text itself — not merely bash semantics — makes a
    broken planner fatal. It fails if `set -euo pipefail` is removed from the
    block or the plan call is piped into `tee` without capturing the status.
    """
    shim_dir = tmp_path / "shim"
    shim_dir.mkdir()
    shim = shim_dir / "python3"
    shim.write_text(
        "#!/bin/sh\n"
        "echo \"ImportError: cannot import name 'UTC' from 'datetime'\" >&2\n"
        "exit 1\n",
        encoding="utf-8",
    )
    shim.chmod(0o755)

    script = _plan_step_script(tmp_path)
    output = tmp_path / "github_output"
    output.touch()
    result = _run_plan_step(script, output, path_prefix=str(shim_dir))
    assert result.returncode != 0, (
        "the plan step SUCCEEDED with a failing release.py, which is the bug: "
        f"stdout={result.stdout!r} stderr={result.stderr!r}"
    )
    assert "release=" not in output.read_text(), (
        "a failed plan must not write release= (a silent release=false gate)"
    )
