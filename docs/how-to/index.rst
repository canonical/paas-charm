.. Copyright 2025 Canonical Ltd.
.. See LICENSE file for licensing details.

.. meta::
   :description: Browse how-to guides for managing 12-factor app rocks and charms, including upgrading to paas-charm 2.0.

How-to guides
=============

The following guides provide comprehensive, step-by-step instructions for the common
tasks related to the 12-factor tooling, from working with the relevant products to
contributing.

Manage a 12-factor app rock
---------------------------

The Rockcraft documentation contains a set of how-to guides for managing
a 12-factor app container image.

* :ref:`Manage a 12-factor app rock <rockcraft:how-to-manage-a-12-factor-app-rock>`
   * :ref:`Set up a 12-factor app rock <rockcraft:set-up-web-app-rock>`:
     Initialize and configure a rock using the 12-factor extensions.
   * :ref:`Use a 12-factor app rock <rockcraft:use-web-app-rock>`:
     Learn about the various ways you can use and update your rock.

Manage a 12-factor app charm
----------------------------

The Charmcraft documentation contains a set of how-to guides for initializing,
configuring, integrating, and using a 12-factor app charm.

* :ref:`Manage a 12-factor app charm <charmcraft:manage-12-factor-app-charms>`:
   * :ref:`Initialization <charmcraft:init-12-factor-charms>`
   * :ref:`Configuration <charmcraft:configure-12-factor-charms>`:
     The 12-factor tooling includes different ways you can customize to fit your use case.
     These guides provide instructions on tasks like adding configurations, actions, and
     managing secrets.
   * :ref:`Relations <charmcraft:integrate-12-factor-charms>`:
     The tooling provides you the ability to integrate with preexisting charms in the
     Juju ecosystem. These guides get you started with three commonly used relations:
     databases, ingress, and observability.
   * :ref:`Usage <charmcraft:use-12-factor-charms>`:
     Learn more about tasks such as migrations and troubleshooting.
   * :ref:`Migrate to the uv plugin <uv_migration>`:
     Learn how to use the uv plugin in your 12-factor charm.

* :ref:`Provide custom COS dashboards and alert rules <how_to_add_custom_cos_assets>`:
  Add your own Grafana dashboards and Loki/Prometheus alert rules by shipping a
  ``cos_custom/`` directory with the charm.
* :ref:`Add a custom relation <how_to_add_custom_relation>`:
  Add your own Juju relation to a 12-factor charm via the public
  ``CustomRelation`` extension API.

Manage a deployment
-------------------

The pages below describe general tasks related to managing a deployment:

* :ref:`Publish a 12-factor app charm to Charmhub <how_to_publish_charm>`: How to upload your charm and OCI
  image resource to Charmhub and release them to a channel.
* :ref:`Upgrade <how_to_upgrade>`: Upgrade a 12-factor app rock or deployed charm, including the
  complete ``paas-charm`` 2.0 and Ubuntu 24.04 LTS to Ubuntu 26.04 LTS migration workflow.
* :ref:`Get support <how_to_get_support>`: A useful guide for if you get stuck or have questions.


Contribute to the project
-------------------------

Below are step-by-step instructions for developing and contributing to the 12-factor app support.

* :ref:`Add a new framework <how_to_add_new_framework>`: A guide that details the process for
  contributing to the 12-factor app support, Rockcraft, and Charmcraft.
* :ref:`Contribute <how_to_contribute>`: Recommended processes and practices for contributing
  enhancements to the 12-factor app support

.. toctree::
   :hidden:
   :maxdepth: 1

   Manage a 12-factor app rock <https://documentation.ubuntu.com/rockcraft/en/latest/how-to/build-a-12-factor-app-rock/>
   Manage a 12-factor app charm <https://documentation.ubuntu.com/charmcraft/latest/howto/manage-web-app-charms/>
   Upgrade <upgrade>
   Publish a charm to Charmhub <publish-charm>
   Get support <get-support>
   Custom COS dashboards and alert rules <custom-cos-assets>
   Add a custom relation <add-custom-relation>
   Add a new framework <add-new-framework>
   Migrate to the uv plugin <uv-migration>
   Contribute <contribute>
