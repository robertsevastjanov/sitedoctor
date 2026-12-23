"""The sample shop: 17 problems before, 1 after, and a network rule that reaches this one server only."""
import json
import socket

import pytest

from sitedoctor import history, sample
from sitedoctor.cli import iter_diagnose
from sitedoctor.report import to_json
from sitedoctor.safety import UnsafeTarget


@pytest.fixture()
def shop():
    s = sample.Sample()
    yield s
    s.stop()


def run(shop, version):
    with shop.serving(version) as s:
        return json.loads(to_json(s.url, list(iter_diagnose(s.url, runs=1, context=s.context, policy=s.policy)), "now"))


def test_before_and_after(shop):
    before, after = run(shop, "before"), run(shop, "after")
    changes = history.compare(before, after)
    assert len(history.problems(before)) == 17 and [c["key"] for c in changes["open"]] == ["access.img_alt"]
    assert (len(changes["fixed"]), len(changes["new"]), len(changes["open"])) == (16, 0, 1)


def test_the_planted_link_has_a_real_proposal(shop):
    links = next(f for f in run(shop, "before")["findings"] if f["check"] == "links")
    assert [(b["ref"], b["status"], b["proposal"]["path"]) for b in links["data"]["broken"]] == [("/old-offer", 404, "/offer")]


def test_without_openssl_the_shop_runs_over_plain_http(shop, monkeypatch):
    monkeypatch.setattr(sample, "make_certificate", lambda: None)
    assert run(shop, "before")["target"].startswith("http://localhost:") and shop.shop.requests > 3


def test_the_rule_of_the_sample_reaches_one_server_only(shop):
    with socket.socket() as other, shop.serving("before") as s:
        other.bind(("127.0.0.1", 0))
        other.listen()
        port = s.shop.server_address[1]
        s.policy.connect("localhost", port, 2).close()
        for host, where in (("localhost", other.getsockname()[1]), ("127.0.0.1", port), ("example.com", port), ("192.168.1.1", 80)):
            with pytest.raises(UnsafeTarget):
                s.policy.connect(host, where, 2)
        assert s.policy.blocked(["127.0.0.1", "192.168.1.1", "93.184.216.34"]) == ["192.168.1.1", "93.184.216.34"]


def test_only_two_versions(shop):
    with pytest.raises(ValueError), shop.serving("../../etc"):
        pass
    assert shop.shop is None  # refused before anything was started
