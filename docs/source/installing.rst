************
Installation
************

Install the base package from the repository root:

.. code:: console

    $ python3 -m pip install .

To include the optional Ansible integration:

.. code:: console

    $ python3 -m pip install ".[ansible]"

For a development environment, install `uv
<https://docs.astral.sh/uv/getting-started/installation/>`_ if needed, then install all dependency
groups with:

.. code:: console

    $ make setup

Development checks are Python-only by default. Run ``make check`` for the tests, lint/type/security
checks, and spec validation. Docker image checks are optional and require Docker Engine and Buildx;
the Jenkins contract tests require Docker but not a Jenkins controller. See the
`container guide <https://github.com/a42ss/flex-cli/blob/main/docs/development/containers.md>`_
and `Jenkins guide <https://github.com/a42ss/flex-cli/blob/main/docs/development/jenkins.md>`_.

Releases publish to TestPyPI first. Prereleases remain on TestPyPI, while final releases are
promoted to PyPI after the TestPyPI install and smoke tests pass. See the
`release guide <https://github.com/a42ss/flex-cli/blob/main/docs/development/releasing.md>`_.

.. note::
    Note that form this point on there are two options to use lcli

    * Configure the build in cli to support your custom cli commands, and expose better API for the existing commands. See :doc:`configuring`
    * Build your own cli application by extending python package as in example bellow

.. code:: python

    # Build your own cli application
    import os
    from lcli.app import App

    class YourOwnApp(App):
        pass

    def main():
        try:
            project_root_path = os.path.realpath(os.path.dirname(__file__))
            app = YourOwnApp(app_path=project_root_path)
            app.run()
        except Exception as error:
            # process errors


    if __name__ == '__main__':
        main()


.. raw:: html
   :file: _static/analytics.html
