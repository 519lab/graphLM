"""The suite never sees the developer's own graphlm settings (see conftest)."""

import os

import pytest

from graphlm.config import _user_config_path


@pytest.fixture(scope="module")
def exported_config(tmp_path_factory):
    # Module scope runs before conftest's per-test fixture, like a real shell export.
    config = tmp_path_factory.mktemp("xdg")
    with pytest.MonkeyPatch.context() as mp:
        mp.delenv("GRAPHLM_MODEL", raising=False)
        mp.setenv("GRAPHLM_API_KEY", "exported")
        mp.setenv("TYPESAFE_API_KEY", "exported")
        mp.setenv("XDG_CONFIG_HOME", str(config))
        yield config
        # The per-test fixture has been torn down by now, so the "shell" is back
        # as it was: a key one test loads must not reach the next.
        assert "GRAPHLM_MODEL" not in os.environ
        assert os.environ["GRAPHLM_API_KEY"] == "exported"


def test_suite_hides_exported_keys_and_user_config(exported_config):
    assert "GRAPHLM_API_KEY" not in os.environ
    assert "TYPESAFE_API_KEY" not in os.environ
    assert exported_config not in _user_config_path().parents
    assert not _user_config_path().exists()
    os.environ["GRAPHLM_MODEL"] = "loaded-by-a-test"  # as load_dotenv would
