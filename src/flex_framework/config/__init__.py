from __future__ import annotations

import pinject

from .deployment import Deployment
from .exception import ConfigException
from .merge import dict_merge
from .model import Config


__all__ = ["Config", "ConfigException", "Deployment", "ObjectManagerSpec", "dict_merge"]


class ObjectManagerSpec(pinject.bindings.BindingSpec):
    deployment_config: Deployment

    def __init__(self, deployment_config: Deployment):
        self.deployment_config = deployment_config

    def provide_deployment(self):
        return self.deployment_config

    def configure(self, bind):
        bind(
            "deployment_config",
            in_scope=pinject.SINGLETON,
            annotated_with="flex_framework.config.deployment",
            to_instance=self.deployment_config,
        )
