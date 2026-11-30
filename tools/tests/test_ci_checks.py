# SPDX-License-Identifier: AGPL-3.0-or-later
from pathlib import Path

import changes
import check_workflows
import pr_form
import pytest
import translations

SHA = "0123456789abcdef0123456789abcdef01234567"
GOOD = f"""on: pull_request
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@{SHA}
"""


def workflow_problems(tmp_path: Path, text: str) -> list[str]:
    (tmp_path / ".github/workflows").mkdir(parents=True)
    (tmp_path / ".github/third-party-actions.txt").write_text(f"actions/checkout@{SHA}\n")
    path = tmp_path / ".github/workflows/ci.yml"
    path.write_text(text, encoding="utf-8")
    return check_workflows.problems_in(path, tmp_path, check_workflows.listed_pins(tmp_path), True)


@pytest.mark.req("NFR-SEC-030")
def test_a_pinned_listed_action_with_read_only_permissions_passes(tmp_path: Path) -> None:
    assert workflow_problems(tmp_path, GOOD) == []


@pytest.mark.req("NFR-SEC-030")
def test_an_action_pinned_by_tag_is_refused(tmp_path: Path) -> None:
    problems = workflow_problems(tmp_path, GOOD.replace(f"@{SHA}", "@v5"))
    assert problems == [
        ".github/workflows/ci.yml: action actions/checkout@v5 is not pinned by commit hash"
    ]


@pytest.mark.req("NFR-MNT-004")
def test_write_permissions_by_default_and_fork_targets_are_refused(tmp_path: Path) -> None:
    text = GOOD.replace("on: pull_request", "on: pull_request_target").replace(
        "contents: read", "contents: write"
    )
    assert workflow_problems(tmp_path, text) == [
        ".github/workflows/ci.yml: top-level permissions must be exactly `contents: read`",
        ".github/workflows/ci.yml: pull_request_target runs fork code with secrets",
    ]


@pytest.mark.req("NFR-MNT-004")
def test_a_self_hosted_job_open_to_forks_is_refused(tmp_path: Path) -> None:
    text = GOOD.replace("ubuntu-24.04", "[self-hosted, datalab-gpu]")
    assert workflow_problems(tmp_path, text) == [
        ".github/workflows/ci.yml: a self-hosted job must not run pull requests from forks"
    ]


@pytest.mark.req("NFR-MNT-004")
def test_the_pull_request_form_needs_a_work_package_reasons_and_sign_off() -> None:
    body = "Delivers nothing.\n- [x] Done\n- [ ] Coverage\n- [ ] Screens: not applicable, no UI\n"
    commits = ["feat: a\n\nSigned-off-by: A Person <a@example.org>", "fix: b\n"]
    assert pr_form.problems(body, commits) == [
        "the description cites no work package (WP-…)",
        "unticked checklist line without 'not applicable' and a reason: Coverage",
        "commit without Signed-off-by: fix: b",
    ]
    assert pr_form.problems("WP-M1-02\n- [ ] Coverage: not applicable, no code", commits[:1]) == []


@pytest.mark.req("NFR-MNT-004")
def test_a_documentation_only_change_runs_no_code_job() -> None:
    assert changes.classify(["docs/a.md", "README.md"]) == {
        "docs": True,
        "code": False,
        "requirements": False,
        "query": False,
        "sandbox": False,
    }
    # Markdown outside docs/ and the root is an input of code jobs (fixtures, templates).
    assert changes.classify(["tools/tests/fixtures/spec/docs/page.md"])["code"] is True
    # Requirements and the backlog feed the requirement coverage report.
    assert changes.classify(["docs/07-roadmap/backlog.md"])["requirements"] is True
    assert changes.classify(["docs/a.md", "services/query/x.py"])["code"] is True
    assert changes.classify(["services/query/x.py"])["query"] is True


@pytest.mark.req("NFR-SEC-020")
def test_the_sandbox_escape_suite_runs_for_the_sandbox_paths_only() -> None:
    for path in (
        "services/launcher/datalab_launcher/templates.py",
        "services/common/datalab_common/server.py",
        "services/api/datalab_api/__main__.py",
        "services/api/datalab_api/sandbox_api/listener.py",
        "images/sandbox-base/Dockerfile",
        "deploy/compose/compose.yaml",
        "tests/security/sandbox_probes.py",
        ".github/workflows/nightly.yml",
    ):
        assert changes.classify([path])["sandbox"] is True, path
    for path in ("services/query/x.py", "docs/02-architecture/sandbox.md", "packages/ui/a.ts"):
        assert changes.classify([path])["sandbox"] is False, path


@pytest.mark.req("NFR-MNT-004")
def test_translation_files_must_have_the_same_keys(tmp_path: Path) -> None:
    folder = tmp_path / "apps/web/src/i18n"
    folder.mkdir(parents=True)
    (folder / "en.json").write_text('{"home": {"title": "Home", "empty": "Nothing"}}')
    (folder / "fr.json").write_text('{"home": {"title": "Accueil"}}')
    assert translations.main(["translations.py", str(tmp_path)]) == 1


def _web(tmp_path: Path, catalogue: str, source: str) -> Path:
    folder = tmp_path / "apps/web/src/i18n"
    folder.mkdir(parents=True)
    (folder / "en.json").write_text(catalogue)
    (folder / "fr.json").write_text(catalogue)
    (tmp_path / "apps/web/src/Screen.tsx").write_text(source)
    return tmp_path


@pytest.mark.req("NFR-USE-004")
def test_translation_keys_must_be_used_and_exist(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _web(
        tmp_path,
        '{"home": {"title": "Home", "empty": "Nothing", '
        '"count": {"one": "{count} item", "other": "{count} items"}}}',
        'export const a = t("home.title") + t("home.count", { count: 2 }) + t("home.missing");\n',
    )
    assert translations.main(["translations.py", str(root)]) == 1
    output = capsys.readouterr().out
    assert "unused key home.empty" in output
    assert "Screen.tsx:1: unknown translation key home.missing" in output
    assert "home.count" not in output


@pytest.mark.req("NFR-USE-004")
def test_translation_files_in_use_pass(tmp_path: Path) -> None:
    root = _web(
        tmp_path,
        '{"home": {"title": "Home", '
        '"count": {"one": "{count} item", "many": "x", "other": "{count} items"}}}',
        'const a = t("home.title");\nconst b = t(\n  "home.count", { count: 1 });\n',
    )
    assert translations.main(["translations.py", str(root)]) == 0


@pytest.mark.req("NFR-USE-004")
def test_plural_forms_are_plural_rules_categories(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _web(tmp_path, '{"n": {"one": "a", "lots": "b", "other": "c"}}', 't("n")')
    assert translations.main(["translations.py", str(root)]) == 1
    assert "unknown plural forms lots" in capsys.readouterr().out


@pytest.mark.req("NFR-MNT-004")
def test_every_required_check_is_a_job_of_the_pull_request_workflow() -> None:
    root = Path(__file__).resolve().parents[2]
    assert check_workflows.required_check_problems(root) == []
    assert check_workflows.main(["check_workflows.py", str(root)]) == 0


@pytest.mark.req("NFR-MNT-004")
def test_a_skipped_test_needs_an_issue_reference_in_three_languages() -> None:
    import skipped_tests

    fixture = Path(__file__).parent / "fixtures" / "skipped"
    assert skipped_tests.problems(fixture) == [
        "crates/dl-demo/src/lib.rs:3: skipped test without an issue reference (#123)",
        "packages/demo/tests/skips.test.ts:2: skipped test without an issue reference (#123)",
        "packages/demo/tests/skips.test.ts:4: skipped test without an issue reference (#123)",
        "packages/demo/tests/skips.test.ts:5: skipped test without an issue reference (#123)",
        "services/demo/tests/test_skips.py:7: skipped test without an issue reference (#123)",
        "services/demo/tests/test_skips.py:18: skipped test without an issue reference (#123)",
        "services/demo/tests/test_skips.py:21: skipped test without an issue reference (#123)",
    ]
    assert skipped_tests.problems(Path(__file__).resolve().parents[2]) == []
