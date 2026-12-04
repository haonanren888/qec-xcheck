"""Render the released five-bit example from its JSON report, without running a decoder."""

import argparse
import json
from fractions import Fraction
from html import escape
from pathlib import Path
from shutil import copyfile
from string import Template


def rate(snapshot):
    return 100 * Fraction(**snapshot["exact_dem_rate"])


def render(report_file, output):
    data = json.loads(report_file.read_bytes())
    base, new = data["baseline"], data["candidate"]
    circuit_hash = "7b33497b24099fae600e1f0b206a031f22a263e1de82b9498bd4f3916cf34c6a"
    if any(s["circuit_sha256"] != circuit_hash for s in (base, new)):
        raise ValueError("This page describes the released five-bit circuit.")
    if (base["decoder"], new["decoder"]) != ("custom:equal_weight:make", "pymatching"):
        raise ValueError("Expected equal-weight and calibrated matching.")
    old_rate, new_rate = rate(base), rate(new)
    rows = []
    for i in range(base["singles_tested"]):
        cells = "".join('<td class="miss">Missed</td>' if i in s["missed"]
                        else "<td>Corrected</td>" for s in (base, new))
        rows.append(f'<tr><th scope="row">{i}</th>{cells}</tr>')
    faults = "".join(f'<li><code>#{f["index"]} &nbsp; {escape(f["instruction"])}</code></li>'
                     for f in data["newly_missed"])
    source = Path(__file__).parent
    page = Template((source / "page.html").read_text()).substitute(
        baseline=f"{float(old_rate):.10g}", candidate=f"{float(new_rate):.10g}",
        change=f"{float(new_rate-old_rate):+.10g}", added=len(data["newly_missed"]),
        singles=base["singles_tested"], patterns=2**base["singles_tested"], rows="".join(rows),
        faults=faults, versions=escape(" · ".join(f"{k} {v}" for k,v in base["versions"].items())),
    )
    output.mkdir(parents=True, exist_ok=True)
    (output / "index.html").write_text(page)
    copyfile(report_file, output / "report.json")
    copyfile(source / "README.md", output / "README.md")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    render(args.report, args.output)
