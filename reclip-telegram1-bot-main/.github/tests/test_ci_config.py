"""Validation tests for workflows and Local Bot API compose configuration."""

import json
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_PATH = REPO_ROOT / ".github/workflows/release.yml"
COMPOSE_PATH = REPO_ROOT / "docker-compose.yml"
WORKFLOW_SERVICES = {"reclip", "bot", "dashboard"}


def load_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text())


def test_workflow_and_compose_are_valid_yaml():
    assert isinstance(load_yaml(WORKFLOW_PATH), dict)
    assert isinstance(load_yaml(COMPOSE_PATH), dict)


def test_release_workflow_builds_only_project_images():
    workflow = load_yaml(WORKFLOW_PATH)
    matrix = workflow["jobs"]["build-and-push"]["strategy"]["matrix"]
    assert set(matrix["service"]) == WORKFLOW_SERVICES
    build_step = next(
        step for step in workflow["jobs"]["build-and-push"]["steps"]
        if "context" in (step.get("with") or {})
    )
    assert build_step["with"]["context"] == "./${{ matrix.service }}"


def test_release_workflow_uses_ghcr_version_and_latest_tags():
    workflow = load_yaml(WORKFLOW_PATH)
    build_step = next(
        step for step in workflow["jobs"]["build-and-push"]["steps"]
        if "tags" in (step.get("with") or {})
    )
    tags = build_step["with"]["tags"]
    assert "ghcr.io/" in tags
    assert ":${{ steps.version.outputs.version }}" in tags
    assert ":latest" in tags


def test_release_workflow_skips_prereleases():
    job = load_yaml(WORKFLOW_PATH)["jobs"]["build-and-push"]
    assert "!github.event.release.prerelease" in job["if"]


def test_compose_defines_all_four_runtime_services():
    compose = load_yaml(COMPOSE_PATH)
    assert set(compose["services"]) == {
        "telegram-bot-api", "bot", "reclip", "dashboard"
    }


def test_local_bot_api_image_runs_official_server_in_local_mode_and_is_private():
    compose = load_yaml(COMPOSE_PATH)
    api = compose["services"]["telegram-bot-api"]
    assert api["image"] == "ghcr.io/gramiojs/telegram-bot-api:latest"
    assert api["environment"]["TELEGRAM_LOCAL"] == "1"
    assert "${TELEGRAM_API_ID:?" in api["environment"]["TELEGRAM_API_ID"]
    assert "${TELEGRAM_API_HASH:?" in api["environment"]["TELEGRAM_API_HASH"]
    assert "ports" not in api, "Local Bot API must not be exposed publicly"
    assert "downloads:/downloads" in api["volumes"]


def test_bot_uses_local_bot_api_endpoints_and_local_mode():
    compose = load_yaml(COMPOSE_PATH)
    bot_env = compose["services"]["bot"]["environment"]
    assert bot_env["TELEGRAM_API_BASE_URL"] == "http://telegram-bot-api:8081/bot"
    assert bot_env["TELEGRAM_FILE_BASE_URL"] == "http://telegram-bot-api:8081/file/bot"
    source = (REPO_ROOT / "bot" / "bot.py").read_text()
    assert ".base_url(api_base_url)" in source
    assert ".base_file_url(file_base_url)" in source
    assert ".local_mode(True)" in source


def test_bot_requires_owner_and_bot_token():
    compose = load_yaml(COMPOSE_PATH)
    env = compose["services"]["bot"]["environment"]
    assert "${BOT_TOKEN:?" in env["BOT_TOKEN"]
    assert "${OWNER_ID:?" in env["OWNER_ID"]


def test_same_download_volume_is_mounted_at_same_path():
    compose = load_yaml(COMPOSE_PATH)
    for service in ("reclip", "bot", "dashboard", "telegram-bot-api"):
        mounts = compose["services"][service]["volumes"]
        assert "downloads:/downloads" in mounts, service
    assert "downloads:/downloads:ro" not in compose["services"]["dashboard"]["volumes"]


def test_local_api_has_persistent_data_volume():
    compose = load_yaml(COMPOSE_PATH)
    assert "telegram-bot-api-data" in compose["volumes"]
    assert "telegram-bot-api-data:/var/lib/telegram-bot-api" in compose["services"]["telegram-bot-api"]["volumes"]


def test_env_template_has_local_api_credentials_and_large_upload_limit():
    env = (REPO_ROOT / ".env.example").read_text()
    assert "TELEGRAM_API_ID=" in env
    assert "TELEGRAM_API_HASH=" in env
    assert "TELEGRAM_UPLOAD_MAX_MB=1900" in env


def test_migration_script_logs_out_using_hosted_default_endpoint():
    source = (REPO_ROOT / "bot" / "migrate_to_local.py").read_text()
    assert "Bot(token=token)" in source
    assert "await bot.log_out()" in source
    assert "logged_out is not True" in source


def test_telegram_upload_uses_direct_file_paths_not_chunking():
    source = (REPO_ROOT / "bot" / "telegram_upload.py").read_text()
    assert "document=source" in source
    assert "video=source" in source
    assert "TemporaryDirectory" not in source
    assert "file://" in source


def test_codespaces_devcontainer_forwards_private_dashboard():
    config = json.loads((REPO_ROOT / ".devcontainer/devcontainer.json").read_text())
    assert "ghcr.io/devcontainers/features/docker-in-docker:4" in config["features"]
    assert 8080 in config["forwardPorts"]
    assert config["portsAttributes"]["8080"]["visibility"] == "private"
