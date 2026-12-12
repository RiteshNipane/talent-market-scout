"""Export the compiled workflow without accessing a live provider."""

from pathlib import Path
from talent_scout.graph import build_graph
from talent_scout.offline import FixtureModel


def main() -> None:
    """Use the standard factory so documentation and executable edges stay aligned."""
    diagram = build_graph(model=FixtureModel()).get_graph().draw_mermaid()
    target = Path("docs/graph.mmd")
    target.parent.mkdir(exist_ok=True)
    target.write_text(diagram + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
