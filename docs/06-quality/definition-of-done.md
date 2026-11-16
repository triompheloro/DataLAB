# Definition of done

A work package, a milestone and a release are each done only when every line of their checklist
is true. The pull request template reproduces the work package checklist; the author ticks each
line or writes "not applicable" with the reason.

## Work package

### Scope

- [ ] It implements exactly the requirements listed in the work package, no more. Anything
      discovered outside its scope is reported as an issue, not fixed in passing.
- [ ] It follows the specification. Where the specification was wrong, ambiguous or silent, the
      author stopped and raised a **specification question** ([review.md](review.md)); the answer
      is recorded in the specification by the same pull request or an earlier one.
- [ ] No placeholder remains: no stub that pretends to work, no "to do" without an issue number,
      no disabled test, no commented-out code.

### Tests

- [ ] Every requirement and acceptance criterion of the work package has at least one passing test
      that cites its identifier.
- [ ] For core areas, tests were committed before the implementation
      ([test-strategy.md](test-strategy.md)).
- [ ] Failure paths are tested: invalid input, missing permission, unavailable dependency.
- [ ] Coverage thresholds hold.
- [ ] The tests fail when the implementation is broken on purpose (the author checked at least the
      main one).

### Contracts

- [ ] New or changed endpoints match [resources.md](../05-api/resources.md) and
      [conventions.md](../05-api/conventions.md); the generated OpenAPI file and TypeScript client
      are committed and current.
- [ ] Document schemas, chart and step schemas are updated with a migration and a fixture of the
      previous version when they change.
- [ ] Database changes come with a migration that runs forward on the previous release's data.

### Security

- [ ] Every new endpoint has its row in the authorisation matrix and its audit event.
- [ ] Every new input is validated by a schema with bounds.
- [ ] No secret, token or data value is logged or returned in an error.
- [ ] If the change adds a listener, a token kind, a sandbox kind, a parser of user files, a
      connector or an outgoing connection: the threat model is updated
      ([threat-model.md](../04-security/threat-model.md)).
- [ ] New dependencies pass the licence and vulnerability checks, are pinned, and are justified in
      the pull request (why needed, why this one).

### User interface (when the work package has one)

- [ ] It matches the screen specification (`SCR-…`) and uses only design-system components and
      tokens.
- [ ] All text comes from translation files, in English and French.
- [ ] Usable by keyboard alone; no automatic accessibility violation; both themes.
- [ ] Loading, empty, error and no-permission states exist and are tested.
- [ ] Works with a second editor present where the screen is an editor.

### Operations

- [ ] New configuration is documented with its default in `datalab.env.example` and the
      administrator guide.
- [ ] Health checks, metrics and logs cover the new behaviour where it can fail in production.
- [ ] It works offline: no request leaves the deployment.

### Documentation

- [ ] User-visible behaviour is described in the in-application help, in English and French.
- [ ] Public functions, endpoints and configuration have reference documentation.
- [ ] A decision that changes the architecture has a decision record.
- [ ] The change log has an entry under "Unreleased" when users or operators can notice the change.

### Process

- [ ] `just check` passes locally; every required check passes in continuous integration.
- [ ] Commits and the pull request follow [conventions.md](conventions.md) and cite the work
      package.
- [ ] Reviewed and approved as [review.md](review.md) requires for the paths touched.

## Milestone

A milestone of the [release plan](../01-requirements/release-plan.md) is done when:

- [ ] Every work package of the milestone is done.
- [ ] The requirement coverage report shows every requirement of the milestone with a passing
      test.
- [ ] The end-to-end tests of the user stories the milestone completes pass on all three browser
      engines.
- [ ] The nightly suites (security, performance, upgrade, restore) are green for three
      consecutive nights.
- [ ] No open defect of severity "blocking" or "major" (see below); known minor defects are listed.
- [ ] The threat model was reviewed against what was built.
- [ ] A fresh installation from the built images succeeds with the documented single command, and
      the milestone's demonstration script (the user stories, played by hand) works on it.
- [ ] The project owner has accepted the milestone ([review.md](review.md)).
- [ ] A milestone report is written: what was delivered, deviations from the specification,
      measured performance, known defects, risks for the next milestone.

## Release

In addition to the last milestone:

- [ ] The release gate of [compliance.md](../04-security/compliance.md) passes.
- [ ] Performance targets are verified on the reference dataset, or the release notes state
      exactly what was verified on which hardware.
- [ ] Upgrade from the previous minor release and rollback are tested; backup and restore are
      tested.
- [ ] Images are signed, the bill of materials and third-party notices are generated, the build is
      reproduced.
- [ ] Release notes, upgrade notes and the administrator guide are current, in English and French.
- [ ] The offline installation archive installs on a machine without internet access.

## Defect severity

| Severity | Meaning | Rule |
|---|---|---|
| Blocking | Data loss, wrong numbers, security flaw, the product cannot be installed or started | Fixed before anything else; blocks milestone and release |
| Major | A requirement of the milestone does not work and has no reasonable workaround | Blocks milestone and release |
| Minor | A requirement works with a flaw or a workaround exists | Listed; scheduled |
| Cosmetic | Appearance or wording | Listed |

Wrong numbers are always blocking: a result that differs from the specification's definition is
never a minor defect, however small the difference.
