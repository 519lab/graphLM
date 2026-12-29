"""Where Python imports resolve: relative imports near the root, and source roots."""

from __future__ import annotations

import pytest

from graphlm.parser import build_dependency_graph
from graphlm.scanner import scan_project


def _edges(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    fragments = scan_project(root).file_fragments
    return {(e.from_path, e.to_path) for e in build_dependency_graph(fragments, project_dir=root)}


@pytest.mark.parametrize(
    "importer,statement",
    [
        pytest.param("a.py", "from . import b", id="sibling_of_a_root_file"),
        pytest.param("a.py", "from .b import x", id="module_beside_a_root_file"),
        pytest.param("pkg/a.py", "from .. import b", id="up_to_the_root"),
        pytest.param("pkg/sub/a.py", "from ...b import x", id="up_two_to_the_root"),
    ],
)
def test_relative_import_reaches_the_project_root(tmp_path, importer, statement):
    assert _edges(tmp_path, {importer: statement + "\n", "b.py": "x = 1\n"}) == {(importer, "b.py")}


@pytest.mark.parametrize("importer,statement", [("a.py", "from .. import b"), ("pkg/a.py", "from ... import b")])
def test_relative_import_above_the_project_root_has_no_edge(tmp_path, importer, statement):
    assert _edges(tmp_path, {importer: statement + "\n", "b.py": "x = 1\n"}) == set()


@pytest.mark.parametrize("source_root", ["src", "lib", "python"])
def test_package_under_each_source_root_resolves_by_bare_name(tmp_path, source_root):
    files = {"main.py": "import pkg.core\n", f"{source_root}/pkg/__init__.py": "", f"{source_root}/pkg/core.py": "x = 1\n"}
    assert _edges(tmp_path, files) == {("main.py", f"{source_root}/pkg/core.py")}
