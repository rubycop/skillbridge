from urllib.parse import urlsplit

from bridge.data import load_graph, load_resources


def test_every_skill_has_one_to_three_https_learning_resources():
    resources = load_resources()
    assert set(resources) == {skill.name for skill in load_graph()}
    for entries in resources.values():
        assert 1 <= len(entries) <= 3
        for resource in entries:
            assert {"title", "url", "kind"} <= set(resource) <= {"title", "url", "kind", "minutes"}
            assert 2 <= resource.get("minutes", 2) <= 30
            assert resource["title"].strip()
            assert resource["kind"] in {"docs", "book", "course"}
            url = urlsplit(resource["url"])
            assert url.scheme == "https" and url.hostname
            assert url.username is None and url.password is None
