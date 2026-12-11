#!/usr/bin/env python3
"""
Parse Trivy Kubernetes JSON output and generate a markdown summary table.

Usage:
    python trivy_to_markdown.py <trivy_output.json> [output.md]

If output file is not specified, prints to stdout.
"""

import json
import sys
from collections import defaultdict
from pathlib import Path


# Map KSV IDs to friendly names (extend as needed)
KSV_TITLES = {}  # populated from the JSON itself


def load_json(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def parse_resources(data: dict) -> list[dict]:
    """
    Returns a list of resource dicts:
    {
        "namespace": str,
        "kind": str,
        "name": str,
        "findings": [{"id": str, "title": str, "status": str, "severity": str, "mandatory": bool}]
    }
    """
    resources = []

    for resource in data.get("Resources", []):
        namespace = resource.get("Namespace", "default")
        kind = resource.get("Kind", "Unknown")
        name = resource.get("Name", "unknown")

        findings = []
        seen = set()  # deduplicate by (id, status) per resource

        for result in resource.get("Results", []):
            for finding_wrapper in result.get("ExperimentalModifiedFindings", []):
                f = finding_wrapper.get("Finding", {})
                check_id = f.get("ID", "")
                title = f.get("Title", "")
                status = f.get("Status", "")   # PASS or FAIL
                severity = f.get("Severity", "")
                ignored = False  # finding_wrapper.get("Status", "") == "ignored"

                # Store title for later use
                if check_id and title:
                    KSV_TITLES[check_id] = title

                key = (check_id, status)
                if key in seen:
                    continue
                seen.add(key)

                findings.append({
                    "id": check_id,
                    "title": title,
                    "status": status,
                    "severity": severity,
                    "ignored": ignored,
                })

        resources.append({
            "namespace": namespace,
            "kind": kind,
            "name": name,
            "findings": findings,
        })

    return resources


def resource_label(r: dict) -> str:
    return f"{r['namespace']}/{r['kind']}/{r['name']}"


def severity_to_mandatory(severity: str) -> bool:
    """HIGH and CRITICAL are treated as mandatory checks."""
    return severity.upper() in ("HIGH", "CRITICAL")


def build_markdown(resources: list[dict], cluster_name: str = "") -> str:
    lines = []

    header = f"""### Trivy Hardening Report
<details>
<summary>Summary</summary>

"""
    if cluster_name:
        header += f" — Cluster: `{cluster_name}`"
    lines.append(header)
    lines.append("")

    # ── Summary table ────────────────────────────────────────────────────────
    lines.append("## Summary by resources")
    lines.append("")

    summary_rows = []
    for r in resources:
        passed = sum(1 for f in r["findings"] if f["status"] == "PASS")
        failed = sum(1 for f in r["findings"] if f["status"] == "FAIL")
        label = resource_label(r)
        summary_rows.append((label, passed, failed))

    for label, passed, failed in summary_rows:
        lines.append(f"- `{label}`: ✅ {passed} / ❌ {failed}")

    lines.append("")

    # ── Per-resource detail ───────────────────────────────────────────────────
    for r in resources:
        label = resource_label(r)
        lines.append(f"---")
        lines.append("")
        lines.append(f"## Resource: `{label}`")
        lines.append("")

        # Findings table
        lines.append("| ControlID | Control name | Severity | Status |")
        lines.append("|-----------|-------------|----------|--------|")

        passed_count = 0
        failed_count = 0
        failed_mandatory = []

        # Sort: FAIL first, then by ID
        sorted_findings = sorted(
            r["findings"],
            key=lambda f: (0 if f["status"] == "FAIL" else 1, f["id"])
        )

        for f in sorted_findings:
            status_icon = "✅" if f["status"] == "PASS" else "❌"
            mandatory = severity_to_mandatory(f["severity"])
            mandatory_tag = " ⚠️" if mandatory else ""
            title = f["title"] or KSV_TITLES.get(f["id"], f["id"])
            severity = f["severity"].capitalize() if f["severity"] else "—"

            lines.append(
                f"| {f['id']} | {title}{mandatory_tag} | {severity} | {status_icon} |"
            )

            if f["status"] == "PASS":
                passed_count += 1
            else:
                failed_count += 1
                if mandatory:
                    failed_mandatory.append(f"{f['id']} ({title})")

        lines.append("")
        lines.append(
            f"**Total:** ✅ passed: {passed_count}, ❌ failed: {failed_count}"
        )
        lines.append("")

        if failed_mandatory:
            lines.append(
                f"**Failed mandatory checks (HIGH/CRITICAL):** "
                + ", ".join(f"`{m}`" for m in failed_mandatory)
            )
        else:
            lines.append("**Failed mandatory checks:** None")

        lines.append("")
    lines.append("</details>")
    return "\n".join(lines)


def main():
    if len(sys.argv) < 2:
        print(f"Usage: {sys.argv[0]} <trivy.json> [output.md]", file=sys.stderr)
        sys.exit(1)

    input_path = sys.argv[1]
    output_path = sys.argv[2] if len(sys.argv) > 2 else None

    data = load_json(input_path)
    cluster_name = data.get("ClusterName", "")
    resources = parse_resources(data)

    if not resources:
        print("No resources found in JSON.", file=sys.stderr)
        sys.exit(1)

    md = build_markdown(resources, cluster_name)

    if output_path:
        Path(output_path).write_text(md, encoding="utf-8")
        print(f"Written to {output_path}")
    else:
        print(md)


if __name__ == "__main__":
    main()
