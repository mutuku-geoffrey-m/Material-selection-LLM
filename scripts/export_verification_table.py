"""Generate the LaTeX verification table from the test suite so that the proposal always matches the tests.

Usage:
    python scripts/export_verification_table.py                      # print the generated block
    python scripts/export_verification_table.py --proposal proposal.tex   # replace the block between the markers in place
"""
import argparse
import ast
import glob
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BEGIN = "% BEGIN GENERATED VERIFICATION TABLE"
END = "% END GENERATED VERIFICATION TABLE"
OVERRIDES = {
    "run_100_scenarios": "Runs all 100 design scenarios through the full pipeline and records completion, latency and the selected material",
}


def latex_escape(text: str) -> str:
    replacements = [("\\", r"\textbackslash{}"), ("&", r"\&"), ("%", r"\%"), ("$", r"\$"), ("#", r"\#"), ("_", r"\_"),
                    ("{", r"\{"), ("}", r"\}"), ("^", r"\^{}"), ("~", r"\textasciitilde{}")]
    for old, new in replacements:
        text = text.replace(old, new)
    return text


def group_label(class_name: str) -> str:
    words = re.sub(r"^Test", "", class_name)
    words = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", words)
    return words.replace("100 Engineering Benchmarks", "100-Scenario Benchmark")


def collect_tests():
    tests = []
    for path in sorted(glob.glob(os.path.join(ROOT, "tests", "test_*.py"))):
        tree = ast.parse(open(path, encoding="utf-8").read())
        for cls in [n for n in tree.body if isinstance(n, ast.ClassDef)]:
            for fn in [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test")]:
                doc = (ast.get_docstring(fn) or "").split("\n")[0].strip()
                name = fn.name[5:]
                description = OVERRIDES.get(name) or doc or name.replace("_", " ").capitalize()
                if description and description[-1] not in ".)":
                    description += "."
                tests.append((group_label(cls.name), description[0].upper() + description[1:]))
    return tests


def build_block() -> str:
    tests = collect_tests()
    groups = len({g for g, _ in tests})
    rows = "\n".join(f"{i} & {latex_escape(g)} & {latex_escape(d)} \\\\" for i, (g, d) in enumerate(tests, 1))
    return f"""{BEGIN} (scripts/export_verification_table.py; do not edit by hand)
The automated verification suite contains {len(tests)} automated tests in {groups} groups. It is run with the single command \\texttt{{python -m unittest discover -s tests}}, and Table~\\ref{{tab:verification_suite}} lists every check. The table is generated from the test files, so it always matches the software.

{{\\small
\\begin{{longtable}}{{@{{}}r>{{\\raggedright\\arraybackslash}}p{{0.22\\textwidth}}>{{\\raggedright\\arraybackslash}}p{{0.66\\textwidth}}@{{}}}}
\\caption{{Automated verification checks implemented in EMS-OS.}}\\label{{tab:verification_suite}}\\\\
\\toprule
\\textbf{{No.}} & \\textbf{{Group}} & \\textbf{{Check performed}} \\\\
\\midrule
\\endfirsthead
\\toprule
\\textbf{{No.}} & \\textbf{{Group}} & \\textbf{{Check performed}} \\\\
\\midrule
\\endhead
{rows}
\\bottomrule
\\end{{longtable}}
}}
{END}"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proposal", help="path of proposal.tex to update in place")
    args = parser.parse_args(argv)
    block = build_block()
    if not args.proposal:
        print(block)
        return 0
    raw = open(args.proposal, newline="", encoding="utf-8").read()
    crlf = "\r\n" in raw
    text = raw.replace("\r\n", "\n")
    if BEGIN not in text or END not in text:
        sys.exit(f"Markers not found in {args.proposal}")
    start, end = text.index(BEGIN), text.index(END) + len(END)
    text = text[:start] + block + text[end:]
    open(args.proposal, "w", newline="", encoding="utf-8").write(text.replace("\n", "\r\n") if crlf else text)
    print(f"Updated {args.proposal}: {len(collect_tests())} tests")
    return 0


if __name__ == "__main__":
    sys.exit(main())
