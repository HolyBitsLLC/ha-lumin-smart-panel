"""Regression tests for `.github/scripts/release.py`.

These guard two things that CI could not see before 2026-11-30:

1. **Interpreter compatibility.** The release job runs on the self-hosted
   runner, whose only Python is 3.8 (`/usr/lib/python3.8`). `release.py` used
   `from datetime import UTC, datetime`, which is Python 3.11+, so the module
   raised `ImportError` at import time on EVERY run — both `plan` and `apply`.
   This suite runs on a modern Python, so it cannot reproduce the ImportError
   directly; instead it asserts the offending construct cannot come back, at
   the AST level (source text is full of prose that names the bad import).
2. **Release classification.** The version bump is what decides whether a
   release happens at all, so the pre-1.0 rules are pinned against the repo's
   own `release-please-config.json` rather than retyped here.

Nothing in this module imports Home Assistant, and everything is stdlib-only, so
it stays green in the CI job that installs just pytest.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
RELEASE_SCRIPT = ROOT / ".github" / "scripts" / "release.py"

# Names that only exist in a newer stdlib than the runner's 3.8. `UTC` is the
# one that actually broke the pipeline; the rest are the obvious neighbours a
# future edit could reach for, and they cost nothing to pin.
BANNED_MODULES = {
    "graphlib",  # 3.9
    "tomllib",  # 3.11
    "zoneinfo",  # 3.9
}
BANNED_IMPORTED_NAMES = {
    "Self",  # typing.Self, 3.11
    "TypeAlias",  # typing.TypeAlias, 3.10
    "UTC",  # datetime.UTC, 3.11 — the bug
}
BANNED_ATTRIBUTES = {
    "removeprefix",  # str.removeprefix, 3.9
    "removesuffix",  # str.removesuffix, 3.9
    "file_digest",  # hashlib.file_digest, 3.11
    "cache",  # functools.cache, 3.9 (only checked on `functools`)
    "to_thread",  # asyncio.to_thread, 3.9 (only checked on `asyncio`)
}


def _load_release():
    """Import release.py by path; it is a script, not an installed module."""
    spec = importlib.util.spec_from_file_location("release_script", RELEASE_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _tree() -> ast.Module:
    return ast.parse(RELEASE_SCRIPT.read_text(encoding="utf-8"))


def test_module_imports_cleanly():
    """The 3.8 ImportError surfaced at import time; a plain import covers it."""
    module = _load_release()
    assert callable(module.main)


def test_source_parses_as_python_38_syntax():
    """Reject syntax newer than 3.8 (`match`, walrus-adjacent additions, ...)."""
    ast.parse(RELEASE_SCRIPT.read_text(encoding="utf-8"), feature_version=(3, 8))


def test_no_post_38_imports():
    for node in ast.walk(_tree()):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] not in BANNED_MODULES, (
                    f"{RELEASE_SCRIPT.name} imports {alias.name}, which does not "
                    "exist on the release runner's Python 3.8"
                )
        elif isinstance(node, ast.ImportFrom):
            assert (node.module or "").split(".")[0] not in BANNED_MODULES
            for alias in node.names:
                assert alias.name not in BANNED_IMPORTED_NAMES, (
                    f"{RELEASE_SCRIPT.name} imports {alias.name!r} from "
                    f"{node.module!r}; that name is newer than Python 3.8. "
                    "Use `from datetime import datetime, timezone` and "
                    "`datetime.now(timezone.utc)` instead."
                )


def test_no_post_38_attribute_calls():
    for node in ast.walk(_tree()):
        if not isinstance(node, ast.Attribute):
            continue
        assert node.attr != "UTC", (
            "`datetime.UTC` is Python 3.11+; this module must import "
            "`timezone` and use `timezone.utc`"
        )
        if node.attr in {"cache", "to_thread"}:
            owner = node.value
            allowed = "functools" if node.attr == "cache" else "asyncio"
            assert not (isinstance(owner, ast.Name) and owner.id == allowed), (
                f"{allowed}.{node.attr} is newer than Python 3.8"
            )
        elif node.attr in BANNED_ATTRIBUTES:
            raise AssertionError(
                f"`.{node.attr}` is newer than the runner's Python 3.8"
            )


def test_utc_now_uses_timezone_utc():
    """Positive half of the fix: the changelog date must be timezone-aware."""
    calls = [
        node
        for node in ast.walk(_tree())
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "now"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "datetime"
    ]
    assert calls, "release.py no longer calls datetime.now(); update this test"
    for call in calls:
        assert call.args, "datetime.now() must be given an explicit timezone"
        argument = call.args[0]
        assert (
            isinstance(argument, ast.Attribute)
            and argument.attr == "utc"
            and isinstance(argument.value, ast.Name)
            and argument.value.id == "timezone"
        ), "use datetime.now(timezone.utc): `datetime.now(UTC)` does not run on 3.8"


# --------------------------------------------------------------------------
# Release classification, pinned to a real, currently-due release.
# --------------------------------------------------------------------------


def _synthetic_records(*subjects: str) -> list[str]:
    """Build `git log --format=%H%x1f%s%x1f%b%x1e` records without a repo.

    Synthetic rather than `git log v0.1.2..master` so the expectation does not
    start failing merely because more commits landed on master.
    """
    records = []
    for index, subject in enumerate(subjects):
        sha = f"{index:040x}"
        records.append(f"{sha}\x1f{subject}\x1f\n")
    return records


def _package_config() -> dict:
    config = json.loads((ROOT / "release-please-config.json").read_text())
    return config["packages"]["."]


def test_v0_1_2_plus_the_18_merge_plans_0_1_3():
    """`v0.1.2..master` is exactly one `fix:` commit (#18) -> 0.1.3, patch.

    This is a real expectation: the release is currently owed, so if the
    classification rules or the interpreter fix regress, this is the test that
    says so. `(#18)` in the subject must also be split into `pr`, not keep.
    """
    release = _load_release()
    commits = release.parse_commits(
        _synthetic_records(
            "fix(release): release via a version PR, no protection bypass (#18)"
        )
    )

    assert len(commits) == 1
    commit = commits[0]
    assert commit["type"] == "fix"
    assert commit["scope"] == "release"
    assert commit["breaking"] is False
    assert commit["pr"] == 18
    assert commit["desc"] == "release via a version PR, no protection bypass"

    previous = release.parse_version("0.1.2")
    assert release.is_release_worthy(commits) is True
    assert release.next_version(previous, commits, _package_config()) == (0, 1, 3)
    assert release.release_reason(commits) == "1 fix"


def test_pre_1_0_bump_rules_match_the_merged_config():
    """feat -> PATCH and breaking -> MINOR while pre-1.0 with both flags set.

    The intuitive "feat bumps minor" is wrong for this repo: the config has
    `bump-minor-pre-major` and `bump-patch-for-minor-pre-major` both true, and
    while the major is 0 that turns a feature into a patch bump.
    """
    release = _load_release()
    package = _package_config()
    assert package["bump-minor-pre-major"] is True
    assert package["bump-patch-for-minor-pre-major"] is True

    feature = release.parse_commits(_synthetic_records("feat(panel): add a sensor"))
    assert release.next_version((0, 1, 2), feature, package) == (0, 1, 3)

    breaking = release.parse_commits(
        _synthetic_records("feat(panel)!: drop the legacy endpoint")
    )
    assert breaking[0]["breaking"] is True
    assert release.next_version((0, 1, 2), breaking, package) == (0, 2, 0)

    # Past 1.0 the flags no longer apply: feat is a minor bump again.
    assert release.next_version((1, 2, 3), feature, package) == (1, 3, 0)


def test_only_release_types_cut_a_release():
    """docs/chore/ci/style/refactor/test/build must not release on their own."""
    release = _load_release()
    package = _package_config()
    for kind in ("docs", "chore", "ci", "style", "refactor", "test", "build"):
        commits = release.parse_commits(_synthetic_records(f"{kind}: tweak"))
        assert release.is_release_worthy(commits) is False, kind
        assert release.next_version((0, 1, 2), commits, package) == (0, 1, 3)

    for kind in ("feat", "fix", "perf", "deps", "revert"):
        commits = release.parse_commits(_synthetic_records(f"{kind}: change"))
        assert release.is_release_worthy(commits) is True, kind
