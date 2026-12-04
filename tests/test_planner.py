import pytest

from bridge.graph import SkillGraph, load_graph
from bridge.planner import Transfer, analyze_gap, load_roles, role_skill_ids


@pytest.fixture
def graph() -> SkillGraph:
    return load_graph()


def sid(graph: SkillGraph, name: str) -> int:
    return graph.find(name).id


def by_name(graph, gap):
    return {graph[item.skill_id].name: item for item in gap}


def test_goal_pulls_in_ancestors_in_order(graph):
    gap = analyze_gap(graph, {}, [sid(graph, "Next.js")])
    assert [graph[i.skill_id].name for i in gap] == ["JavaScript", "Node.js", "Next.js"]
    assert all(i.transfer is Transfer.FULL for i in gap)


def test_known_skill_is_skipped_and_weak_one_is_short(graph):
    levels = {sid(graph, "JavaScript"): 4, sid(graph, "Node.js"): 1}
    gap = by_name(graph, analyze_gap(graph, levels, [sid(graph, "Next.js")]))
    assert gap["JavaScript"].transfer is Transfer.SKIP
    assert gap["Node.js"].transfer is Transfer.SHORT
    assert gap["Next.js"].transfer is Transfer.FULL


def test_sibling_gives_transfer_credit(graph):
    levels = {sid(graph, "Vue.js"): 4, sid(graph, "JavaScript"): 4}
    gap = by_name(graph, analyze_gap(graph, levels, [sid(graph, "React.js")]))
    assert gap["React.js"].transfer is Transfer.SHORT
    assert gap["React.js"].bridge_from == sid(graph, "Vue.js")
    assert gap["React.js"].sessions < Transfer.FULL.sessions


def test_known_child_shortens_its_parent(graph):
    gap = by_name(graph, analyze_gap(graph, {sid(graph, "Django"): 4}, [sid(graph, "Flask")]))
    assert gap["Python"].transfer is Transfer.SHORT
    assert gap["Python"].bridge_from == sid(graph, "Django")
    assert gap["Flask"].transfer is Transfer.SHORT  # Django is Flask's sibling


def test_manual_add_and_remove(graph):
    gap = analyze_gap(
        graph,
        {},
        [sid(graph, "Next.js")],
        added=[sid(graph, "Docker")],
        removed=[sid(graph, "Node.js")],
    )
    names = [graph[i.skill_id].name for i in gap]
    assert "Docker" in names
    assert "Node.js" not in names


@pytest.mark.parametrize("role", list(load_roles()))
def test_every_role_resolves_to_known_skills(graph, role):
    assert len(role_skill_ids(graph, role)) == len(load_roles()[role])
