from .curl_plugin import CurlPlugin
from .git_plugin import GitPlugin
from .git_shallow_clone_plugin import GitShallowClonePlugin
from .github_release_plugin import GitHubReleasePlugin
from .file_repo_latest_plugin import FileRepoLatestPlugin
from .html_index_wget_tar_plugin import HtmlIndexWgetTarPlugin
from .page_file_links_plugin import PageFileLinksPlugin
from .shell_plugin import ShellPlugin
from .wget_crawler_plugin import WgetCrawlerPlugin


def register_plugins(registry) -> None:
    registry.register(CurlPlugin())
    registry.register(GitPlugin())
    registry.register(GitShallowClonePlugin())
    registry.register(GitHubReleasePlugin())
    registry.register(FileRepoLatestPlugin())
    registry.register(HtmlIndexWgetTarPlugin())
    registry.register(PageFileLinksPlugin())
    registry.register(ShellPlugin())
    registry.register(WgetCrawlerPlugin())
