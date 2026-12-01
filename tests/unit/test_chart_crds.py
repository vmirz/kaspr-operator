"""The operator chart's CRDs, as Helm hands them out.

`helm show crds` prints the chart's CRD files one after the other, and Helm 3 puts nothing between
them: a file that does not start a YAML document of its own merges into the one before it. Piped to
`kubectl apply -f -`, the six CRDs were one document, and only its last CRD was applied.
"""

from pathlib import Path

import yaml

CRDS = Path(__file__).resolve().parents[2] / "helm" / "charts" / "operator" / "crds"


def test_each_crd_starts_a_document():
    for path in sorted(CRDS.glob("*.crd.yaml")):
        assert path.read_text().startswith("---\n"), path.name


def test_helm_show_crds_holds_every_crd():
    files = sorted(CRDS.glob("*.crd.yaml"))
    # What Helm 3 prints: each file's contents, then a newline.
    shown = "".join(f"{path.read_text()}\n" for path in files)
    names = [doc["metadata"]["name"] for doc in yaml.safe_load_all(shown) if doc]
    assert len(files) == 6
    assert sorted(names) == sorted(yaml.safe_load(path.read_text())["metadata"]["name"] for path in files)
