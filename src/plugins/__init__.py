from .curl_plugin import CurlPlugin
from .git_plugin import GitPlugin
from .github_release_plugin import GitHubReleasePlugin
from .shell_plugin import ShellPlugin
from .wget_crawler_plugin import WgetCrawlerPlugin


def register_plugins(registry) -> None:
    registry.register(CurlPlugin())
    registry.register(GitPlugin())
    registry.register(GitHubReleasePlugin())
    registry.register(ShellPlugin())
    registry.register(WgetCrawlerPlugin())
