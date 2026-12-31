import pytest

from demand_planning.data import demo_sales, read_sales
from demand_planning.study import run_study


@pytest.fixture(scope="session")
def demo_input(tmp_path_factory):
    path = tmp_path_factory.mktemp("demo") / "sales.csv"
    demo_sales(path)
    return path


@pytest.fixture(scope="session")
def experiment(demo_input):
    return run_study(read_sales(demo_input), source="Synthetic test data", revision="test")
