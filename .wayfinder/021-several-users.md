---
id: "021"
title: Several users, sign-in and deployment (#81)
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "000"
blocked_by: []
---

Status: decided 2026-12-25 (see Resolution). Drafted 2026-12-24 from issue #81.

## Question

Should DataFoundry serve several people, with sign-in, separate Workspaces and a deployment other than one person's machine? If not now, does issue #81 stay open?

## What exists now

- **One Workspace.** `data_source.workspace_id` points at the default Workspace, and a DataSource's name is unique within it. No other table has a Workspace, no use case takes one as input, and no command makes a second one.
- **No identity.** No record says who made it. A Verdict, an Approval and a run belong to whoever can reach the app database.
- **The security model assumes one person on one machine.** `docs/THREAT_MODEL.md` trusts the local user and lists "multi-user or network-exposed service" under Not covered. `datafoundry serve` binds `127.0.0.1` only, with no sign-in and no TLS (ADR 0015).
- **Files are local.** Source passwords come from the environment of the process that runs the command. Logs and reports go to the user's home folder, without encryption.
- [Map 000](000-map.md) put sign-in and deployment out of scope, and MD-12 in [the roadmap](../docs/project-reinvention/12_ROADMAP_DECISIONS_AND_RISK_REGISTER.md) recommends no.

## Options

### A. Not planned

Close #81. The seam that exists (`workspace_id` on a DataSource) stays, and nothing is built on it.
- Cost: none. Risk: none that is new. The threat model already says that `serve` must not run on a shared machine.

### B. Several Workspaces for one person, no sign-in

Commands to make, list and select a Workspace, so that one person can keep two projects apart.
- Cost: every use case that finds a DataSource by name needs the Workspace too, in the CLI, the API and the page.
- Risk: it looks like isolation and is none, because anyone who can reach the app database reads every Workspace. A second app database (`DATAFOUNDRY_DATABASE_URL`) already keeps two projects apart, with nothing to build.

### C. The whole proposal

Sign-in, a role for each Workspace, a Workspace check on every record, stored source credentials, TLS, a deployment and its upgrades.
- Cost: the largest item in the backlog. It needs a new threat model and an ADR that replaces ADR 0015.
- Risk: high. A mistake exposes other people's data. It also ends "everything runs locally at $0".

## Recommendation

**A.** Nobody has asked to share an installation, and the project is a portfolio piece first. B gives less than a second app database gives today. C is a different product, and a half-built sign-in is worse than none.

Reopen it when a named person needs to share one installation. That starts with a new map and a new threat model, not with a feature.

## Questions for the maintainer

1. Close #81 as not planned (A), or keep it open at P3 as a reminder?
2. If a second person did need access, would a read-only published report cover it? The release reports on the public site already work that way.

## Resolution

Decided by the maintainer on 2026-12-25.

- **Option A: not planned.** Issue #81 is closed.
- Taken up again only when a named person needs to share one installation, and then with a new map and a new threat model first.
- Question 2, whether a read-only published report would serve a second person, was not answered. Nothing depends on it.
