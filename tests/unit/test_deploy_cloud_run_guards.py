"""Regression tests for Cloud Run deployment preflight guards."""

import os
import stat
import subprocess  # nosec B404 -- executes the deployment script under test.
from pathlib import Path

import pytest

REPOSITORY_ROOT = Path(__file__).parents[2]
DEPLOY_SCRIPT = REPOSITORY_ROOT / "deployment" / "deploy_cloud_run.sh"


@pytest.fixture
def command_stubs(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """Provide commands that record any build or Cloud Run invocation."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    call_log = tmp_path / "command-calls.log"

    for command in ("make", "gcloud"):
        stub = bin_dir / command
        stub.write_text(
            "#!/usr/bin/env bash\n"
            f'printf "{command} %s\\n" "$*" >> "${{COMMAND_CALL_LOG}}"\n'
            "exit 99\n"
        )
        stub.chmod(0o755)

    environment = os.environ | {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "COMMAND_CALL_LOG": str(call_log),
        "PROJECT_ID": "test-project",
        "VITE_FIREBASE_API_KEY": "test-firebase-key",
        "EMAIL_PROVIDER": "resend",
        "RESEND_FROM_EMAIL": "deployments@example.com",
        "AUTH_DISABLED": "false",
    }
    return call_log, environment


@pytest.mark.parametrize(
    ("overrides", "error"),
    [
        (
            {"AUTH_DISABLED": "true"},
            "Cloud Run deployments require AUTH_DISABLED=false.",
        ),
        (
            {"VITE_FIREBASE_API_KEY": ""},
            "VITE_FIREBASE_API_KEY is required for real Identity Platform sign-in.",
        ),
        (
            {"EMAIL_PROVIDER": "console"},
            "EMAIL_PROVIDER must be resend or sendgrid for Cloud Run.",
        ),
    ],
    ids=("auth-disabled", "missing-firebase-api-key", "console-email-provider"),
)
def test_production_guards_exit_before_build_or_cloud_mutation(
    command_stubs: tuple[Path, dict[str, str]], overrides: dict[str, str], error: str
) -> None:
    """Invalid production settings must fail before invoking make or gcloud."""
    call_log, environment = command_stubs
    result = subprocess.run(
        [str(DEPLOY_SCRIPT)],
        cwd=REPOSITORY_ROOT,
        env=environment | overrides,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 1
    assert error in result.stderr
    assert not call_log.exists() or call_log.read_text() == ""


def test_deploy_script_remains_executable() -> None:
    """The documented direct invocation requires an executable deployment script."""
    assert DEPLOY_SCRIPT.stat().st_mode & stat.S_IXUSR
