<!-- Title in the commit format: type(scope): subject. Tick each line, or write "not applicable"
and the reason after it. The "Pull request form" check verifies this. -->

## Work package

WP-…: link to its sheet. Requirements:

## What changed

## How it was verified

| Acceptance criterion | Result |
|---|---|

## Not done, and why

## Specification questions raised

## Next work package should know

## Checklist (docs/06-quality/definition-of-done.md)

### Scope
- [ ] It implements exactly the requirements listed in the work package, no more
- [ ] Specification gaps were raised as specification questions; answers are in the specification
- [ ] No placeholder: no stub that pretends to work, no "to do" without an issue, no disabled test

### Tests
- [ ] Every requirement and acceptance criterion has a passing test citing its identifier
- [ ] Core areas: tests were committed before the implementation
- [ ] Failure paths are tested: invalid input, missing permission, unavailable dependency
- [ ] Coverage thresholds hold
- [ ] The main tests fail when the implementation is broken on purpose

### Contracts
- [ ] Endpoints match resources.md and the API conventions; OpenAPI file and client are current
- [ ] Changed document, chart or step schemas have a migration and a fixture of the previous version
- [ ] Database changes have a migration that runs forward on the previous release's data

### Security
- [ ] Every new endpoint has its authorisation matrix rows and its audit event
- [ ] Every new input is validated by a schema with bounds
- [ ] No secret, token or data value is logged or returned in an error
- [ ] The threat model is updated for a new listener, token, sandbox, parser, connector or outgoing connection
- [ ] New dependencies pass the licence and vulnerability checks, are pinned and justified

### User interface
- [ ] It matches the screen specification and uses only design-system components and tokens
- [ ] All text comes from the translation files, in English and French
- [ ] Usable by keyboard alone; no automatic accessibility violation; both themes
- [ ] Loading, empty, error and no-permission states exist and are tested
- [ ] Works with a second editor present

### Operations
- [ ] New configuration is documented with its default
- [ ] Health checks, metrics and logs cover the new behaviour
- [ ] It works offline

### Documentation
- [ ] User-visible behaviour is in the in-application help, in English and French
- [ ] Public functions, endpoints and configuration have reference documentation
- [ ] An architecture change has a decision record
- [ ] The change log has an entry under "Unreleased"

### Process
- [ ] `just check` passes locally; every required check passes
- [ ] Commits follow the conventions, are signed off and cite the work package
