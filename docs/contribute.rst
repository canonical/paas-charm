.. meta::
   :description: Learn how to contribute to the 12-factor app support documentation and where to find the code contribution guide.

.. _how_to_contribute:

Contribute to this documentation
================================

We believe that everyone has something valuable to contribute,
whether you're a coder, a writer or a tester.
Here's how and why you can get involved:

- **Why join us?** Work with like-minded people, develop your skills,
  connect with diverse professionals, and make a difference.

- **What do you get?** Personal growth, recognition for your contributions,
  early access to new features and the joy of seeing your work appreciated.

- **Start early, start easy**: Dive into code contributions,
  improve documentation, or be among the first testers.
  Your presence matters,
  regardless of experience or the size of your contribution.


The guidelines below will help keep your contributions effective and meaningful.
If you're stuck or have a question about contributing, see
:ref:`Get support <how_to_get_support>` for the best ways to reach us.


Code of conduct
---------------

When contributing, you must abide by the
`Ubuntu Code of Conduct <https://ubuntu.com/community/ethos/code-of-conduct>`_.

Canonical contributor agreement
-------------------------------

Canonical welcomes contributions to the 12-factor app support project. Please check out our
`contributor agreement <https://canonical.com/legal/contributors>`_ if you're interested in contributing to the solution.

Submissions
-----------

If you want to address an issue or a bug in the 12-factor project,
notify in advance the people involved to avoid confusion;
also, reference the issue or bug number when you submit the changes.

- `Fork
  <https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/working-with-forks/about-forks>`_
  our `GitHub repository <https://github.com/canonical/paas-charm>`_
  and add the changes to your fork,
  properly structuring your commits,
  providing detailed commit messages
  and signing your commits.

- Make sure the updated project builds and runs without warnings or errors;
  this includes linting, documentation, code and tests.

- If you are adding a feature that interacts with the filesystem, please include an integration test for it,
  ensuring that it runs as a non-root user. You can add the test in the 'tests/integration/general' folder.

- Submit the changes as a `pull request (PR)
  <https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/proposing-changes-to-your-work-with-pull-requests/creating-a-pull-request-from-a-fork>`_.


Your changes will be reviewed in due time;
if approved, they will be eventually merged.


Describing pull requests
~~~~~~~~~~~~~~~~~~~~~~~~

To be properly considered, reviewed and merged,
your pull request must provide the following details:

- **Title**: Summarize the change in a short, descriptive title.

- **What this PR does**: Describe the problem that your pull request solves.
  Mention any new features, bug fixes or refactoring.

- **Why we need it**: Explain why the change is needed.

- **Checklist**: Complete the items in the checklist relevant to your pull request.

Signing commits
~~~~~~~~~~~~~~~

To improve contribution tracking, we use the
`Canonical contributor license agreement <https://assets.ubuntu.com/v1/ff2478d1-Canonical-HA-CLA-ANY-I_v1.2.pdf>`_
(CLA) as a legal sign-off, and we require all commits to have verified signatures.

Canonical contributor agreement
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

The CLA sign-off is simple line at the
end of the commit message certifying that you wrote it
or have the right to commit it as an open-source contribution.

Verified signatures on commits
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

All commits in a pull request must have cryptographic (verified) signatures.
To add signatures on your commits, follow the
`GitHub documentation <https://docs.github.com/en/authentication/managing-commit-signature-verification/signing-commits>`_.


AI usage
~~~~~~~~

You are free to use any tools you want while preparing your contribution, including
AI, provided that you do so lawfully and ethically. 

Avoid using AI to complete issues marked with "good first issues" label or
`Canonical Open Documentation Academy issues <https://github.com/canonical/open-documentation-academy/issues>`_.
The purpose of these issues is to provide newcomers with opportunities to
contribute to our projects and gain coding and documentation skills. Using AI to
complete these tasks undermines their purpose.

If you use AI to help with your pull requests, be mindful. Avoid submitting contributions
with entirely AI-generated documentation. The human aspect of documentation is
important to us, and that includes tone, syntax, perspectives, and the
occasional typo. 

Some examples of valid AI assistance includes:

* Checking for spelling or grammar errors
* Drafting plans or outlines
* Checking that your contribution aligns with the Canonical style guide

We have created instructions and tools that you can provide AI while preparing
your contribution in `copilot-collections <https://github.com/canonical/copilot-collections>`_: 

* `Documentation instructions <https://github.com/canonical/copilot-collections/tree/main/assets/instructions/documentation>`_
* `Documentation skills <https://github.com/canonical/copilot-collections/tree/main/skills>`_

While it isn't necessary to use ``copilot-collections`` while preparing your
contribution, these files contain details about our documentation standards and
practices that will help the AI avoid common pitfalls when interacting with our
projects. By using these tools, you can avoid longer review times and nitpicks.

If you choose to use AI, please disclose this information to us by indicating
AI usage in the PR description (for instance, marking the checklist item about
AI usage). You don't need to go into explicit details about how and where you used AI.

Avoid submitting contributions that you don't fully understand.
You are responsible for the entire contribution, including the AI-assisted portions.
You must be willing to engage in discussion and respond to any questions, comments,
or suggestions we may have.

Contributing code
-----------------

Guidance for contributing code to ``paas-charm`` lives in
`CONTRIBUTING.md <https://github.com/canonical/paas-charm/blob/main/CONTRIBUTING.md>`_
in the repository, next to the code it describes. It covers setting up a development
environment, formatting and linting, running unit and integration tests, and the
changelog.

Contributing to the documentation
---------------------------------

The documentation is stored in the ``docs`` directory of the repository.
It's built with the `Canonical Sphinx stack
<https://canonical-starter-pack.readthedocs-hosted.com/dev/>`_
and hosted on `Read the Docs <https://about.readthedocs.com/>`_.

Before you start
~~~~~~~~~~~~~~~~

Some files in this repository are generated and kept up to date from the
`platform-engineering-documentation-files
<https://github.com/canonical/platform-engineering-documentation-files>`_
template with `Copier <https://copier.readthedocs.io/>`_.
Check who owns a file before you edit it:

.. list-table::
   :header-rows: 1
   :widths: 40 60

   * - Path
     - Owner
   * - ``docs/conf.py``
     - Copier (templated). Change project values with ``copier update --data``;
       see :ref:`contribute_copier`.
   * - ``docs/Makefile``, ``docs/requirements.txt``, ``docs/.gitignore``
     - Copier (static)
   * - ``docs/_dev/``
     - Copier (static)
   * - ``.readthedocs.yaml``
     - Copier (static)
   * - ``docs/_static/js/overwrite_links.js``
     - Copier creates it, but never overwrites it afterwards
   * - ``.copier-answers.yml``
     - Generated by Copier. Never edit it by hand.
   * - ``docs/redirects.txt``
     - You. Copier creates it, but never overwrites it afterwards.
   * - All other files in ``docs/``, including ``*.rst`` and ``*.md`` pages
     - You

Changes that you make to Copier-owned files are overwritten or produce merge
conflicts the next time the template is applied.

Edit the documentation
~~~~~~~~~~~~~~~~~~~~~~

For syntax help and guidelines,
refer to the `Canonical style guides
<https://canonical-documentation-with-sphinx-and-readthedocscom.readthedocs-hosted.com/style-guide/>`_.

In structuring,
the documentation employs the `Diátaxis <https://diataxis.fr/>`_ approach.
Put new pages in the section that matches their purpose: ``tutorial/``,
``how-to/``, ``reference/`` or ``explanation/``, and add them to the
``toctree`` of that section's ``index.rst``.

Write new pages in reStructuredText (``.rst``), like the rest of the
documentation. The changelog is the only page written in
`MyST Markdown <https://myst-parser.readthedocs.io/>`_.

How to refer to the project
~~~~~~~~~~~~~~~~~~~~~~~~~~~

When you contribute documentation to the project, refer to the tooling as
"12-factor app support" or "12-factor framework support". If you contribute
to the documentation on `Charmcraft <https://github.com/canonical/charmcraft/>`_
or `Rockcraft <https://github.com/canonical/rockcraft/>`_, specify that the
tooling is natively supported in Charmcraft or Rockcraft respectively.

Optionally, if you are contributing documentation that's specific to a single
framework (such as Flask), you can refer to the tooling as
"Flask app support" or "Flask framework support". 

The changelog
~~~~~~~~~~~~~

The changelog is published as a page of this documentation. Edit
``docs/changelog.md``; the ``CHANGELOG.md`` file in the repository root is a
symbolic link to it.

When you edit the changelog:

- Add your entry under the ``## [Unreleased]`` heading, using the same
  ``* <type>: <description>`` style as the existing entries.
- Write it in MyST Markdown, not reStructuredText.
- Keep the ``myst: html_meta`` front matter, the
  ``<!-- vale Canonical.007-Headings-sentence-case = NO -->`` comment and the
  ``(changelog)=`` label at the top of the file.

Build and check locally
~~~~~~~~~~~~~~~~~~~~~~~

From the ``docs`` directory, build the documentation and serve it with live
reload:

.. code-block:: bash

   make run

To build it once without serving it, run ``make html``. The build treats
warnings as errors and writes them to ``docs/_dev/warnings.txt``.

Documentation checks that run on your PR
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The documentation checks run on every pull request, including pull requests
that only change code. Run the same checks locally from the ``docs`` directory
before you submit your changes:

.. list-table::
   :header-rows: 1
   :widths: 35 35 30

   * - Check
     - When it runs
     - Local command
   * - Spelling
     - Every pull request
     - ``make spelling``
   * - Inclusive language
     - Every pull request
     - ``make woke``
   * - Links
     - Every pull request
     - ``make linkcheck``
   * - Markdown style
     - Every pull request
     - ``make lint-md``
   * - Removed URLs
     - Every pull request
     - None (CI only); see :ref:`contribute_redirects`
   * - Style (Vale)
     - Weekly, not on pull requests
     - ``make vale``
   * - Accessibility (pa11y)
     - Not in CI
     - ``make pa11y-install``, then ``make pa11y``

Vale doesn't block your pull request, but run ``make vale`` locally anyway; to
check a single file, pass ``CHECK_PATH``, for example
``make vale CHECK_PATH=contribute.rst``. If the spelling check flags a
legitimate term, add it to ``docs/.custom_wordlist.txt``. The accessibility
check needs ``npm`` and a built site.

.. _contribute_copier:

Update Copier-managed files
~~~~~~~~~~~~~~~~~~~~~~~~~~~

A scheduled workflow, ``.github/workflows/sync_docs_template.yaml``, runs
``copier update`` every Monday and opens a pull request when the template has
changed. Most template updates arrive this way, so you rarely need to run
Copier yourself.

To change a project value that the template renders into ``docs/conf.py``,
such as ``project`` or ``matrix``, don't edit ``conf.py`` or
``.copier-answers.yml`` directly. Instead, run ``copier update`` with the new
value from the repository root:

.. code-block:: bash

   copier update --data matrix="https://matrix.to/#/#example:ubuntu.com"

``copier update`` performs a three-way merge between the template and your
files. When it can't merge a change, it writes conflict markers
(``<<<<<<< before updating``, ``=======``, ``>>>>>>> after updating``) into the
file. A ``conf.py`` with conflict markers isn't valid Python, so the build fails
until you resolve them. Resolve the markers, run ``make html`` and commit the
result. The automated pull request leaves conflicts inline in the same way.

For more details, see `Update a downstream repository
<https://github.com/canonical/platform-engineering-documentation-files/blob/main/docs/how-to/update-downstream-repo.md>`_
and `Managed files
<https://github.com/canonical/platform-engineering-documentation-files/blob/main/docs/reference/managed-files.md>`_
in the template repository.

.. _contribute_redirects:

Moves, redirects and removed URLs
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

When you move, rename or delete a page, add a redirect to
``docs/redirects.txt`` in the same commit. A CI check fails pull requests that
remove a published URL without a redirect.

Each line of ``redirects.txt`` maps an old path to a new one, relative to the
``docs`` directory and without a file extension:

.. code-block:: text

   how-to/contribute contribute

- The old path must not exist as a page anymore, and the new path must exist.
- Redirects work for whole pages only, not for sections within a page.
- Each old path can appear only once; a duplicate breaks the build.
- When you move a page that is already the target of a redirect, update the
  existing line to point to the new location.

Canonical Open Documentation Academy
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The Canonical Open Documentation Academy (CODA) is a place where writers and
developers give hands-on help and mentoring to anyone wanting to participate
in open source. It's an initiative led by the documentation team at Canonical.

CODA provides:

* A space to debut in the open source community
* Guidance in choosing a first task in an open source project
* Direct support for contributions in open source projects
* Skill development in documentation and writing

Contributors gain experience with open source software, add to their professional
portfolio, connect with like-minded people, and receive recognition for giving back.

We contribute `issues <https://github.com/canonical/open-documentation-academy/issues>`_
to the CODA repository that you can volunteer for and complete. These issues touch
documentation in this repository, `canonical/rockcraft <https://github.com/canonical/rockcraft>`_,
and `canonical/charmcraft <https://github.com/canonical/charmcraft>`_. Before submitting your
changes, review and follow the contributing guidelines in the specific repository.
