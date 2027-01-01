"""Two runs of the checks on the same commit use the same libraries and the same GitHub actions."""
import re
import tomllib
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).parents[1]


def fixed(name):
    """{library: version} from a file in requirements/. Every line of it has to give one exact version."""
    out = {}
    for line in (ROOT / "requirements" / name).read_text("utf-8").splitlines():
        if line.startswith("-r "):
            out |= fixed(line[3:])
        elif line and not line.startswith("#"):
            wanted = Requirement(line)
            assert [s.operator for s in wanted.specifier] == ["=="] and "*" not in line and canonicalize_name(wanted.name) not in out, line
            out[canonicalize_name(wanted.name)] = next(iter(wanted.specifier)).version
    return out


def test_every_library_has_one_version_that_the_app_allows():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]
    extra = project["optional-dependencies"]
    for name, parts in {"checks.txt": ("dev", "checks"), "pictures.txt": ("dev", "checks", "pictures")}.items():
        versions = fixed(name)
        asked = [Requirement(x) for x in [*project["dependencies"], *(x for part in parts for x in extra[part])]]
        assert not [str(r) for r in asked if r.name != project["name"] and not r.specifier.contains(versions.get(canonicalize_name(r.name), "0"))]


def test_every_action_is_a_full_commit():
    used = [line.strip() for p in sorted((ROOT / ".github" / "workflows").glob("*.yml")) for line in p.read_text("utf-8").splitlines() if "uses:" in line]
    assert used and not [line for line in used if not re.fullmatch(r"- uses: [\w./-]+@[0-9a-f]{40} +# v\d+\.\d+\.\d+", line)]
