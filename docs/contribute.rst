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


Code of conduct
---------------

When contributing, you must abide by the
`Ubuntu Code of Conduct <https://ubuntu.com/community/ethos/code-of-conduct>`_.

Canonical contributor agreement
-------------------------------

Canonical welcomes contributions to the 12-factor app support project. Please check out our
`contributor agreement <https://canonical.com/legal/contributors>`_ if you're interested in contributing to the solution.

Contributing code
-----------------

Guidance for contributing code to ``paas-charm`` lives in
`CONTRIBUTING.md <https://github.com/canonical/paas-charm/blob/main/CONTRIBUTING.md>`_
in the repository, next to the code it describes. It covers setting up a development
environment, formatting and linting, running unit and integration tests, the changelog,
submitting and describing pull requests, signing commits, and using AI for code
contributions.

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

Documentation
-------------

The documentation is stored in the ``docs`` directory of the repository.
It is based on the `Canonical starter pack
<https://canonical-starter-pack.readthedocs-hosted.com/dev/>`_
and hosted on `Read the Docs <https://about.readthedocs.com/>`_.

For syntax help and guidelines,
refer to the `Canonical style guides
<https://canonical-documentation-with-sphinx-and-readthedocscom.readthedocs-hosted.com/style-guide/>`_.

In structuring,
the documentation employs the `Diátaxis <https://diataxis.fr/>`_ approach.

To run the documentation locally before submitting your changes:

.. code-block:: bash

   make run


Automatic checks
~~~~~~~~~~~~~~~~

GitHub runs automatic checks on the documentation
to verify spelling, validate links and suggest inclusive language.

You can (and should) run the same checks locally:

.. code-block:: bash

   make spelling
   make linkcheck
   make woke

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

.. seealso::

  :external+open-documentation-academy:doc:`Get started as a CODA contributor <docs/howto/get-started/index>`
