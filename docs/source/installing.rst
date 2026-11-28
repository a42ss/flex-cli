************
Installation
************

Install the base package from the repository root:

.. code:: console

    $ python3 -m pip install .

To include the optional Ansible integration:

.. code:: console

    $ python3 -m pip install ".[ansible]"

For a development environment, install all dependency groups with:

.. code:: console

    $ make install_all SYSTEM_PYTHON="$(uv python find 3.12)"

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