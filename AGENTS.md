# Project maintenance

Use the [Daedalus Dynamo maintainer](skills/daedalus-dynamo-maintainer/SKILL.md)
for log-driven maintenance, deployment simplification, and NVIDIA updates that
affect this project's model recipes. Run it on invocation.

# User preferences for infrastructure work

- Preserve existing working LAN endpoints, fixed NodePorts, ingress routes, and
  connections between services when reviewing or hardening this user's systems.
- Broad permission to remediate security issues does not authorize breaking
  existing client access. Inventory current endpoints and dependent consumers
  before changing network exposure, source allowlists, authentication, or ports.
- The home LAN includes ordinary clients and services, not only Kubernetes nodes
  and the NAS. Do not restrict a LAN-facing endpoint to node/NAS addresses.
- Prefer compatible security changes. If a change requires breaking compatibility,
  explain the concrete impact and obtain explicit approval before applying it.
- Back up the relevant configuration and preserve a quick rollback. Verify actual
  client paths, including a non-node LAN source and application/API functionality;
  checks from allowlisted cluster nodes alone are insufficient.
- Update durable configuration alongside live fixes so later upgrades or replay
  scripts cannot reintroduce the regression.
- On 2026-10-20 the user explicitly stated that breaking these working connections
  during remediation was unacceptable. Treat that as a standing requirement.

# User preferences for documents

- Never use ChatGPT Pages, Spaces, or Dots for this user's documents.
- Create documents as local Markdown files and provide their filesystem links.
- On 2026-10-22 the user explicitly prohibited Spaces and Dots. This standing
  preference overrides any skill default that would create a hosted document.
