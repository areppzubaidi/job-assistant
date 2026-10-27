"""Skill-gap analysis and learning roadmap. Deterministic: no LLM, same inputs give the same
output. It never edits the master profile: learning something does not make it professional
experience, so the roadmap only points the user at honest ways to add evidence."""

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from app.job_schema import Category, Kind, Requirement
from app.profile_schema import ProfileData
from app.scoring import ScoringConfig, _eval_skill

DISCLAIMER = (
    "Demand comes from the jobs you saved, so it reflects your target roles, not the whole market. "
    "Effort figures are rough estimates and vary a lot with prior experience. Certification names and "
    "availability change: check the provider before you commit."
)
GAP_STEP = (
    "Learn it with the lab, build the project, then add it to your master profile as homelab/project "
    "or training evidence. Only list it as professional experience if you actually use it at work."
)
PARTIAL_STEP = (
    "You list it but have little supporting evidence. Add a project or work bullet that shows what "
    "you actually did with it."
)

# skill: (effort hours low/high, lab, project, certifications)
_KB: dict[str, tuple[tuple[int, int], str, str, list[str]]] = {
    "kubernetes": ((40, 80), "Build a small cluster with kubeadm or k3s, deploy an app with Deployments, Services and Ingress, then break it and fix it.", "Run a small app on Kubernetes with Helm, health probes, autoscaling and monitoring, and document the setup in a README.", ["Certified Kubernetes Administrator (CKA)", "Certified Kubernetes Application Developer (CKAD)"]),
    "terraform": ((25, 50), "Provision a network, a VM and a security group with Terraform using remote state.", "Write reusable Terraform modules for a small environment and run plan and apply from CI.", ["HashiCorp Certified: Terraform Associate"]),
    "docker": ((15, 30), "Containerise an app with a multi-stage Dockerfile and run it with Compose.", "Containerise a multi-service app, scan the images and publish them from CI.", []),
    "aws": ((50, 100), "Build a VPC with public and private subnets, a VM, a load balancer and a managed database.", "Deploy a three-tier app on AWS with infrastructure as code and monitoring alarms.", ["AWS Certified Solutions Architect - Associate"]),
    "azure": ((50, 100), "Create a virtual network, a VM scale set and a load balancer, then secure access with RBAC.", "Deploy a small app on Azure with infrastructure as code and monitoring.", ["Microsoft Azure Administrator (AZ-104)"]),
    "google cloud": ((40, 80), "Create a VPC, a Compute Engine instance group and a load balancer.", "Deploy a containerised app on Google Cloud with infrastructure as code.", ["Google Cloud Associate Cloud Engineer"]),
    "ansible": ((20, 40), "Write playbooks that configure a web server idempotently across two machines.", "Automate hardening and app deployment for a small fleet using roles and a lint step in CI.", []),
    "jenkins": ((20, 40), "Create a declarative pipeline that builds, tests and deploys a sample app.", "Run Jenkins in a container with pipelines as code for a small project.", []),
    "github actions": ((10, 25), "Build a workflow with test, build and deploy jobs using secrets and environments.", "Automate build, test and release of a small project with reusable workflows.", []),
    "gitlab ci": ((10, 25), "Create a pipeline with build, test and deploy stages and cached dependencies.", "Move a small project's delivery onto GitLab CI with environments.", []),
    "argo cd": ((15, 30), "Install Argo CD on a local cluster and sync an application from a Git repository.", "Set up a GitOps repository with automated sync and a promotion flow.", ["Certified Argo Project Associate (CAPA)"]),
    "prometheus": ((15, 30), "Scrape a sample app, write PromQL queries and an alert rule.", "Add metrics, dashboards and alerting to a small service.", ["Prometheus Certified Associate (PCA)"]),
    "grafana": ((10, 20), "Build a dashboard from Prometheus metrics with variables and alerts.", "Create a monitoring dashboard set for a small service.", []),
    "linux": ((40, 80), "Administer a VM: users, permissions, systemd services, networking, logs and troubleshooting.", "Harden and document a Linux server build, then rebuild it from a script.", ["Linux Foundation Certified System Administrator (LFCS)"]),
    "python": ((40, 80), "Write scripts that call cloud APIs and parse logs.", "Build a small automation CLI with tests and packaging.", []),
    "bash": ((15, 30), "Write robust shell scripts with error handling for routine admin tasks.", "Automate a backup and restore routine with tests.", []),
    "git": ((10, 20), "Practise branching, rebasing, resolving conflicts and reviewing history.", "Run a small project with a clean branching and review workflow.", []),
    "helm": ((10, 20), "Package a small app as a chart with values for two environments.", "Publish a reusable chart for a service you run.", []),
    "nginx": ((10, 20), "Configure a reverse proxy with TLS, caching and rate limits.", "Put a small app behind nginx with a documented configuration.", []),
    "ci/cd": ((20, 40), "Build a pipeline that tests, builds and deploys a sample app.", "Automate delivery of a small project end to end with a rollback step.", []),
    "postgresql": ((20, 40), "Install it, create roles, take and restore backups, read query plans.", "Run a replicated setup with monitored backups.", []),
    "infrastructure as code": ((25, 50), "Describe a small environment entirely in code and recreate it from scratch.", "Manage a full environment through code and CI, with reviews.", []),
    "golang": ((40, 80), "Write a small HTTP service and a CLI tool.", "Build a small infrastructure tool with tests.", []),
}


def guidance(skill: str) -> dict[str, Any]:
    entry = _KB.get(skill)
    if entry:
        hours, lab, project, certs = entry
        return {"effort_hours": list(hours), "lab": lab, "project": project, "certifications": list(certs)}
    return {
        "effort_hours": [15, 40],
        "lab": f"Complete a hands-on tutorial for {skill} and keep notes on what you did.",
        "project": f"Build and document a small project that uses {skill}.",
        "certifications": [],
    }


@dataclass
class SkillDemand:
    skill: str
    job_ids: set = field(default_factory=set)
    mandatory_job_ids: set = field(default_factory=set)

    @property
    def weight(self) -> int:
        mandatory = len(self.mandatory_job_ids)
        return 2 * mandatory + (len(self.job_ids) - mandatory)


def add_demand(demand: dict[str, SkillDemand], job_id, skill: str, kind: str) -> None:
    entry = demand.setdefault(skill, SkillDemand(skill))
    entry.job_ids.add(job_id)
    if kind == Kind.mandatory.value:
        entry.mandatory_job_ids.add(job_id)


def _best_evidence(result) -> str | None:
    order = ["professional", "homelab_project", "transferable", "training", "not_demonstrated"]
    kinds = [e.evidence_type for e in result.evidence if e.evidence_type]
    return min(kinds, key=lambda k: order.index(k) if k in order else 99) if kinds else None


def build_roadmap(
    profile: ProfileData | None,
    demand: dict[str, SkillDemand],
    cfg: ScoringConfig,
    learning: dict[str, tuple[str, str | None]],
) -> dict[str, Any]:
    demand_rows = [
        {
            "skill": d.skill,
            "jobs": len(d.job_ids),
            "mandatory_jobs": len(d.mandatory_job_ids),
            "preferred_jobs": len(d.job_ids) - len(d.mandatory_job_ids),
        }
        for d in sorted(demand.values(), key=lambda d: (-d.weight, d.skill))
    ]
    out: dict[str, Any] = {
        "profile_required": profile is None,
        "demand": demand_rows,
        "readiness_percent": None,
        "items": [],
        "demonstrated": [],
        "disclaimer": DISCLAIMER,
    }
    if profile is None or not demand:
        return out

    total_weight = 0.0
    covered = 0.0
    for d in sorted(demand.values(), key=lambda d: (-d.weight, d.skill)):
        req = Requirement(id=d.skill, text=d.skill, kind=Kind.mandatory, category=Category.skill, normalized_skill=d.skill)
        res = _eval_skill(req, profile, cfg)
        total_weight += d.weight
        covered += d.weight * res.credit
        mandatory = len(d.mandatory_job_ids)
        row = {
            "skill": d.skill,
            "credit": res.credit,
            "evidence_type": _best_evidence(res),
            "evidence": [e.label for e in res.evidence[:3]],
            "demand": {"jobs": len(d.job_ids), "mandatory_jobs": mandatory, "preferred_jobs": len(d.job_ids) - mandatory},
        }
        if res.status == "met":
            out["demonstrated"].append(row)
            continue
        status = "partial" if res.status == "partial" else "gap"
        learn = learning.get(d.skill)
        out["items"].append(
            {
                **row,
                "status": status,
                "priority": round(d.weight * (1 - res.credit), 2),
                **guidance(d.skill),
                "next_step": PARTIAL_STEP if status == "partial" else GAP_STEP,
                "learning": {"status": learn[0], "notes": learn[1]} if learn else None,
            }
        )
    out["items"].sort(key=lambda i: (-i["priority"], -i["demand"]["jobs"], i["skill"]))
    out["readiness_percent"] = round(covered / total_weight * 100, 1) if total_weight else None
    return out


def week_starts(today: date, weeks: int) -> list[date]:
    monday = today - timedelta(days=today.weekday())
    return [monday - timedelta(weeks=i) for i in range(weeks - 1, -1, -1)]


def weekly_counts(days: list[date], today: date, weeks: int = 12) -> list[dict[str, Any]]:
    starts = week_starts(today, weeks)
    out = []
    for start in starts:
        end = start + timedelta(days=7)
        out.append({"week_start": start.isoformat(), "count": sum(1 for d in days if start <= d < end)})
    return out
