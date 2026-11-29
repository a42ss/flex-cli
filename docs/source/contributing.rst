************
Contributing
************


How you can contribute
======================



Set up your environment
-----------------------

#. Install `uv <https://docs.astral.sh/uv/getting-started/installation/>`_ if needed.
#. Install development dependencies:

   .. code:: console

       $ make setup


Making changes
--------------

Run the Python-only checks before submitting changes. ``make check`` combines the test,
lint/type/security, and spec-validation gates; it does not require Docker or Jenkins:

.. code:: console

    $ make check

You can run gates individually with ``make test`` and ``make lint``. Build the Python
distributions with ``make build``.

Docker and Jenkins checks are opt-in. Docker checks need Docker Engine and Buildx; the Jenkins
contract tests need Docker but do not require a Jenkins controller:

.. code:: console

    $ make docker-build
    $ make docker-test IMAGE=flex-cli:local
    $ make docker-package
    $ make jenkins-check

See the `container guide <https://github.com/a42ss/flex-cli/blob/main/docs/development/containers.md>`_,
`Jenkins guide <https://github.com/a42ss/flex-cli/blob/main/docs/development/jenkins.md>`_, and
`release guide <https://github.com/a42ss/flex-cli/blob/main/docs/development/releasing.md>`_.
GitHub Actions publishes all valid releases to TestPyPI first. Prereleases stay there; final
releases are promoted to PyPI only after TestPyPI installation and smoke tests succeed.


Reporting bugs
--------------
Report bugs on github


Bring some ideas
----------------
Feel free to share your ideas about the project.


.. raw:: html
   :file: _static/analytics.html
