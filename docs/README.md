# ThoughtThread Planning Index

These documents are the durable reference for the proposed ThoughtThread and
Personal Wispr unification. They describe a plan, not completed implementation.

## Current status

- Planning: approved for implementation
- Implementation: in progress on isolated branches
- Repository migration: not started
- Personal Wispr archival: not approved

## Documents

1. [Product and architecture scope](./PRODUCT_AND_ARCHITECTURE.md)
   defines the product boundary, capability relationships, privacy defaults,
   and decisions that are deliberately deferred.
2. [Implementation plan](./IMPLEMENTATION_PLAN.md)
   defines sequencing, deliverables, migration boundaries, and approval gates.
3. [Test and acceptance plan](./TEST_AND_ACCEPTANCE_PLAN.md)
   defines automated coverage, macOS validation, and release criteria.
4. [macOS acceptance run](./MACOS_ACCEPTANCE_RUN.md)
   records the interactive checks required before merging.

## Working decisions

- ThoughtThread is the proposed canonical product and repository.
- Personal Wispr is proposed to become ThoughtThread's dictation capability.
- Read-aloud is a separate capability sharing platform infrastructure.
- ThoughtThread will be always running but microphone-inactive by default.
- Continuous listening and continuous audio recording are not in scope.
- Existing GitHub default branches remain unchanged until an integration is
  validated and explicitly approved.

## Change discipline

Material changes to scope, sequencing, storage, privacy, or repository cutover
should update these documents in the same change that implements the decision.
Implementation progress should be recorded in the phase status table in
`IMPLEMENTATION_PLAN.md`.
