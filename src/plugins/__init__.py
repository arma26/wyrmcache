from .curl_plugin import CurlPlugin
from .file_ops_plugin import FileCopyPlugin, FileMovePlugin
from .git_plugin import GitPlugin
from .github_release_plugin import GitHubReleasePlugin
from .html_index_wget_tar_plugin import HtmlIndexWgetTarPlugin
from .shell_plugin import ShellPlugin
from .wget_crawler_plugin import WgetCrawlerPlugin


def register_plugins(registry) -> None:
    registry.register(CurlPlugin())
    registry.register(FileCopyPlugin())
    registry.register(FileMovePlugin())
    registry.register(GitPlugin())
    registry.register(GitHubReleasePlugin())
    registry.register(HtmlIndexWgetTarPlugin())
    registry.register(ShellPlugin())
    registry.register(WgetCrawlerPlugin())
