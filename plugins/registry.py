"""
PluginRegistry — central store for all registered platform plugins.

Plugins are registered at startup by PluginLoader. Each plugin instance
is project-scoped (configured with project-specific credentials).
A default "global" registry holds unconfigured plugin templates.
"""
import logging
from typing import Dict, List, Optional

from plugins.base import Plugin, Capability

logger = logging.getLogger(__name__)


class PluginRegistry:

    def __init__(self):
        self._plugins: Dict[str, Plugin] = {}   # name → Plugin instance

    def register(self, plugin: Plugin) -> None:
        self._plugins[plugin.name] = plugin
        logger.info("Plugin registered: %s v%s (capabilities: %s)",
                    plugin.name, plugin.version,
                    [c.value for c in plugin.capabilities])

    def get(self, name: str) -> Optional[Plugin]:
        return self._plugins.get(name)

    def list_by_capability(self, capability: Capability) -> List[Plugin]:
        return [p for p in self._plugins.values() if p.supports(capability)]

    def list_all(self) -> List[dict]:
        return [p.info() for p in self._plugins.values()]

    def is_registered(self, name: str) -> bool:
        return name in self._plugins

    def configure_for_project(self, plugin_name: str, config: dict) -> Optional[Plugin]:
        """
        Return a project-scoped copy of the plugin, configured with project credentials.
        The global registry plugin is NOT modified — a fresh instance is created.
        """
        template = self._plugins.get(plugin_name)
        if not template:
            return None
        # Create a fresh instance of the same class
        scoped: Plugin = template.__class__()
        scoped.configure(config)
        return scoped


# Global singleton — plugins register here at startup
plugin_registry = PluginRegistry()


def load_builtin_plugins() -> None:
    """Register all built-in plugins. Called once at startup."""
    _load_jira()
    _load_slack()
    _load_crm()


def _load_jira() -> None:
    try:
        from plugins.jira import JiraPlugin
        plugin_registry.register(JiraPlugin())
    except Exception as e:
        logger.warning("Jira plugin failed to load: %s", e)


def _load_slack() -> None:
    try:
        from plugins.slack import SlackPlugin
        plugin_registry.register(SlackPlugin())
    except Exception as e:
        logger.debug("Slack plugin not available: %s", e)


def _load_crm() -> None:
    try:
        from plugins.crm import CRMPlugin
        plugin_registry.register(CRMPlugin())
    except Exception as e:
        logger.debug("CRM plugin not available: %s", e)
