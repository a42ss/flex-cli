from lcli.command.builders import (
    CommandBuilderFactory,
    LcliBuilder,
    SimpleBuilder,
    WrappersBuilder,
)


CommandBuilderFactory.register_builder(LcliBuilder)
CommandBuilderFactory.register_builder(SimpleBuilder)
CommandBuilderFactory.register_builder(WrappersBuilder)

try:
    from flex_ansible.command.wrapper.ansible import AnsibleWrapper
except ModuleNotFoundError as error:
    if error.name != "ansible" and not (
        error.name and error.name.startswith("ansible.")
    ):
        raise
else:
    CommandBuilderFactory.register_builder(AnsibleWrapper._Builder)
