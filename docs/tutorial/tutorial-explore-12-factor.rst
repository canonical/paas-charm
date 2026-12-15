.. _tutorial-explore-12-factor:

.. meta::
    :description: Explore how the Flask framework extension applies the 12-factor
        app principles in Rockcraft and Charmcraft, from project requirements
        to the generated rock and charm.

Explore 12-factor app support with the Flask extension
======================================================

The 12-factor app methodology is a set of best practices for building web
applications that are scalable, maintainable, and deployable. The
:ref:`12-factor app support <explanation>` in Rockcraft and Charmcraft turns
those practices into **extensions**, one to build a container image, and
another that builds the software operator that manages the image. From there,
Juju deploys and manages the application on a Kubernetes cloud, where the
charming ecosystem provides everything needed for operating the app.

In this tutorial, you'll see what those extensions do. You'll start from an
empty directory, let the ``flask-framework`` extension tell you what it
expects from a Flask project, meet those expectations, and then read the rock
and charm definitions that the extension generates for you. By the end, you'll
know which parts of the 12-factor methodology the tooling handles, which parts
it leaves to you, and where each piece lives.

.. vale off

.. mermaid::

    flowchart LR
    %% -- Styling Classes --
    classDef nodeBox fill:#fff,stroke:#666,stroke-width:2px,color:#333,rx:5,ry:5,text-align:center;
    classDef groupContainer fill:none,stroke:#7c4dff,stroke-width:2px,stroke-dasharray: 5 5,color:#333,font-size:12px;
    classDef tutorialContainer fill:none,stroke:#e95420,stroke-width:2px,color:#e95420,font-size:13px,font-weight:bold;

    %% -- Main Flow Styling --
    linkStyle default stroke:#7c4dff,stroke-width:2px,fill:none;

    U((&nbsp;&nbsp;&nbsp;&nbsp;User&nbsp;&nbsp;&nbsp;&nbsp;)):::nodeBox

    subgraph Tutorial ["This tutorial"]
        direction LR

        %% -- Phase 1 --
        subgraph S1 ["INITIALIZE"]
            direction TB
            C1((Charmcraft &<br/>Rockcraft)):::nodeBox
            D1["12-factor web app"]:::nodeBox
            D1 ~~~ C1
        end

        %% -- Phase 2 --
        subgraph S2 ["GENERATE"]
            direction TB
            C2((Charmcraft &<br/>Rockcraft)):::nodeBox
            D2["Templating<br/>Charm & rock manifest"]:::nodeBox
            D2 ~~~ C2
        end
    end

    %% -- Phase 3 --
    subgraph S3 ["BUILD"]
        direction TB
        C3((Charmcraft &<br/>Rockcraft)):::nodeBox
        D3["Project detection<br/>OCI image & charm artifacts<br/>Versioning"]:::nodeBox
        D3 ~~~ C3
    end

    %% -- Phase 4 --
    subgraph S4 ["DEPLOY & RUN"]
        direction TB
        C4((&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;Juju&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;)):::nodeBox
        D4["Configure"]:::nodeBox
        D4 ~~~ C4
    end

    %% -- Phase 5 --
    subgraph S5 ["OPERATE"]
        direction TB
        C5((Juju & Other<br/>Charms)):::nodeBox
        D5["Integrate<br/>Upgrade<br/>Scale<br/>Observe"]:::nodeBox
        D5 ~~~ C5
    end

    %% -- Connections --
    U --> S1 --> S2 --> S3 --> S4 --> S5

    %% -- Keep internal spacer links invisible despite linkStyle default --
    linkStyle 0,1,2,3,4 stroke:none,stroke-width:0px;

    %% -- Apply Group Styles --
    class S1,S2,S3,S4,S5 groupContainer
    class Tutorial tutorialContainer

.. vale on

.. note::

    This tutorial doesn't pack, deploy, or publish anything. It's about
    understanding the tooling. When you're done, the
    :ref:`Ubuntu 26.04 tutorials <tutorial-ubuntu-26-04>` take you through
    building and deploying an app.

This tutorial uses Flask as an example. Every extension follows the same pattern,
but the files and services an extension generates are specific to its framework. Once
you understand how ``flask-framework`` works, you can read the output of the
other framework extensions the same way.

This tutorial should take about 30 minutes to complete, most of which is
spent provisioning the development environment.

What you'll need
----------------

- A local system, e.g., a laptop, with AMD64 or ARM64 architecture which has
  sufficient resources to launch a virtual machine with 4 CPUs, 8 GB RAM, and a
  10 GB disk.
- Familiarity with Linux and a terminal.

If you've followed one of the Ubuntu 26.04 tutorials before, you can reuse the
VM you created there.

.. important::

    Should you get stuck or notice issues, please get in touch on
    `Matrix <https://matrix.to/#/#12-factor-charms:ubuntu.com>`_ or
    `Discourse <https://discourse.charmhub.io/>`_

What you'll do
--------------

#. Set up a development environment.
#. Look at the extensions available in Rockcraft and Charmcraft.
#. Create a Flask app that meets the extension's requirements.
#. Read the rock definition that the extension generates.
#. Read the charm definition that the extension generates.
#. Supply the pieces that the extension leaves to you.

Set things up
-------------

You'll use `Concierge <https://github.com/canonical/concierge>`_ to set up
the development tools in one step, rather than installing each one by hand.

.. note::

    This setup differs from the one in the
    :ref:`Ubuntu 26.04 tutorials <tutorial-ubuntu-26-04>` and from a
    real-world environment. Concierge's ``k8s`` preset also sets up Kubernetes
    and Juju, which this tutorial doesn't use.

Launch a virtual machine
~~~~~~~~~~~~~~~~~~~~~~~~

First, :external+multipass:ref:`install Multipass <how-to-guides-install-multipass>`.
Launch an Ubuntu 26.04 VM named ``tutorial-12f-dev``:

.. code-block:: bash

    multipass launch --cpus 4 --disk 10G --memory 4G --name tutorial-12f-dev 26.04
    multipass shell tutorial-12f-dev

Unless stated otherwise, work entirely within the VM from now on.

Install the necessary tools
~~~~~~~~~~~~~~~~~~~~~~~~~~~

Install Concierge with classic confinement, which grants it access to
the whole file system:

.. code-block:: bash

    sudo snap install concierge --classic

The Ubuntu 26.04 LTS extensions need the candidate release
of Rockcraft and the edge release of Charmcraft. Prepare the VM while
specifying the needed channels:

.. code-block:: bash

    sudo concierge prepare -p k8s \
        --rockcraft-channel latest/candidate \
        --charmcraft-channel latest/edge

Install uv, the charm's Python dependency manager:

.. code-block:: bash

    sudo snap install astral-uv --classic

Install the Python virtual environment package, which you'll use to run the
app locally:

.. code-block:: bash

    sudo apt update && sudo apt install python3-venv -y

Check that the tools are available:

.. code-block:: bash

    rockcraft --version
    charmcraft --version
    uv --version

Enable the experimental extensions
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The Ubuntu 26.04 LTS extensions are experimental. Enable them in the shell where
you'll run Rockcraft and Charmcraft:

.. code-block:: bash

    export ROCKCRAFT_ENABLE_EXPERIMENTAL_EXTENSIONS=1
    export CHARMCRAFT_ENABLE_EXPERIMENTAL_EXTENSIONS=1

.. note::

    These variables apply only to the shell that sets them. If you open a new
    terminal or shell into the VM again, set them again.

See what the extensions cover
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Ask each tool which extensions it provides:

.. code-block:: bash

    rockcraft list-extensions
    charmcraft list-extensions

Look for ``flask-framework`` in both lists. The two tools use the same
extension names on purpose: ``flask-framework`` means the same project layout
whether you're building a rock or a charm.

Let the extension define the contract
-------------------------------------

Create an empty project directory and initialize a rock in it with the
``flask-framework`` profile:

.. code-block:: bash

    mkdir flask-hello-world
    cd flask-hello-world
    rockcraft init --profile flask-framework --base ubuntu@26.04

Check out the generated ``rockcraft.yaml``:

.. code-block:: bash

    cat rockcraft.yaml


The file is short. Most of the build is in the ``extensions`` key, which names
``flask-framework``. The purpose of the extension is to provide the necessary
boilerplate to package the app. The file also came with sections that are
commented out, in case the rock requires additional configuration. 

To see everything the extension adds, expand it:

.. code-block:: bash

    rockcraft expand-extensions

The command fails: 

.. terminal::
    :user: ubuntu
    :host: tutorial-12f-dev
    :dir: ~/flask-hello-world

    rockcraft expand-extensions

    *EXPERIMENTAL* extension 'flask-framework' enabled
    - missing a requirements file (requirements.txt or pyproject.toml). The flask-framework extension requires one of these files with 'flask' specified as a dependency.
    - Missing WSGI entrypoint in default search locations
    For more information, check out: https://documentation.ubuntu.com/rockcraft/1/reference/extensions/flask-framework


The ``rockcraft.yaml`` file is valid, but the project
around it isn't a Flask project yet. The error tells you what the
extension expects to find in the project directory before it can generate a
rock. That error is the extension's contract with your project.

Satisfy the contract
--------------------

The extension expects a declared list of dependencies that includes Flask,
and a Flask app it can find. 

To satisfy the first requirement, let's create a ``requirements.txt`` file:

.. code-block:: text
    :caption: ~/flask-hello-world/requirements.txt

    Flask==3.1.3

.. admonition:: 12-factor methodology

    This step relates to :ref:`Factor II, Dependencies <explanation_12_factor_principles_applied>`.

Then create a file called ``app.py`` with the following code:

.. code-block:: python
    :caption: ~/flask-hello-world/app.py
    
    # initial hello world Flask app

    import flask

    app = flask.Flask(__name__)


    @app.route("/")
    def index():
        return flask.Response("Hello world!", mimetype="text/plain")


    if __name__ == "__main__":
        app.run()

The ``app`` object at module level is what the extension looks for
to satisfy the second requirement.

Test the app
~~~~~~~~~~~~

Before proceeding, let's try the app locally.
Create a virtual environment and install the requirements:

.. code-block:: bash

    python3 -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt

Run the app:

.. code-block:: bash

    flask run -p 8000

Open a second terminal, run ``multipass shell tutorial-12f-dev`` to enter the VM, and
send a request to the app:

.. code-block:: bash

    curl localhost:8000

The app responds with ``Hello world!``. Stop the server with :kbd:`Ctrl` +
:kbd:`C` in the first terminal, and close the second terminal.

The app runs, but it isn't ready to deploy. It runs on Flask's development
server, the port is part of the command you typed, and nothing is in place
for logs, metrics, or a database. Keep those in mind as you read the
expansions.

Expand the extensions again
~~~~~~~~~~~~~~~~~~~~~~~~~~~

Expand the rock's extensions again and save the result:

.. code-block:: bash

    rockcraft expand-extensions > expanded.yaml

This time the command succeeds.

Read the rock expansion
-----------------------

Open ``expanded.yaml``:

.. code-block:: bash

    cat expanded.yaml

The file is the full rock definition that the extension builds from your
short ``rockcraft.yaml``. Note the following keys:

* Some keys in ``expanded.yaml`` appear in the comments of ``rockcraft.yaml``,
  such as ``flask-framework.dependencies`` and ``flask-framework.install-app``.
  We see the default contract in ``expanded.yaml``, and you can modify this
  contract by uncommenting those keys in ``rockcraft.yaml``.
* ``parts`` determines how the rock is built. The parts install the dependencies from
  your ``requirements.txt``, copy in your app, and add a production web server
  and its configuration.
* ``services`` determines how the rock runs. The extension defines a service that starts
  your app under Gunicorn, a production web server, rather than Flask's
  development server. The service runs as the unprivileged ``_daemon_`` user.

Note what isn't there: no database, no ingress, and nowhere to send logs.
A rock describes how to build and run one process. Connecting that process to
the rest of a deployment is the charm's job.

.. admonition:: 12-factor methodology

    The Gunicorn service running in the rock relates to Factor VI (Processes), while
    the ``parts`` and ``services`` keys relate to Factor V (Build, release, run).

    See also: :ref:`explanation_12_factor_principles_applied`

Initialize the charm
--------------------

Create a ``charm`` directory inside the project and initialize a charm there:

.. code-block:: bash

    mkdir charm
    cd charm
    charmcraft init --profile flask-framework --name flask-hello-world --base ubuntu@26.04

Several files were created. The ``chamcraft.yaml`` file has a similar
look and feel to its counterpart ``rockcraft.yaml`` -- the file is short, with the
``extensions`` key defining ``flask-framework``, and many sections that are
commented out.

Open the generated charm code:

.. code-block:: bash

    cat src/charm.py

The charm class is also short. It inherits from ``paas_charm.flask.Charm``, which
provides the behavior that every Flask charm shares. You don't need to write that
behavior yourself.

.. admonition:: 12-factor methodology

    Keeping the rock and charm together relates to :ref:`Factor I, Codebase <explanation_12_factor_principles_applied>`.

Read the charm expansion
------------------------

Expand the charm's extensions and save the result:

.. code-block:: bash

    charmcraft expand-extensions > expanded-charm.yaml
    cat expanded-charm.yaml

Look for these parts of the charm definition:

- ``containers`` and ``resources`` show how the rock enters the charm as an image
  resource, so that the charm can deploy your app.
- ``requires`` and ``provides`` show the relations the charm can form with other
  charms, such as ingress and logging.
- ``config`` provide the options an operator can set with ``juju config`` after
  deployment. Several configurations are built into the extension, include ``flask-env``
  and ``app-secret-key``.

The chain is now complete: your app goes into the rock, the rock goes into
the charm as a resource, and the charm runs it.

.. admonition:: 12-factor methodology

    The ``config`` options relate to :ref:`Factor III, Config <explanation_12_factor_principles_applied>`.

Supply what the extension leaves to you
---------------------------------------

The extensions handle most of the work, but two things stay with you.

Add a backing service
~~~~~~~~~~~~~~~~~~~~~

The extension doesn't add a database to the charm, and no extension does.
However, the extension allows you to add a database if your app requires one.

If your app uses a PostgreSQL database, you'd declare it as a relation in
``charmcraft.yaml``:

.. code-block:: yaml
    :caption: ~/flask-hello-world/charm/charmcraft.yaml

    requires:
      postgresql:
        interface: postgresql_client
        optional: false
        limit: 1

Note that this block already appears in your ``charmcraft.yaml`` as a comment.
When the relation is in place, the charm passes the connection details to
your app as environment variables. Your app doesn't hold a database address.

.. admonition:: 12-factor methodology

    The database relation fulfills :ref:`Factor IV, Backing services <explanation_12_factor_principles_applied>`.

Set the runtime port
~~~~~~~~~~~~~~~~~~~~

Configuration that describes how the app runs, rather than what an operator
tunes, goes into an optional ``paas-config.yaml`` file next to
``charmcraft.yaml``. Create one that sets the port:

.. code-block:: yaml
    :caption: ~/flask-hello-world/charm/paas-config.yaml

    port: 8000


.. admonition:: 12-factor methodology

    In general, the ``paas-config.yaml`` relates to Factor III (Config),
    but setting ``port`` specifically relates to Factor VII (Port binding).

    See also: :ref:`explanation_12_factor_principles_applied`

Port 8000 is already the default
for Flask, so this file doesn't change the behavior here. It shows where the
setting lives.

Expand the charm's extensions again:

.. code-block:: bash

    charmcraft expand-extensions

The extension now includes ``paas-config.yaml`` in what it packs with the
charm, under the ``parts.config`` key:

.. code-block:: text
    :caption: Output of ``charmcraft expand-extensions``
    :emphasize-lines: 1,13,16,17

    parts:
      charm:
        plugin: uv
        source: .
        uv-groups:
        - charmlibs-pydeps
        build-snaps:
        - astral-uv
        - rustup
        override-build: |-
          rustup default stable
          craftctl default
      config:
        plugin: dump
        source: .
        stage:
        - paas-config.yaml

Because the file is packed with the charm, you can't change its values with
``juju config``. Changing them means packing the charm again. The
:ref:`paas-config.yaml reference <ref_paas_config>` lists every setting the
file supports.

Put it all together
-------------------

Now we have a clear picture of the basic building blocks of the
12-factor extensions:

.. list-table::
    :header-rows: 1
    :widths: 25 45 30

    * - File
      - What it describes
      - When you change it
    * - ``rockcraft.yaml``
      - How the image is built
      - Before you pack the rock
    * - ``paas-config.yaml``
      - How the app runs inside the charm
      - Before you pack the charm
    * - ``charmcraft.yaml``
      - What an operator can deploy, integrate, and configure
      - Before you pack the charm; its options with ``juju config`` after
        deployment

We also discovered some of the twelve factors in our exploration,
specifically the first seven factors:

.. list-table::
    :header-rows: 1
    :widths: 25 45 30

    * - Factor
      - Where you saw it
      - Handled by
    * - 1. Codebase
      - The rock and the charm in one project directory
      - You
    * - 2. Dependencies
      - The ``requirements.txt`` file the extension requires
      - Extension
    * - 3. Config
      - The charm's ``config`` options, and ``paas-config.yaml``
      - Extension and you
    * - 4. Backing services
      - The ``postgresql`` relation
      - You
    * - 5. Build, release, run
      - The rock's ``parts`` and ``services``; the rock as a charm resource
      - Extension
    * - 6. Processes
      - The single Gunicorn service in the rock, running as ``_daemon_``
      - Extension
    * - 7. Port binding
      - The ``port`` setting in ``paas-config.yaml``
      - Extension

The remaining five factors also appeared, but this tutorial didn't
explore them in detail. The
:ref:`explanation <explanation_12_factor_principles_applied>` describes how
each factor is applied in full.

Next steps
----------

You've reached the end of this tutorial. You didn't build or deploy anything,
but you've seen what the ``flask-framework`` extension expects from a
project, what it generates, and what it leaves to you.

.. list-table::
    :header-rows: 1
    :widths: 35 65

    * - If you want to...
      - Go to...
    * - Pack the app into a rock, step by step
      - :ref:`Build a Flask app rock <rockcraft:tutorial-build-a-rock-for-a-flask-app>`
    * - Deploy the app to Kubernetes and integrate it with PostgreSQL
      - :ref:`Write your first Kubernetes charm for a Flask app
        <tutorial-kubernetes-charm-flask-26-04>`
    * - Use a different framework
      - :ref:`Ubuntu 26.04 tutorials <tutorial-ubuntu-26-04>`
    * - Read the full extension reference
      - :ref:`charmcraft:flask-framework-extension`
    * - "Why...?", "So what?"
      - :ref:`How the 12-factor principles are applied
        <explanation_12_factor_principles_applied>`

Clean up
~~~~~~~~

Exit the VM and delete it:

.. code-block:: bash

    exit
    multipass delete --purge tutorial-12f-dev
