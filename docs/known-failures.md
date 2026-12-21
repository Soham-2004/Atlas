# Known failures and limits

## KF-01: Contract scores do not measure model quality

The offline graph uses scripted outputs. A separate live run must measure model omissions, edits, tokens and latency.

## KF-02: The contract corpus is not independent held-out data

The implementation agent authored the generator and knows its templates. An independent reviewer must freeze the claim-bearing set.

## KF-03: No production Slack connection

Part 4 writes to a local SQLite sandbox. The project has no Slack credential, OAuth flow or network client.

## KF-04: No multi-user identity layer

The runtime accepts recorded actor IDs but does not authenticate contributors, managers or policy approvers.

## KF-05: The canonical graph connection is local

The **Live graph** view executes the canonical Python LangGraph through a local HTTP bridge and durable SQLite checkpoint. The hosted Cloudflare worker cannot start that local Python process. Its D1 handler still mirrors the deterministic authority contract.

## KF-06: Schedule impact uses a constrained critical-path model

The impact engine shifts affected dates and follows prerequisites. It does not level shared resources or model calendars.

## KF-07: Reply closure depends on model classification

Deterministic checks verify sender, evidence and confidence after classification. A poor classifier can still miss a valid answer.

## KF-08: Communication windows use UTC

Policies lack recipient time zones and holiday calendars. A production policy engine needs both.

## KF-09: One event produces one re-plan proposal

The beta does not batch several near-simultaneous findings into one cross-event revision.

## KF-10: No production project-system integration

The product does not read or write Jira, Linear, email, Teams, calendars or workplace records.

## KF-11: Project onboarding is template-bound

The local live graph can start software-release, research-delivery and event-launch templates. It does not yet accept a free-form assignment or generate fixture-independent model output. The hosted demo still starts from the software-release episode.

## KF-12: Calendar days only

The schedule compares calendar dates. It does not adjust targets for holidays, weekends or individual working hours.
