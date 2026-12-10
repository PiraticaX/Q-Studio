from qstudio_api.knowledge.content import load
from qstudio_api.knowledge.index import sync


def test_missing_bundle_preserves_live_index(tmp_path):
    class ExistingDatabase:
        def tx(self):
            raise AssertionError("Invalid content must never change the live index")

    result = sync(ExistingDatabase(), bundle=load(tmp_path / "missing"), force=True)
    assert result["outcome"] == "failed"
    assert result["errors"]
    assert result["deactivated"] == 0
