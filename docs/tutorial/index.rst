.. Copyright 2025 Canonical Ltd.
.. See LICENSE file for licensing details.

Tutorials
=========

Before getting started with Rockcraft or Charmcraft, get introduced to the
12-factor app extensions and learn how they relate to the underlying methodology.

.. toctree::
  :maxdepth: 1

  Explore 12-factor app support <tutorial-explore-12-factor>

Ubuntu 26.04
------------

Follow the :doc:`Ubuntu 26.04 tutorials <ubuntu-26-04>` to build and deploy
an app using the experimental framework extensions and ``paas-charm`` 2.0.
Each tutorial covers local development, rock and charm builds, configuration,
PostgreSQL integration, and cleanup.

.. toctree::
   :maxdepth: 1

   ubuntu-26-04

Ubuntu 22.04 LTS and 24.04 LTS
------------------------------

Rockcraft and Charmcraft have comprehensive getting started tutorials teaching
you to containerize a web app into an OCI-compliant image, create a
software operator around the container image, and set up a Kubernetes environment
with ingress and a database. Each tutorial starts with building a basic
"Hello, world" app and ends with either a functional container image (Rockcraft)
or a fully deployed and integrated web app (Charmcraft).

.. list-table::
  :header-rows: 1
  :widths: 27 33 50

  * - Web app framework
    - Create a container image
    - Create a software operator and deploy
  * - Django
    - :ref:`Build a Django app rock <rockcraft:tutorial-build-a-rock-for-a-django-app>`
    - :ref:`Write a Django app charm <charmcraft:write-your-first-kubernetes-charm-for-a-django-app>`
  * - Express
    - :ref:`Build an Express app rock <rockcraft:tutorial-build-a-rock-for-an-express-app>`
    - :ref:`Write an Express app charm <charmcraft:write-your-first-kubernetes-charm-for-a-expressjs-app>`
  * - FastAPI
    - :ref:`Build a FastAPI app rock <rockcraft:tutorial-build-a-rock-for-a-fastapi-app>`
    - :ref:`Write a FastAPI app charm <charmcraft:write-your-first-kubernetes-charm-for-a-fastapi-app>`
  * - Flask
    - :ref:`Build a Flask app rock <rockcraft:tutorial-build-a-rock-for-a-flask-app>`
    - :ref:`Write a Flask app charm <charmcraft:write-your-first-kubernetes-charm-for-a-flask-app>`
  * - Go
    - :ref:`Build a Go app rock <rockcraft:tutorial-build-a-rock-for-a-go-app>`
    - :ref:`Write a Go app charm <charmcraft:write-your-first-kubernetes-charm-for-a-go-app>`
  * - Spring Boot
    - :ref:`Build a Spring Boot app rock <rockcraft:tutorial-build-a-rock-for-a-spring-boot-app>`
    - :ref:`Write a Spring Boot app charm <charmcraft:write-your-first-kubernetes-charm-for-a-spring-boot-app>`
