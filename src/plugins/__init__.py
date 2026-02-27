from .curl_plugin import CurlPlugin
from .git_plugin import GitPlugin
from .git_shallow_clone_plugin import GitShallowClonePlugin
from .github_release_plugin import GitHubReleasePlugin
from .html_index_wget_tar_plugin import HtmlIndexWgetTarPlugin
from .shell_plugin import ShellPlugin
from .wget_crawler_plugin import WgetCrawlerPlugin


def register_plugins(registry) -> None:
    registry.register(CurlPlugin())
    registry.register(GitPlugin())
    registry.register(GitShallowClonePlugin())
    registry.register(GitHubReleasePlugin())
    registry.register(HtmlIndexWgetTarPlugin())
    registry.register(ShellPlugin())
    registry.register(WgetCrawlerPlugin())
