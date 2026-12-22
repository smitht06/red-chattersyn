"""scripts/windows_signing.py and the Windows leg's SignPath signing in build.yml."""

import ast
import importlib.util
import sys
from pathlib import Path

import pytest
import windows_signing
from windows_signing import SETTINGS, file_version, signature_problem, signing_state, version_resource

ROOT = Path(__file__).resolve().parent.parent


def _strings(text: str) -> dict[str, str]:
    """The StringStruct name → value pairs of a version resource."""
    tree = ast.parse(text, mode="eval")
    pairs = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "StringStruct":
            name, value = (arg.value for arg in node.args)
            pairs[name] = value
    return pairs


def _filevers(text: str) -> tuple:
    tree = ast.parse(text, mode="eval")
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == "filevers":
            return ast.literal_eval(node.value)
    raise AssertionError("no filevers")


def test_file_properties_WSP_1():
    """WSP-1: the properties a 0.10.23 build's chattersyn.exe shows."""
    text = version_resource("0.10.23")
    assert _strings(text) == {
        "CompanyName": "RedCyberDragon", "FileDescription": "ChatterSyn", "ProductName": "ChatterSyn",
        "LegalCopyright": "Copyright (c) 2026, RedCyberDragon", "ProductVersion": "0.10.23",
        "FileVersion": "0.10.23.0", "OriginalFilename": "chattersyn.exe", "InternalName": "chattersyn"}
    assert _filevers(text) == (0, 10, 23, 0)


def test_release_candidate_WSP_2():
    """WSP-2: an rc keeps its full product version and a numeric file version."""
    text = version_resource("0.10.23rc1")
    assert _strings(text)["ProductVersion"] == "0.10.23rc1"
    assert _strings(text)["FileVersion"] == "0.10.23.0"
    assert _filevers(text) == (0, 10, 23, 0)


@pytest.mark.parametrize(("version", "expected"), [
    ("1.0", (1, 0, 0, 0)), ("0.10.23.dev4", (0, 10, 23, 0)), ("2.1.3.post1", (2, 1, 3, 0))])
def test_file_version_forms(version, expected):
    """The first three numbers, padded with zeros, then .0."""
    assert file_version(version) == expected


def test_resource_parses():
    """PyInstaller reads the text as a version resource (skipped without the build group)."""
    if sys.platform != "win32" or importlib.util.find_spec("PyInstaller") is None:
        pytest.skip("PyInstaller reads version resources only on Windows")
    from PyInstaller.utils.win32 import versioninfo
    info = eval(version_resource("0.10.23"), vars(versioninfo))  # noqa: S307 — PyInstaller's own format
    assert info.ffi.fileVersionMS == (0 << 16) | 10


def test_spec_passes_the_version_on_windows():
    """chattersyn.spec writes the resource on Windows only and gives it to EXE."""
    spec = (ROOT / "chattersyn.spec").read_text(encoding="utf-8")
    assert 'if sys.platform == "win32":' in spec
    assert "version_resource(VERSION)" in spec
    assert "version=VERSION_FILE" in spec


# -- The SignPath settings check (check-config). -------------------------------------------


ALL_SET = {"SIGNPATH_API_TOKEN": "tok", "SIGNPATH_ORGANIZATION_ID": "org",
           "SIGNPATH_PROJECT_SLUG": "chattersyn", "SIGNPATH_SIGNING_POLICY_SLUG": "release-signing"}


def _check_config(monkeypatch, tmp_path, env):
    output = tmp_path / "github_output"
    output.write_text("", encoding="utf-8")
    for name in SETTINGS:
        monkeypatch.setenv(name, env.get(name, ""))
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    code = windows_signing.main(["check-config"])
    return code, output.read_text(encoding="utf-8")


def test_nothing_set_WSP_6(monkeypatch, tmp_path, capsys):
    """WSP-6: none of the four set: unsigned, with the notice, and the tag goes on."""
    assert signing_state({name: "" for name in SETTINGS}) == ("off", list(SETTINGS))
    code, output = _check_config(monkeypatch, tmp_path, {})
    assert code == 0
    assert output == "sign=false\n"
    assert capsys.readouterr().out == "::notice title=Windows signing::unsigned (SignPath not set up)\n"


def test_partly_set_WSP_7(monkeypatch, tmp_path, capsys):
    """WSP-7: some but not all set: the Windows leg fails, naming the missing ones."""
    env = {"SIGNPATH_API_TOKEN": "tok", "SIGNPATH_ORGANIZATION_ID": "org"}
    assert signing_state(env) == ("partial", ["SIGNPATH_PROJECT_SLUG", "SIGNPATH_SIGNING_POLICY_SLUG"])
    code, output = _check_config(monkeypatch, tmp_path, env)
    assert code == 1
    assert output == ""
    out = capsys.readouterr().out
    assert out.startswith("::error title=Windows signing::")
    assert "SIGNPATH_PROJECT_SLUG" in out and "SIGNPATH_SIGNING_POLICY_SLUG" in out


def test_all_set(monkeypatch, tmp_path, capsys):
    """All four set: signing turns on, without a notice yet."""
    assert signing_state(ALL_SET) == ("on", [])
    code, output = _check_config(monkeypatch, tmp_path, ALL_SET)
    assert (code, output, capsys.readouterr().out) == (0, "sign=true\n", "")


def test_empty_counts_as_unset():
    """An unset repository variable reaches the step as "": it counts as missing."""
    assert signing_state({**ALL_SET, "SIGNPATH_PROJECT_SLUG": ""}) == ("partial", ["SIGNPATH_PROJECT_SLUG"])
    assert signing_state({k: v for k, v in ALL_SET.items() if k != "SIGNPATH_API_TOKEN"})[0] == "partial"


# -- The signature check (check-signature). -------------------------------------------------


SIGNPATH_SUBJECT = "CN=SignPath Foundation, O=SignPath Foundation, L=Lewes, S=Delaware, C=US"


def test_valid_signature_WSP_11(capsys):
    """WSP-11: Valid and signed by SignPath Foundation: the notice, and the leg goes on."""
    assert signature_problem("Valid", SIGNPATH_SUBJECT) is None
    assert windows_signing.main(["check-signature", "--status", "Valid", "--subject", SIGNPATH_SUBJECT]) == 0
    assert capsys.readouterr().out == "::notice title=Windows signing::signed by SignPath Foundation\n"


@pytest.mark.parametrize(("status", "subject", "named"), [
    ("NotSigned", SIGNPATH_SUBJECT, "NotSigned"),
    ("HashMismatch", SIGNPATH_SUBJECT, "HashMismatch"),
    ("UnknownError", SIGNPATH_SUBJECT, "UnknownError"),
    ("Valid", "CN=SignPath Foundation Ltd, O=SignPath Foundation", "SignPath Foundation Ltd"),
    ("Valid", "CN=Someone Else, O=SignPath Foundation", "Someone Else"),
    ("Valid", "", "no signer"),
])
def test_bad_signature_WSP_12(status, subject, named, capsys):
    """WSP-12: any other status or signer fails the leg and names what was found."""
    problem = signature_problem(status, subject)
    assert problem is not None and named in problem
    assert windows_signing.main(["check-signature", "--status", status, "--subject", subject]) == 1
    out = capsys.readouterr().out
    assert out.startswith("::error title=Windows signing::") and named in out


def test_cn_anywhere_in_the_subject():
    """The common name counts wherever it sits, and a quoted comma doesn't split it."""
    assert signature_problem("Valid", 'O="SignPath, Inc", CN=SignPath Foundation, C=US') is None


# -- Only chattersyn.exe changes around signing (hash-tree, same-tree). --------------------


def test_only_the_exe_changes_WSP_4(tmp_path, capsys):
    """WSP-4: after signing, every file but chattersyn.exe matches its copy from before."""
    folder = tmp_path / "chattersyn"
    (folder / "sub").mkdir(parents=True)
    (folder / "chattersyn.exe").write_bytes(b"unsigned")
    (folder / "a.dll").write_bytes(b"a")
    (folder / "sub" / "b.pyd").write_bytes(b"b")
    hashes = tmp_path / "hashes.json"
    assert windows_signing.main(["hash-tree", str(folder), "--out", str(hashes)]) == 0
    assert set(windows_signing.tree_hashes(folder)) == {"a.dll", "sub/b.pyd"}

    (folder / "chattersyn.exe").write_bytes(b"signed")
    assert windows_signing.main(["same-tree", str(folder), str(hashes)]) == 0

    (folder / "a.dll").write_bytes(b"changed")
    assert windows_signing.main(["same-tree", str(folder), str(hashes)]) == 1
    assert "a.dll" in capsys.readouterr().out
    (folder / "a.dll").write_bytes(b"a")

    (folder / "c.dll").write_bytes(b"c")
    assert windows_signing.main(["same-tree", str(folder), str(hashes)]) == 1
    assert "c.dll" in capsys.readouterr().out
    (folder / "c.dll").unlink()

    (folder / "sub" / "b.pyd").unlink()
    assert windows_signing.main(["same-tree", str(folder), str(hashes)]) == 1
    out = capsys.readouterr().out
    assert out.startswith("::error title=Windows signing::") and "sub/b.pyd" in out


# -- The Windows leg of .github/workflows/build.yml. -------------------------------------

WIN_TAG = "runner.os == 'Windows' && github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')"
SIGN = "steps.signpath.outputs.sign == 'true'"
ACTION = "uses: signpath/github-action-submit-signing-request@"
UNSIGNED_UPLOAD = "dist/chattersyn/chattersyn.exe"


def _build_steps() -> list[str]:
    from test_appstore_workflow import _jobs, _steps

    return _steps(_jobs()["build"])


def _signing_steps() -> list[str]:
    """The five SignPath steps, in workflow order."""
    steps = _build_steps()
    start = next(i for i, s in enumerate(steps) if s.startswith("name: SignPath settings\n"))
    end = next(i for i, s in enumerate(steps) if s.startswith("name: Use the signed exe\n"))
    return steps[start:end + 1]


def _step(prefix: str) -> str:
    [step] = [s for s in _build_steps() if s.startswith(prefix)]
    return step


def _position(prefix: str) -> int:
    return next(i for i, s in enumerate(_build_steps()) if s.startswith(prefix))


def test_signing_steps_only_on_pushed_tags_WSP_5():
    from test_appstore_workflow import _step_if

    settings, *rest = _signing_steps()
    assert len(rest) == 4
    assert _step_if(settings) == WIN_TAG
    for step in rest:
        assert _step_if(step) == f"{WIN_TAG} && {SIGN}", step.splitlines()[0]


def test_signing_order_WSP_3():
    upload = next(i for i, s in enumerate(_build_steps())
                  if s.startswith("uses: actions/upload-artifact") and UNSIGNED_UPLOAD in s)
    order = [
        _position("name: Smoke test (12s --demo"),
        _position("name: SignPath settings\n"),
        _position("name: Hash the unsigned files\n"),
        upload,
        _position(ACTION),
        _position("name: Use the signed exe\n"),
        _position("name: Package (Windows)\n"),
    ]
    assert order == sorted(order) and len(set(order)) == len(order)
    assert "id: signpath\n" in _step("name: SignPath settings\n")
    assert "id: unsigned-exe\n" in _build_steps()[upload]


def test_action_inputs_WSP_8():
    action = _step(ACTION)
    for line in (
        "organization-id: ${{ vars.SIGNPATH_ORGANIZATION_ID }}",
        "project-slug: ${{ vars.SIGNPATH_PROJECT_SLUG }}",
        "signing-policy-slug: ${{ vars.SIGNPATH_SIGNING_POLICY_SLUG }}",
        "api-token: ${{ secrets.SIGNPATH_API_TOKEN }}",
        "github-artifact-id: ${{ steps.unsigned-exe.outputs.artifact-id }}",
        'wait-for-completion: "true"',
        'wait-for-completion-timeout-in-seconds: "3600"',
        "output-artifact-directory: signed",
    ):
        assert f"          {line}\n" in action, line


def test_settings_step_reads_all_four():
    settings = _step("name: SignPath settings\n")
    assert "windows_signing.py check-config" in settings
    assert "SIGNPATH_API_TOKEN: ${{ secrets.SIGNPATH_API_TOKEN }}" in settings
    for name in ("SIGNPATH_ORGANIZATION_ID", "SIGNPATH_PROJECT_SLUG", "SIGNPATH_SIGNING_POLICY_SLUG"):
        assert f"{name}: ${{{{ vars.{name} }}}}" in settings, name


def test_pinned_action_WSP_21():
    import re

    assert re.match(r"uses: signpath/github-action-submit-signing-request@[0-9a-f]{40} # v3\.3\n",
                    _step(ACTION))


def test_unapproved_fails_the_release_WSP_9():
    from test_appstore_workflow import _job_header, _jobs

    for step in _signing_steps():
        assert "continue-on-error" not in step
    jobs = _jobs()
    assert "needs: [build, flatpak]" in _job_header(jobs["release"])
    for name in ("apt-repo", "homebrew"):
        assert "release" in _job_header(jobs[name]).split("needs:", 1)[1].splitlines()[0], name


def test_rerun_signs_again_WSP_10():
    action = _step(ACTION)
    assert "signing-request-id" not in action
    assert "wait-for-completion" in action


def test_use_signed_exe_step():
    step = _step("name: Use the signed exe\n")
    guard = step.index("test -f signed/chattersyn.exe")
    copy = step.index("cp signed/chattersyn.exe dist/chattersyn/chattersyn.exe")
    same = step.index("windows_signing.py same-tree dist/chattersyn")
    check = step.index("windows_signing.py check-signature")
    assert guard < copy < same < check
    assert "Get-AuthenticodeSignature" in step
    assert ".Status" in step and ".SignerCertificate.Subject" in step
    assert "windows_signing.py hash-tree dist/chattersyn" in _step("name: Hash the unsigned files\n")


def test_build_job_reads_actions():
    from test_appstore_workflow import _job_header, _jobs

    header = _job_header(_jobs()["build"])
    assert "    permissions:\n      contents: read\n      actions: read\n" in header + "\n"


def test_release_never_attaches_the_unsigned_exe():
    """The release job downloads every artifact; it attaches only the release files, so
    the unsigned chattersyn.exe (artifact chattersyn-exe-unsigned) is never published."""
    import fnmatch

    from test_appstore_workflow import _jobs, _steps

    [gh_release] = [s for s in _steps(_jobs()["release"]) if s.startswith("uses: softprops/action-gh-release")]
    files = gh_release.split("files: |\n", 1)[1].split("\n          #", 1)[0]
    patterns = [line.strip() for line in files.splitlines() if line.strip()]
    assert patterns == ["artifacts/chattersyn-*", "artifacts/ChatterSyn.dmg"]
    for name in ("chattersyn.exe", "chattersyn-0.10.23-windows-x86_64.zip", "ChatterSyn.dmg",
                 "chattersyn-0.10.23-linux-x86_64.flatpak"):
        matched = any(fnmatch.fnmatch(f"artifacts/{name}", p) for p in patterns)
        assert matched == (name != "chattersyn.exe"), name


def test_rerun_can_upload_the_unsigned_exe_again_WSP_10():
    upload = next(s for s in _build_steps() if s.startswith("uses: actions/upload-artifact") and UNSIGNED_UPLOAD in s)
    assert "          overwrite: true\n" in upload


@pytest.mark.parametrize("status, subject", [("Valid\r\n", SIGNPATH_SUBJECT + "\r\n"), (" Valid ", SIGNPATH_SUBJECT)])
def test_pwsh_line_endings_are_ignored(status, subject, capsys):
    assert signature_problem(status, subject) is None
    assert windows_signing.main(["check-signature", "--status", status, "--subject", subject]) == 0
