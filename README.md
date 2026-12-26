# AI Lead Qualification Automation

A design-stage portfolio concept for routing real-estate inquiries to human agents. The proposed workflow focuses on Arabic-language lead qualification and a clear human handoff.

> **Implementation status:** this repository currently contains this README only. It does not include the API, agent, n8n workflow, database schema, tests, or deployment files described in earlier drafts. The workflow below is a proposal, not an implemented system.

## Problem

Real-estate teams may receive inquiries from several channels and need a consistent way to capture buyer intent, budget, location, and urgency. An automation could help prioritize follow-up, while leaving decisions and commitments with staff.

## Proposed workflow

```mermaid
flowchart LR
    W[WhatsApp] --> N[n8n channel adapter]
    F[Web form] --> N
    E[Email] --> N
    N --> A[Lead API]
    A --> G[LLM extraction and classification]
    G --> R[Rules and validation]
    R --> H[Human review and routing]
    R --> D[(Lead store and audit events)]
```

**Proposed trigger:** a new inquiry received through a configured messaging, email, or form integration.

**Proposed data flow:** normalize the incoming message, extract structured fields, validate the model output with deterministic rules, store the lead and decision trace, then route it for human review. A future implementation should define the supported channels, data retention, and escalation behavior explicitly.

**AI role:** extract intent and relevant lead details from Arabic or English text. AI output should be treated as untrusted input and validated before routing. No LLM integration currently exists in this repository.

**External services:** n8n, WhatsApp, email, an LLM API, and a CRM are proposed integrations only. None is configured or connected here.

## Planned capabilities

- Multi-channel intake with deduplication and validation.
- Lead categories and transparent, configurable scoring rules.
- Human review for high-priority or ambiguous inquiries.
- Auditable records and safe handling of prompt-injection attempts.
- Optional CRM synchronization after consent and data-handling requirements are defined.

## Not implemented

There is no installation or run command, API, `.env.example`, dependency manifest, workflow export, or test suite yet. Previous README examples, response payloads, performance claims, feature checkmarks, and CI references should not be treated as verified project behavior.

## Suggested next steps

1. Implement a minimal API and explicit request/response schemas.
2. Add tests for input validation, scoring, safe fallbacks, and human escalation.
3. Add an importable n8n workflow only after the API contract is stable.
4. Document configuration through placeholders in `.env.example`; never commit credentials.
5. Measure latency and classification quality on a consented, representative evaluation set before making performance claims.
