# Contributing

This document explains the processes and practices recommended for contributing code
to `paas-charm`, the library behind 12-factor app support.

To contribute to the documentation, see
[Contribute to this documentation](https://canonical.com/juju/docs/12-factor/latest/contribute/)
(source: [`docs/contribute.rst`](docs/contribute.rst)). Code contribution guidance lives here,
next to the code, so that it's visible in the repository and on GitHub.

## Overview

- Generally, before developing enhancements to this charm, you should consider [opening an issue](https://github.com/canonical/paas-charm/issues) explaining your use case.
- If you would like to chat with us about your use-cases or proposed implementation, you can reach
  us at [Canonical Matrix public channel](https://matrix.to/#/#charmhub-charmdev:ubuntu.com)
  or [Discourse](https://discourse.charmhub.io/).
- Familiarizing yourself with the [Juju documentation](https://documentation.ubuntu.com/juju/3.6/howto/manage-charms/)
  will help you a lot when working on new features or bug fixes.
- All enhancements require review before being merged. Code review typically examines
  - code quality
  - test coverage
  - user experience for Juju operators of this charm.
- Once your pull request is approved, we squash and merge your pull request branch onto
  the `main` branch. This creates a linear Git commit history.
- For further information on contributing, please refer to our
  [Contributing Guide](https://github.com/canonical/is-charms-contributing-guide).

## Code of conduct

When contributing, you must abide by the
[Ubuntu Code of Conduct](https://ubuntu.com/community/ethos/code-of-conduct).

## Releases and versions

This project uses [semantic versioning](https://semver.org/);
major releases occur once or twice a year.

### Changelog

Please ensure that any new feature, fix, or significant change is documented by
adding an entry under the `## [Unreleased]` heading of the
[changelog](docs/changelog.md). Edit `docs/changelog.md` directly: the root
`CHANGELOG.md` is a symbolic link to it. The changelog is also published as part of
the documentation, so see
[Contribute to this documentation](https://canonical.com/juju/docs/12-factor/latest/contribute/)
for the formatting rules that apply to it.

To learn more about changelog best practices, visit [Keep a Changelog](https://keepachangelog.com/).

## Submissions

If you want to address an issue or a bug in this project,
notify in advance the people involved to avoid confusion;
also, reference the issue or bug number when you submit the changes.

- [Fork](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/working-with-forks/about-forks)
  our [GitHub repository](https://github.com/canonical/paas-charm)
  and add the changes to your fork, properly structuring your commits,
  providing detailed commit messages and signing your commits.
- Make sure the updated project builds and runs without warnings or errors;
  this includes linting, documentation, code and tests.
- If you are adding a feature that interacts with the filesystem, please include an
  integration test for it, ensuring that it runs as a non-root user. Add the test to the
  `tests/integration/general/` directory.
- Submit the changes as a
  [pull request (PR)](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/proposing-changes-to-your-work-with-pull-requests/creating-a-pull-request-from-a-fork).

Your changes will be reviewed in due time; if approved, they will be eventually merged.

### Describing pull requests

To be properly considered, reviewed and merged,
your pull request must provide the following details:

- **Title**: Summarize the change in a short, descriptive title.
- **What this PR does**: Describe the problem that your pull request solves.
  Mention any new features, bug fixes or refactoring.
- **Why we need it**: Explain why the change is needed.
- **Checklist**: Complete the items in the checklist relevant to your pull request.

### AI

You are free to use any tools you want while preparing your contribution, including
AI, provided that you do so lawfully and ethically.

Avoid using AI to complete issues tagged with the "good first issues" label or
[Canonical Open Documentation Academy issues](https://github.com/canonical/open-documentation-academy/issues).
The purpose of these issues is to provide newcomers with opportunities to contribute
to our projects and gain coding and documentation skills. Using AI to complete these
tasks undermines their purpose.

We have created instructions and tools that you can provide AI while preparing your contribution: [`copilot-collections`](https://github.com/canonical/copilot-collections)

While it isn't necessary to use `copilot-collections` while preparing your
contribution, these files contain details about our quality standards and
practices that will help the AI avoid common pitfalls when interacting with
our projects. By using these tools, you can avoid longer review times and nitpicks.

If you choose to use AI, please disclose this information to us by indicating
AI usage in the PR description (for instance, marking the checklist item about
AI usage). You don't need to go into explicit details about how and where you used AI.

Avoid submitting contributions that you don't fully understand.
You are responsible for the entire contribution, including the AI-assisted portions.
You must be willing to engage in discussion and respond to any questions, comments,
or suggestions we may have.

### Signing commits

To improve contribution tracking,
we use the [Canonical contributor license agreement](https://assets.ubuntu.com/v1/ff2478d1-Canonical-HA-CLA-ANY-I_v1.2.pdf)
(CLA) as a legal sign-off, and we require all commits to have verified signatures.

#### Canonical contributor agreement

Canonical welcomes contributions to the 12-Factor app support project. Please check out our
[contributor agreement](https://ubuntu.com/legal/contributors) if you're interested in contributing to the solution.

The CLA sign-off is simple line at the
end of the commit message certifying that you wrote it
or have the right to commit it as an open-source contribution.

#### Verified signatures on commits

All commits in a pull request must have cryptographic (verified) signatures.
To add signatures on your commits, follow the
[GitHub documentation](https://docs.github.com/en/authentication/managing-commit-signature-verification/signing-commits).

## Develop

To make contributions to this charm, you'll need a working
[development setup](https://documentation.ubuntu.com/juju/latest/howto/manage-your-juju-deployment/set-up-your-juju-deployment-local-testing-and-development/).

The code for this charm can be downloaded as follows:

```
git clone https://github.com/canonical/paas-charm
```

This project uses [uv](https://docs.astral.sh/uv/) to manage its Python
dependencies and [tox](https://tox.wiki/) (via the `tox-uv` plugin) to run its
test environments. Install `uv` first, then install `tox`:

```shell
uv tool install tox --with tox-uv
```

Dependencies are declared in `pyproject.toml` and pinned in `uv.lock`. To create
a development environment for a given dependency group and run commands inside it
directly with `uv`:

```shell
uvx tox -e unit
```

Alternatively, you can use the environments created by `tox`:

```shell
uvx tox --notest -e unit
source .tox/unit/bin/activate
```

Integration tests run locally through [`canonical/charm-ci`](https://github.com/canonical/charm-ci)
(the `opcli` CLI plus [spread](https://github.com/canonical/spread)), the same path CI uses.
Install `opcli` and the rest of the local development tooling:

```shell
sudo snap install astral-uv --classic
uv tool install "opcli[cli] @ git+https://github.com/canonical/charm-ci.git"
export PATH="$HOME/.local/bin:$PATH"
opcli install all       # gh, spread, concierge, lxd, charmcraft, rockcraft, snapcraft, ...
opcli install doctor    # verify the environment
```

Whenever you change dependencies in `pyproject.toml`, regenerate and commit the
lock file with `uv lock`.

### Test

This project uses `tox` (via the `tox-uv` plugin) for managing test environments.
Each environment installs its dependencies from the matching group in
`pyproject.toml` using `uv`. There are some pre-configured environments
that can be used for linting and formatting code when you're preparing contributions to the charm:

- `uvx tox`: Runs all of the basic checks (`lint`, `unit`, `static`, and `coverage-report`).
- `uvx tox -e fmt`: Runs formatting using `black` and `isort`.
- `uvx tox -e lint`: Runs a range of static code analysis to check the code.
- `uvx tox -e static`: Runs other checks such as `bandit` for security issues.
- `uvx tox -e unit`: Runs the unit tests.

To run a single unit test, pass its node ID after `--`:

```shell
uvx tox -e unit -- tests/unit/flask/test_charm.py::test_flask_pebble_layer
```

#### Integration tests

Integration tests run locally through `canonical/charm-ci` (`opcli` + `spread`), the same
way they run in CI. You must build the artifacts first, because
[`tests/integration/conftest.py`](tests/integration/conftest.py) reads `artifacts.build.yaml`.

Test modules live under `tests/integration/`, grouped by framework (for example,
`tests/integration/flask/`), with cross-framework tests in `tests/integration/general/`
and integration-specific tests in `tests/integration/integrations/`.
The `tests/integration-juju3/` and `tests/integration-juju4/` names used below are
spread suites defined in [`spread.yaml`](spread.yaml), not directories:

- `tests/integration-juju3/` runs every test discovered under `tests/integration/` with Juju 3.
- `tests/integration-juju4/` runs a smaller, explicitly listed set of modules with Juju 4 and
  skips tests marked `juju4_incompatible`. When you add a module that should run on Juju 4,
  add it to this suite in `spread.yaml`.

The recommended flow runs the tests on a local LXD VM, mirroring CI:

- `opcli artifacts build`: Builds charms/rocks -> artifacts.build.yaml.
- `opcli spread run -- -list`: Lists the integration tests.
- `opcli spread run -- -v -debug integration-test-local:ubuntu-24.04:tests/integration/run:<test_name>`: Runs a single test with debugging.

For faster iteration you can run pytest directly against the current host:

- `opcli artifacts build`: Builds charms/rocks -> artifacts.build.yaml.
- `opcli env provision`: Provisions the environment using [Concierge](https://github.com/canonical/concierge).
- `opcli artifacts push-images --missing-registry deploy`: Pushes rocks to the local registry.
- `opcli pytest run --suite tests/integration-juju3/ -- -k "test_name"`: Runs a single test with Juju 3.

To run the test with Juju 4 instead, use `--suite tests/integration-juju4/`.

See the [charm-ci README](https://github.com/canonical/charm-ci) for the full reference.

### Code structure

- **Check linked code elements**:
  Check that coupled code elements, files and directories are adjacent.
  For instance, store test data close to the corresponding test code.
- **Group variable declaration and initialization**:
  Declare and initialize variables together
  to improve code organization and readability.
- **Split large expressions**:
  Break down large expressions into smaller self-explanatory parts.
  Use multiple variables where appropriate to make the code more understandable
  and choose names that reflect their purpose.
- **Use blank lines for logical separation**:
  Insert a blank line between two logically separate sections of code.
  This improves its structure and makes it easier to understand.
- **Avoid nested conditions**:
  Avoid nesting conditions to improve readability and maintainability.
- **Remove dead code and redundant comments**:
  Drop unused or obsolete code and comments.
  This promotes a cleaner code base and reduces confusion.
- **Normalize symmetries**:
  Treat identical operations consistently, using a uniform approach.
  This also improves consistency and readability.

## Add an integration

There are a few recommended steps to add a new integration which we'll go
through below.

1. Please write a proposal on the
  [charm topic on Discourse](https://discourse.charmhub.io/c/charm/41). This
  should cover things like:

- The integration you intend add.
- For each of the frameworks that PaaS Charm supports:

  - The commonly used package(s) to make use of the integration.
  - The environment variables, configuration etc. that would be made available
      to the app.
  - An example for how to use the integration within an app.

- The proposed implementation in `paas-app`. Take a look at
    [`charm.py`](src/paas_charm/_gunicorn/charm.py) for `gunicorn` based
    frameworks for integration examples.

1. Update the
  [reference](https://canonical-charmcraft.readthedocs-hosted.com/en/stable/reference/extensions/)
  with the new integration
1. Raise a pull request to this repository adding support for the integration.
1. Add a commented entry for `requires` to all the relevant Charmcraft
  [templates](https://github.com/canonical/charmcraft/tree/main/charmcraft/templates)
  for the new integration

## Add a framework

The [How to add a new framework](https://canonical.com/juju/docs/12-factor/latest/how-to/add-new-framework/)
guide is the source of truth for the process: describing your use case, getting the
work onto the roadmap, and the order of implementation across Rockcraft, `paas-charm`
and Charmcraft. Read it first. If it disagrees with this section, the guide wins.

The steps below cover the technical work for each repository.

1. Please write a proposal on the
  [charm topic on Discourse](https://discourse.charmhub.io/c/charm/41). This
  should cover things like:

  - The programming language and framework you are thinking of
  - Create an example `rockcraft.yaml` file and build a working OCI image. To
      see an example for `flask`, install Rockcraft and run
      `rockcraft init --profile flask-framework` and run
      `rockcraft expand-extensions` and inspect the output.
  - Create an example `charmcraft.yaml` file and build a working charm. To see
      an example for `flask`, install Charmcraft and run
      `charmcraft init --profile flask-framework` and run
      `charmcraft expand-extensions` and inspect the output.
  - How the configuration options of the charm map to environment variables,
      configurations or another method of passing the information to the app
  - The requirements and conventions for how users need to configure their app
      to work with PaaS Charm
  - Which web server to use

1. Raise a pull request to [rockcraft](https://github.com/canonical/rockcraft)
  adding a new extension and profile for the framework. This is the flask
  [profile](https://github.com/canonical/rockcraft/blob/fdd2dee18c81b12f25e6624a5a48f9f1ac9fdb90/rockcraft/commands/init.py#L79)
  and
  [extension](https://github.com/canonical/rockcraft/blob/fdd2dee18c81b12f25e6624a5a48f9f1ac9fdb90/rockcraft/extensions/gunicorn.py#L176).
  The OCI image should work standalone, not just with the charm for the
  framework.
1. Raise a pull request to this repository adding a new parent class that can be
  used by the app charms. The following is the
  [example for flask](src/paas_charm/flask/charm.py).
1. Raise a pull request to
  [charmcraft](https://github.com/canonical/charmcraft) adding a new extension
  and profile for the framework. This is the flask
  [profile](https://github.com/canonical/charmcraft/tree/main/charmcraft/templates/init-flask-framework)
  and
  [extension](https://github.com/canonical/charmcraft/blob/b6baa10566e3f3933cbd42392a0fe62cc79d2b6b/charmcraft/extensions/gunicorn.py#L167).
