from keyconnect_api.settings import load


def test_domain_defaults_to_placeholder():
    s = load({})
    assert s.origin == "https://keyconnect.example.com"
    assert s.admin_hosts == ("gateway.keyconnect.example.com", "kcadmin.keyconnect.example.com")


def test_operator_domain_needs_no_rebuild():
    assert load({"KEYCONNECT_DOMAIN": "kc.acme.test"}).origin == "https://kc.acme.test"


def test_dev_port_uses_plain_http():
    assert load({"KEYCONNECT_DOMAIN": "localhost", "KEYCONNECT_HTTP_PORT": "8480"}).origin == "http://localhost:8480"
