from app.core.container import container


def test_settings_persist_across_restart(tmp_path):
    container.init(data_root=tmp_path)
    container.settings.update({"network": {"proxy": {"mode": "on", "url": "socks5://127.0.0.1:7890"}}})

    container.reset()
    container.init(data_root=tmp_path)

    assert container.settings.get("network.proxy.mode") == "on"
    assert container.settings.get("network.proxy.url") == "socks5://127.0.0.1:7890"
    assert container.settings.get("general.language") == "zh-CN"


def test_settings_reset(tmp_path):
    container.init(data_root=tmp_path)
    container.settings.update({"api": {"port": 9000}})
    container.settings.reset()
    assert container.settings.get("api.port") == 8321
