from app.services import push_notifications as pn


def test_mock_send_records():
    p = pn.MockPushProvider()
    pn.register_provider(p)
    r = pn.send_push(tokens=["t1","t2"], title="hi", body="body", data={"k":"v"})
    assert r["success"] == 2
    assert len(p.sent) == 1
    assert p.sent[0]["title"] == "hi"

def test_empty_tokens():
    r = pn.send_push(tokens=[], title="x", body="y")
    assert r["provider"] == "none"
