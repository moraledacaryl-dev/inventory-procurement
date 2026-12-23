"""Guard the production release and Actions certification contract.

Only reads repository files. Never executes a native deploy or touches live data.
"""
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
WORKFLOWS=(
    "ci.yml", "browser-acceptance.yml", "resilience-assurance.yml",
    "deployment-validation.yml", "native-deployment-validation.yml",
    "visual-certification.yml",
)


def test_required_release_checks_keep_main_push_and_pr_triggers():
    for name in WORKFLOWS:
        text=(ROOT / ".github" / "workflows" / name).read_text()
        assert "  push:" in text, name
        assert "    branches: [main]" in text, name
        assert "  pull_request:" in text, name
        assert "  group: ${{ github.workflow }}-${{ github.event_name }}-${{ github.ref }}" in text, name
        assert "  cancel-in-progress: ${{ github.event_name == 'pull_request' }}" in text, name
        # Main runs cannot be cancelled by a newer main commit, because every
        # exact-SHA source release requires five independently green push gates.
        assert "github.ref != 'refs/heads/main'" not in text, name


def test_native_installer_preserves_previous_assets_until_staged_build_verified():
    script=(ROOT / "deploy" / "install-native.sh").read_text()
    assert "trap cleanup_frontend_stage EXIT" in script
    assert 'local original_status=$?' in script
    assert 'exit "$original_status"' in script
    assert 'git -C "$APP_DIR" archive --format=tar HEAD frontend' in script
    assert 'rm -rf "$APP_DIR/frontend/node_modules"' not in script
    assert script.index('INVENTORY BACKUP VERIFIED') < script.index('prepare-native-runtime-access.py')
    assert script.index("sudo -u hiddenoasis .venv/bin/python -c") < script.index('npm ci --include=dev')
    assert script.index('INVENTORY FRONTEND BUILD VERIFIED') < script.index('systemctl stop hiddenoasis-inventory-frontend.service')
    assert script.index('INVENTORY FRONTEND BUILD VERIFIED') < script.index('mv -- "$frontend_stage/frontend/$entry"')
    assert script.index('verify-frontend-assets.py" https://inventory.hiddenoasis.app/login') < script.index('INVENTORY DEPLOYMENT GATE: PASS')
    assert "deploy/**" in (ROOT / ".github" / "workflows" / "visual-certification.yml").read_text()
