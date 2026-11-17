"""L1 exemplar for the plugin: import against the pinned litellm (dev group), no network. Copy this shape."""

import importlib.metadata

import keyconnect_plugin


def test_plugin_imports_with_pinned_litellm():
    assert keyconnect_plugin.__version__
    assert importlib.metadata.version("litellm") == "1.109.1"


def test_litellm_extension_base_classes_exist():
    from litellm.integrations.custom_logger import CustomLogger
    from litellm.types.router import CustomRoutingStrategyBase

    assert CustomLogger and CustomRoutingStrategyBase
