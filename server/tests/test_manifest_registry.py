import json

from app.core.container import container
from app.models.manifest import ModelRegistry

EXPECTED = ("wd14-vit-tagger-v3", "florence-2-large", "qwen25-vl-3b-awq")


def test_registry_scans_builtin_models():
    reg = ModelRegistry()
    manifests = reg.scan()
    assert reg.errors == []
    for mid in EXPECTED:
        assert mid in manifests
        assert manifests[mid].worker_path.exists()
        assert manifests[mid].hf_repo


def test_schemas_exist_and_valid_json():
    reg = ModelRegistry()
    for mid in EXPECTED:
        base = reg.models_dir / mid
        for name in ("params.schema.json", "decode.schema.json", "output.schema.json"):
            data = json.loads((base / name).read_text(encoding="utf-8"))
            assert data.get("type") == "object"


def test_seed_all_registers_manifest_models():
    container.init()
    wm = container.worker_manager
    wm.seed_all()
    ids = {r["model_id"] for r in
           container.db.query("SELECT model_id FROM model_configs")}
    for mid in EXPECTED:
        assert mid in ids


def test_resolve_spec_manifest_model():
    container.init()
    wm = container.worker_manager
    wm.seed_all()
    spec = wm.resolve_spec("wd14-vit-tagger-v3")
    assert spec.kind == "manifest"
    assert spec.max_batch == 8
    assert spec.spawn_args[0] == "-u"
    assert "--manifest" in spec.spawn_args
