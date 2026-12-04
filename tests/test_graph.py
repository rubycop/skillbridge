import pytest

from bridge.graph import Skill, SkillGraph, load_graph


@pytest.fixture
def graph() -> SkillGraph:
    return load_graph()


def ids(graph: SkillGraph, *names: str) -> list[int]:
    return [graph.find(name).id for name in names]


def test_real_graph_loads_with_all_parents(graph):
    assert graph.find("next.js").name == "Next.js"
    assert graph.find("nope") is None


def test_ancestors_are_root_first(graph):
    assert graph.ancestors(graph.find("Next.js").id) == ids(graph, "JavaScript", "Node.js")
    assert graph.ancestors(graph.find("Python").id) == []


def test_siblings_share_a_parent(graph):
    react, vue, python = ids(graph, "React.js", "Vue.js", "Python")
    assert vue in graph.siblings(react)
    assert react not in graph.siblings(react)
    assert graph.siblings(python) == set()


def test_order_puts_ancestors_first_and_keeps_input_order(graph):
    next_js, js, node, python = ids(graph, "Next.js", "JavaScript", "Node.js", "Python")
    assert graph.order([next_js, python, js, node]) == [js, node, next_js, python]


def test_order_violations(graph):
    js, node = ids(graph, "JavaScript", "Node.js")
    assert graph.order_violations([node, js]) == [(js, node)]
    assert graph.order_violations([js, node]) == []


def test_unknown_parent_is_rejected():
    with pytest.raises(ValueError, match="unknown parent"):
        SkillGraph([Skill(1, "A", 99)])


def test_cycle_is_detected():
    graph = SkillGraph([Skill(1, "A", 2), Skill(2, "B", 1)])
    with pytest.raises(ValueError, match="cycle"):
        graph.ancestors(1)
