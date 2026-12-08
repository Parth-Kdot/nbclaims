import json
from pathlib import Path

import nbclaims

EXAMPLE = Path(__file__).parent.parent / "examples" / "knn_scaling.ipynb"


def notebook(tmp_path, *cells):
    """Write a notebook from ("md", text) and ("out", printed text) pairs."""
    nb = {"nbformat": 4, "nbformat_minor": 5, "metadata": {}, "cells": []}
    for kind, text in cells:
        if kind == "md":
            nb["cells"].append({"cell_type": "markdown", "metadata": {}, "source": text})
        else:
            output = {"output_type": "stream", "name": "stdout", "text": text}
            nb["cells"].append({"cell_type": "code", "metadata": {}, "source": "", "outputs": [output]})
    path = tmp_path / "nb.ipynb"
    path.write_text(json.dumps(nb))
    return path


def statuses(path):
    return {c["text"]: c["status"] for c in nbclaims.check(path)["claims"]}


def test_exact_rounded_percent_and_invented(tmp_path):
    path = notebook(
        tmp_path,
        ("out", "rows: 12480\ntest accuracy: 0.9403\n"),
        ("md", "On 12,480 rows we reach 0.94, or 94%. Later runs hit 97.2%."),
    )
    assert statuses(path) == {
        "12,480": "SUPPORTED",
        "0.94": "APPROXIMATE",
        "94%": "APPROXIMATE",
        "97.2%": "UNSUPPORTED",
    }


def test_negative_and_scientific(tmp_path):
    path = notebook(tmp_path, ("out", "delta: -0.2833\np = 9.99e-04\n"), ("md", "Delta -0.28, p near 1e-3."))
    assert statuses(path) == {"-0.28": "APPROXIMATE", "1e-3": "APPROXIMATE"}


def test_non_claims_are_ignored(tmp_path):
    md = (
        "## 2. Method\n\nStep 2 uses ResNet-50 with `lr=0.003`, as in [3], in 2026. "
        "Figure 4 shows 5-fold results with a 95% CI. We ran 3 seeds."
    )
    path = notebook(tmp_path, ("out", "done\n"), ("md", md))
    assert nbclaims.check(path)["claims"] == []


def test_claim_stated_before_its_output(tmp_path):
    path = notebook(
        tmp_path, ("md", "Summary: accuracy 0.91."), ("out", "accuracy 0.91\n"), ("md", "Again 0.91.")
    )
    first, second = nbclaims.check(path)["claims"]
    assert first["status"] == "SUPPORTED" and first["early"]
    assert second["status"] == "SUPPORTED" and not second["early"]


def test_exit_code_and_json(tmp_path, capsys):
    good = notebook(tmp_path, ("out", "f1 0.88\n"), ("md", "F1 is 0.88."))
    assert nbclaims.main([str(good)]) == 0
    bad = notebook(tmp_path, ("out", "f1 0.88\n"), ("md", "F1 is 0.93."))
    capsys.readouterr()
    assert nbclaims.main([str(bad), "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["summary"]["UNSUPPORTED"] == 1


def test_example_notebook():
    report = nbclaims.check(EXAMPLE)
    unsupported = [c["text"] for c in report["claims"] if c["status"] == "UNSUPPORTED"]
    assert unsupported == ["97.2%"]
    assert report["summary"] == {"SUPPORTED": 8, "APPROXIMATE": 5, "UNSUPPORTED": 1, "early": 3}
