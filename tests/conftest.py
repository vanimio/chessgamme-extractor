import pytest

from chessvod import games
from tests import fakevod


@pytest.fixture(scope="session")
def vod(tmp_path_factory):
    path = tmp_path_factory.mktemp("vod") / "stream.mp4"
    truth = fakevod.make(path)
    return path, truth


@pytest.fixture(scope="session")
def scanned(vod):
    path, _ = vod
    return games.scan(str(path))
