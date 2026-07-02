from pathlib import Path
from unittest.mock import Mock, patch

from monitor.config import update_env_values
from monitor.setup import setup_jellyfin


def test_update_env_values_preserves_existing_keys_and_updates_jellyfin_values(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "JELLYFIN_REFRESH_MS=5000\n"
        "JELLYFIN_URL=http://old:8096\n"
        "JELLYFIN_API_KEY=old-key\n",
        encoding="utf-8",
    )

    update_env_values(env_file, {
        "JELLYFIN_URL": "http://new:8096",
        "JELLYFIN_API_KEY": "new-key",
    })

    content = env_file.read_text(encoding="utf-8")
    assert "JELLYFIN_REFRESH_MS=5000" in content
    assert "JELLYFIN_URL=http://new:8096" in content
    assert "JELLYFIN_API_KEY=new-key" in content


def test_setup_jellyfin_validates_saves_and_updates_runtime(tmp_path):
    response = Mock()
    response.json.return_value = {"ServerName": "Media", "Version": "10.10.0"}
    response.raise_for_status.return_value = None
    session = Mock()
    session.get.return_value = response
    env_file = tmp_path / ".env"

    with patch("monitor.config.apply_runtime_settings") as apply_runtime:
        result = setup_jellyfin(" http://server:8096/ ", " secret ", env_file=env_file, http=session)

    session.get.assert_called_once_with(
        "http://server:8096/System/Info",
        headers={"X-Emby-Token": "secret"},
        timeout=5,
    )
    apply_runtime.assert_called_once_with(jellyfin_url="http://server:8096", api_key="secret")
    assert result == {"ok": True, "serverName": "Media", "version": "10.10.0"}
    assert "JELLYFIN_URL=http://server:8096" in env_file.read_text(encoding="utf-8")
    assert "JELLYFIN_API_KEY=secret" in env_file.read_text(encoding="utf-8")
