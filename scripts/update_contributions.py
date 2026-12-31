#!/usr/bin/env python3
"""Refresh data/contributions.json from GitHub pull requests and curated repo stars."""

from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
import tomllib
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote

USERNAME = "dttung2905"
ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config.toml"
OUTPUT = ROOT / "data" / "contributions.json"
EXCLUDE_REPOS = {
    "lancedb/lancedb",
}

GROUPS = [
    {
        "name": "AI scheduling and GPUs",
        "icon": "gpu",
        "summary": "KAI Scheduler, GPU isolation, and NVIDIA Kubernetes operators.",
        "repos": [
            "kai-scheduler/KAI-Scheduler",
            "kai-scheduler/api",
            "Project-HAMi/KAI-resource-isolator",
            "NVIDIA/gpu-operator",
            "datreeio/CRDs-catalog",
        ],
    },
    {
        "name": "Kubernetes autoscaling",
        "icon": "k8s",
        "summary": "KEDA scalers, docs, Helm charts, and related Kubernetes metrics APIs.",
        "repos": [
            "kedacore/keda",
            "kedacore/keda-docs",
            "kedacore/charts",
            "kedacore/governance",
            "kubernetes-sigs/custom-metrics-apiserver",
            "dysnix/predictkube-libs",
        ],
    },
    {
        "name": "Apache Iceberg and lakehouse",
        "icon": "iceberg",
        "summary": "Table format, catalogs, query engines, and lakehouse integrations.",
        "repos": [
            "apache/iceberg-go",
            "apache/terraform-provider-iceberg",
            "apache/iceberg",
            "lakekeeper/lakekeeper",
            "apache/datafusion",
            "ClickHouse/ClickHouse",
            "open-metadata/OpenMetadata",
            "open-metadata/openmetadata-helm-charts",
        ],
    },
    {
        "name": "Streaming data",
        "icon": "stream",
        "summary": "Kafka, Flink, Pinot, and related streaming infrastructure.",
        "repos": [
            "confluentinc/kafka-connect-storage-cloud",
            "Mongey/terraform-provider-kafka",
            "apache/pinot",
            "pinot-contrib/pinot-docs",
            "apache/flink-kubernetes-operator",
            "redpanda-data/kminion",
            "risingwavelabs/risingwave",
        ],
    },
    {
        "name": "HashiCorp and infrastructure",
        "icon": "infra",
        "summary": "Nomad, Consul, and Terraform providers used to run platforms.",
        "repos": [
            "hashicorp/nomad",
            "hashicorp/consul",
            "hashicorp/terraform-provider-tls",
            "hashicorp/terraform-provider-aws",
            "civo/terraform-provider-civo",
        ],
    },
    {
        "name": "Platform, security, and GitOps",
        "icon": "platform",
        "summary": "Cluster operations, policy, secrets, and delivery tooling.",
        "repos": [
            "argoproj/argo-cd",
            "open-policy-agent/gatekeeper",
            "CrowdStrike/falcon-helm",
            "jopenlibs/vault-java-driver",
            "lensesio/secret-provider",
        ],
    },
]


def gh_api(path: str) -> dict:
    result = subprocess.run(
        ["gh", "api", path],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)


def repo_from_url(url: str) -> str:
    return url.rstrip("/").removeprefix("https://github.com/")


def load_curated_projects() -> list[dict]:
    with CONFIG.open("rb") as handle:
        config = tomllib.load(handle)
    return list(config.get("extra", {}).get("projects", []))


def fetch_curated_projects() -> list[dict]:
    projects = []
    for project in load_curated_projects():
        repo = repo_from_url(project["url"])
        stars = gh_api(f"repos/{repo}")["stargazers_count"]
        projects.append(
            {
                "name": project["name"],
                "repo": repo,
                "url": project["url"],
                "stars": stars,
                "summary": project["summary"],
            }
        )
    return projects


def fetch_pull_requests() -> list[dict]:
    items: list[dict] = []
    page = 1
    query = quote(f"author:{USERNAME} type:pr")
    while True:
        payload = gh_api(f"search/issues?q={query}&per_page=100&page={page}")
        items.extend(payload.get("items", []))
        if len(items) >= payload.get("total_count", 0) or not payload.get("items"):
            break
        page += 1
        if page > 10:
            break
    return items


def repo_name(item: dict) -> str:
    return item["repository_url"].replace("https://api.github.com/repos/", "")


def pr_state(item: dict) -> str | None:
    merged_at = (item.get("pull_request") or {}).get("merged_at")
    if merged_at:
        return "merged"
    if item.get("state") == "open":
        return "open"
    return None


def build_payload(items: list[dict], projects: list[dict]) -> dict:
    repo_map = {repo: group["name"] for group in GROUPS for repo in group["repos"]}
    grouped: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))

    for item in items:
        repo = repo_name(item)
        if repo.startswith(f"{USERNAME}/") or repo in EXCLUDE_REPOS:
            continue
        state = pr_state(item)
        if state is None:
            continue
        group_name = repo_map.get(repo)
        if group_name is None:
            group_name = "Other open source"
        grouped[group_name][repo].append(
            {
                "title": item["title"],
                "url": item["html_url"],
                "number": item["number"],
                "state": state,
                "date": item["created_at"][:10],
            }
        )

    groups_out = []
    totals = {"merged": 0, "open": 0, "repos": 0}

    ordered_groups = GROUPS + [
        {
            "name": "Other open source",
            "icon": "opensource",
            "summary": "Additional upstream repositories that are not yet in a named area.",
            "repos": [],
        }
    ]

    for group in ordered_groups:
        repos_out = []
        merged = 0
        open_count = 0
        repo_names = list(group["repos"])
        extras = sorted(set(grouped[group["name"]]) - set(repo_names))
        for repo in repo_names + extras:
            prs = grouped[group["name"]].get(repo, [])
            if not prs:
                continue
            if group["name"] == "Other open source" and not any(pr["state"] == "merged" for pr in prs):
                continue
            prs = sorted(prs, key=lambda pr: (pr["state"] == "open", pr["date"]), reverse=True)
            repo_merged = sum(1 for pr in prs if pr["state"] == "merged")
            repo_open = sum(1 for pr in prs if pr["state"] == "open")
            repos_out.append(
                {
                    "name": repo,
                    "url": f"https://github.com/{repo}",
                    "prs_url": f"https://github.com/{repo}/pulls?q=is%3Apr+author%3A{USERNAME}",
                    "merged": repo_merged,
                    "open": repo_open,
                    "prs": prs,
                }
            )
            merged += repo_merged
            open_count += repo_open
        if not repos_out:
            continue
        groups_out.append(
            {
                "name": group["name"],
                "icon": group.get("icon", "opensource"),
                "summary": group["summary"],
                "merged": merged,
                "open": open_count,
                "repos": repos_out,
            }
        )
        totals["merged"] += merged
        totals["open"] += open_count
        totals["repos"] += len(repos_out)

    return {
        "updated": dt.date.today().isoformat(),
        "username": USERNAME,
        "totals": totals,
        "projects": projects,
        "groups": groups_out,
    }


def main() -> int:
    payload = build_payload(fetch_pull_requests(), fetch_curated_projects())
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    stars = ", ".join(f"{project['name']} {project['stars']}" for project in payload["projects"])
    print(
        f"Wrote {OUTPUT} "
        f"({payload['totals']['merged']} merged, {payload['totals']['open']} open, "
        f"{payload['totals']['repos']} repos; stars: {stars})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
