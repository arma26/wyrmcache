from .curl_plugin import CurlPlugin
from .github_release_plugin import GitHubReleasePlugin
from .shell_plugin import ShellPlugin
from .wget_spider_plugin import WgetSpiderPlugin


def register_plugins(registry) -> None:
    registry.register(CurlPlugin())
    registry.register(GitHubReleasePlugin())
    registry.register(ShellPlugin())
    registry.register(WgetSpiderPlugin())
