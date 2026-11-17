# Governance

## Who decides

During the first release (R1), the **project owner** is the only maintainer. The project owner:

- answers specification questions and keeps the specification in `docs/` authoritative;
- reviews changes to the sensitive paths listed in
  [docs/06-quality/review.md](docs/06-quality/review.md), in addition to the reviewer agent;
- accepts each milestone and tags releases.

Development agents and other contributors implement the specification. They do not decide product
behaviour; when the specification is wrong, contradictory or silent, they raise a specification
question and the project owner answers it.

## Adding maintainers

The project owner can invite a contributor with a sustained record of reviewed contributions to
become a maintainer. The invitation and the areas the new maintainer reviews are recorded in this
file by a pull request.

## Licence and name

The code is licensed AGPL-3.0-or-later and the documentation CC BY-SA 4.0. Contributions are made
under the Developer Certificate of Origin, so copyright stays with contributors and the project
cannot be relicensed without their agreement. The DataLab name and logo are not covered by the code
licence: a fork must use another name.
